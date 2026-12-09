#!/usr/bin/env python3
"""Resumable public Card Rush retail inventory, separate from its buylist.

Only ordinary official HTML GETs are used. Each page commits to SQLite before
moving to its actual next link. Prices remain source SKU quotes, not name-only
matches. The default scope is the public in-stock directory, not every SKU.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import fcntl
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sqlite3
import time
import unicodedata
import uuid
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, urlopen

from hareruya_capture import Document
from match_cardrush_buylist import parse_name, set_code

ORIGIN = 'https://www.cardrush-mtg.jp'
START = ORIGIN + '/product-list?available=1'
CONDITION_URL = ORIGIN + '/page/2'
STORE = 'cardrush'
MAX_BYTES = 8 * 1024 * 1024
BLOCKED = {401, 403, 429, 451}
TRANSIENT_HTTP = {500, 502, 504}
HTTP_RETRY_DELAYS = (10, 30)
PARSER_REVISION = 2
SPECIAL = re.compile(r'サージ|テクスチャ|ギャラクシー|ダブルレインボウ|コンフェッティ|フラクチャー|オイルスリック|ネオン|レイズド|ステップアンドコンプリート|ハロー|リップル|マナFOIL|ファセット|surge|textured|galaxy|confetti|fracture|oil.slick|raised|neon|halo|ripple|mana.foil|facet', re.I)
GRADE = re.compile(r'^\s*(?:\[|〔|【)(NM-?|EX\+?|PLD|HPLD|POOR|SP|MP|HP|LP|M)(?:\]|〕|】)', re.I)


def utcnow(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def digest(raw): return hashlib.sha256(raw).hexdigest()
def stamp(value): return datetime.fromisoformat(value.replace('Z', '+00:00'))
def json_text(value): return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def atomic(path, raw):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.tmp')
    try: pending.write_bytes(raw); pending.replace(path)
    finally: pending.unlink(missing_ok=True)


def atomic_json(path, value):
    raw = json_text(value).encode()
    atomic(path, gzip.compress(raw, mtime=0) if str(path).endswith('.gz') else raw)


def official_url(url, listing=False):
    p = urlsplit(url)
    if p.scheme != 'https' or p.netloc != 'www.cardrush-mtg.jp' or p.fragment:
        raise ValueError('Unexpected source host or URL')
    if listing:
        if p.path != '/product-list' or set(parse_qs(p.query)) - {'available', 'page', 'num', 'sort'}:
            raise ValueError('Unexpected public directory path/query')
        query = parse_qs(p.query)
        if any(len(v) != 1 for v in query.values()): raise ValueError('Repeated directory query')
        if query.get('available', ['1'])[0] != '1': raise ValueError('Unsupported inventory filter')
        if query.get('num', ['100'])[0] != '100': raise ValueError('Only the observed 100-item page size is supported')
        if query.get('sort', ['featured'])[0] != 'featured': raise ValueError('Only the observed default ordering is supported')
        if not query.get('page', ['1'])[0].isdigit() or int(query.get('page', ['1'])[0]) < 1:
            raise ValueError('Invalid public page number')
    return url


def fetch_html(url, transport=None):
    official_url(url)
    if transport is not None:
        raw = transport(url)
        official_url(transport.last_url)
        encoding = transport.last_headers.get('Content-Encoding', '').lower()
    else:
        with urlopen(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'text/html', 'Accept-Encoding': 'gzip'}), timeout=40) as response:
            official_url(response.geturl())
            if response.status != 200: raise ValueError(f'HTTP {response.status}')
            raw = response.read(MAX_BYTES + 1)
            encoding = response.headers.get('Content-Encoding', '').lower()
    if len(raw) > MAX_BYTES: raise ValueError('Compressed source page exceeds bounded size')
    if encoding == 'gzip':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream: raw = stream.read(MAX_BYTES + 1)
    elif encoding not in {'', 'identity'}: raise ValueError('Unexpected source content encoding')
    if len(raw) > MAX_BYTES: raise ValueError('Source page exceeds bounded size')
    return raw


def node_with(node, class_name):
    return next(node.find_all(lambda n: n.has_class(class_name)), None)


def public_unpriced_tile(link, containers, pid, stock_text):
    """Recognize a complete, non-purchasable tile with no published price.

    A missing/renamed price element alone is not sufficient: the official
    product wrapper, item_info, stock and absence of price/cart controls must
    all agree. Unknown price markup still stops the page for review.
    """
    wrappers = containers.get(pid, [])
    if len(wrappers) != 1: return False
    wrapper = wrappers[0]
    if not any(n is link for n in wrapper.find_all(lambda n: n.tag == 'a')): return False
    info = node_with(link, 'item_info')
    if info is None or not (re.fullmatch(r'在庫数\s*[\d,]+枚', stock_text)
            or stock_text in {'在庫なし', '売り切れ', 'SOLD OUT', '在庫あり', '在庫有り'}):
        return False
    if node_with(wrapper, 'price') or node_with(wrapper, 'selling_price') or node_with(wrapper, 'add_cart'):
        return False
    if any(wrapper.find_all(lambda n: n.tag in {'form', 'button', 'input'})):
        return False
    if re.search(r'[円¥￥]|\bJPY\b', info.text(), re.I): return False
    return not re.search(r'[\d,]+\s*(?:円|JPY)|[¥￥]\s*[\d,]+', wrapper.text(), re.I)


def parse_condition_policy(raw):
    text = unicodedata.normalize('NFKC', Document(raw.decode('utf-8')).root.text())
    if not re.search(r'特に表記が無い場合\s*ニアミント\(NM\).{0,15}ニアミントマイナス\(NM-\)', text):
        raise ValueError('Official unmarked condition range not recognized; do not assume NM')
    return {'url': CONDITION_URL, 'sha256': digest(raw), 'defaultCondition': 'NM_RANGE',
            'defaultConditionRaw': 'NM～NM-', 'evidence': 'Official /page/2 states unmarked cards are NM through NM-; this is not a strict NM guarantee'}


def parse_title(title, policy):
    """Keep explicit treatments and source grades; never infer a new SKU."""
    raw = title.strip(); remaining = raw
    graded = bool(re.search(r'〔[^〕]*(?:PSA|BGS|CGC|鑑定)[^〕]*〕', raw, re.I))
    signed = bool(re.search(r'[\[〔(（][^\]〕)）]*(?:サイン|Signed|Inked|Stamped|インクド|スタンプ)[^\]〕)）]*[\]〕)）]', raw, re.I))
    match = GRADE.match(remaining)
    grade = match[1].upper() if match else ''
    if match: remaining = remaining[match.end():].lstrip()
    # Grade badges are metadata, not part of the card name sent to matching.
    remaining = re.sub(r'^〔[^〕]*(?:PSA|BGS|CGC|鑑定)[^〕]*〕', '', remaining, flags=re.I).lstrip()
    lang_match = re.search(r'《([^》]*)》\s*【([^】]+)】\s*$', remaining)
    language = {'英語': 'EN', '日本語': 'JP'}.get(lang_match[1], 'unknown') if lang_match else 'unknown'
    raw_set = lang_match[2].strip() if lang_match else ''
    card_rush_name = remaining[:lang_match.start()].strip() if lang_match else remaining
    # A sale marker is promotional context, not a printing name.
    card_rush_name = re.sub(r'^☆SALE☆\s*', '', card_rush_name)
    collector, parsed_finish, jp, en, treatments = parse_name(card_rush_name)
    prefix = re.match(r'^(?:\([^()]+\))*', card_rush_name).group(0)
    markers = re.findall(r'\(([^()]+)\)', prefix)
    # A new, named Foil treatment must not silently become ordinary Foil.
    decorated_foil = any(re.search(r'foil|フォイル', m, re.I) and not re.fullmatch(r'foil|フォイル', m, re.I) for m in markers)
    if SPECIAL.search(prefix): finish = 'special'
    elif re.search(r'エッチング|etched', prefix, re.I): finish = 'etched'
    elif decorated_foil: finish = 'special'
    elif re.search(r'foil|フォイル', prefix, re.I) or re.search(r'\bFOIL\b', raw_set, re.I): finish = 'foil'
    else: finish = parsed_finish
    if graded: condition, condition_raw = 'GRADED', re.search(r'〔([^〕]*(?:PSA|BGS|CGC|鑑定)[^〕]*)〕', raw, re.I)[1]
    elif signed: condition, condition_raw = 'SIGNED', grade or 'Signed/Inked/Stamped'
    elif grade:
        condition = 'NM' if grade in {'NM', 'M'} else 'DAMAGED' if grade == 'POOR' else 'PLD'
        condition_raw = grade
    elif policy:
        condition, condition_raw = 'NM_RANGE', 'NM～NM-'
    else: condition, condition_raw = 'unknown', ''
    basis = ('Explicit product title grade' if grade or graded or signed else
             'Unmarked condition range NM～NM-, not strict NM: ' + CONDITION_URL if policy else 'Condition policy not verified')
    return {'name': en, 'nameJa': jp, 'rawName': raw, 'cardRushName': card_rush_name,
            'rawSet': raw_set, 'set': set_code(raw_set) or '', 'collectorNumber': collector or '',
            'language': language, 'finish': finish, 'foil': True if finish == 'foil' else False if finish == 'nonfoil' else None,
            'condition': condition, 'conditionRaw': condition_raw, 'conditionBasis': basis,
            'conditionPolicyUrl': CONDITION_URL if policy else None, 'conditionPolicySha256': policy.get('sha256') if policy else None,
            'treatmentMarkers': markers, 'treatments': treatments, 'variant': prefix,
            'finishEvidence': 'Explicit source prefix/edition marker' if prefix or 'FOIL' in raw_set.upper() else 'Source standard listing without a Foil marker; original title retained',
            'matchStatus': 'unmatched', 'parserRevision': PARSER_REVISION}


def parse_listing(raw, url, captured_at, policy):
    official_url(url, listing=True)
    page = int(parse_qs(urlsplit(url).query).get('page', ['1'])[0]); scope_stock = 'available' in parse_qs(urlsplit(url).query)
    root = Document(raw.decode('utf-8')).root
    counter = node_with(root, 'category_item_count')
    if counter is None or not re.fullmatch(r'[\d,]+\s*件', counter.text()): raise ValueError('Public directory item count missing')
    total = int(re.sub(r'\D', '', counter.text()))
    selectors = list(root.find_all(lambda n: n.tag == 'select' and n.attrs.get('name') == 'num'))
    selected = [o.attrs.get('value') for s in selectors for o in s.find_all(lambda n: n.tag == 'option' and 'selected' in n.attrs)]
    if selected != ['100']: raise ValueError('Unexpected public page size')
    available = next(root.find_all(lambda n: n.tag == 'input' and n.attrs.get('name') == 'available' and n.attrs.get('type') == 'checkbox'), None)
    if available is None or ('checked' in available.attrs) != scope_stock: raise ValueError('Source inventory filter does not match requested scope')
    links = list(root.find_all(lambda n: n.tag == 'a' and n.has_class('item_data_link')))
    containers = {}
    for container in root.find_all(lambda n: n.has_class('item_data') and n.attrs.get('data-product-id')):
        containers.setdefault(container.attrs['data-product-id'], []).append(container)
    expected_count = max(0, min(100, total - (page - 1) * 100))
    if len(links) != expected_count: raise ValueError(f'Unaccounted public rows: expected {expected_count}, found {len(links)}')
    if not links and total: raise ValueError('Empty page while public directory advertises products')
    next_links = {urljoin(url, n.attrs['href']) for n in root.find_all(lambda n: n.tag == 'a' and n.has_class('to_next_page'))}
    if len(next_links) > 1: raise ValueError('Conflicting next-page links')
    next_url = next(iter(next_links), None)
    if next_url:
        official_url(next_url, listing=True)
        nq = parse_qs(urlsplit(next_url).query)
        if int(nq.get('page', ['1'])[0]) != page + 1 or ('available' in nq) != scope_stock:
            raise ValueError('Next link skips a page or changes stock scope')
    if bool(next_url) != (page * 100 < total): raise ValueError('Pagination does not account for advertised total')
    ids = []; rows = []; exclusions = []; sha = digest(raw)
    for link in links:
        product_url = official_url(urljoin(ORIGIN, link.attrs.get('href', '')))
        product = re.fullmatch(r'/product/(\d+)', urlsplit(product_url).path)
        if not product: raise ValueError('Public SKU URL missing numeric product identity')
        pid = product[1]; ids.append(pid)
        name = node_with(link, 'goods_name'); price = node_with(link, 'selling_price'); stock = node_with(link, 'stock')
        if name is None or not name.text(): raise ValueError(f'Public SKU {pid} missing name')
        title = name.text(); price_text = price.text() if price else ''; stock_text = stock.text() if stock else ''
        reason = None
        if re.search(r'当店初利用|初めての方|お一人様.*限定', title): reason = 'restrictedIntroductoryOffer'
        elif re.search(r'【(?:未開封BOX|サプライ|未開封パック|パック|福袋)】', title): reason = 'notSingleCard'
        elif re.search(r'[～〜~]', price_text): reason = 'priceRangeRequiresSkuSelection'
        elif price is None and public_unpriced_tile(link, containers, pid, stock_text): reason = 'unpricedPublicListing'
        if price is None and reason is None: raise ValueError(f'Public SKU {pid} missing unrecognized sale price structure')
        match = re.fullmatch(r'\s*([\d,]+)円\s*\(税込\)\s*', unicodedata.normalize('NFKC', price_text))
        if not reason and not match: raise ValueError(f'Unrecognized retail price for SKU {pid}: {price_text}')
        if reason:
            exclusion = {'sourceProductId': pid, 'reason': reason, 'rawName': title}
            if reason == 'unpricedPublicListing':
                exclusion.update(sourceUrl=product_url, sourceListUrl=url, sourcePage=page,
                    sourceSha256=sha, capturedAt=captured_at, stockEvidence=stock_text,
                    priceEvidence='Complete official item_info and stock; no price region, currency text or cart controls. No sale price inferred.')
            exclusions.append(exclusion); continue
        value = int(match[1].replace(',', ''))
        if value <= 0: exclusions.append({'sourceProductId': pid, 'reason': 'nonPositivePrice', 'rawName': title}); continue
        quantity = None; stock_status = 'unknown'
        count = re.fullmatch(r'在庫数\s*([\d,]+)枚', stock_text)
        if count: quantity = int(count[1].replace(',', '')); stock_status = 'in_stock' if quantity > 0 else 'out_of_stock'
        elif stock_text in {'在庫なし', '売り切れ', 'SOLD OUT'}: quantity = 0; stock_status = 'out_of_stock'
        elif re.fullmatch(r'在庫数\s*[\d,]+(?:個|セット|パック|BOX)', stock_text):
            exclusions.append({'sourceProductId': pid, 'reason': 'nonCardStockUnit', 'rawName': title}); continue
        elif stock_text in {'在庫あり', '在庫有り'}: stock_status = 'in_stock'
        image = next(link.find_all(lambda n: n.tag == 'img' and n.attrs.get('alt') == title), None)
        row = {**parse_title(title, policy), 'id': pid, 'sourceProductId': pid, 'store': STORE,
               'productType': 'card', 'unit': 'card', 'saleJpy': value, 'currency': 'JPY', 'taxIncluded': True,
               'quantity': quantity, 'stockStatus': stock_status, 'stockEvidence': stock_text or 'No explicit per-SKU availability text',
               'stockObservedAt': captured_at, 'capturedAt': captured_at, 'sourceUpdatedAt': None,
               'sourceUrl': product_url, 'sourceListUrl': url, 'sourcePage': page, 'sourceSha256': sha,
               'image': urljoin(ORIGIN, image.attrs.get('data-x2') or image.attrs.get('src', '')) if image else '',
               'failed': False}
        rows.append(row)
    if len(set(ids)) != len(ids): raise ValueError('Duplicate SKU inside a public page')
    return {'items': rows, 'sourceIds': ids, 'exclusions': exclusions, 'total': total, 'page': page,
            'nextUrl': next_url, 'sha256': sha, 'scope': 'inStockPublicDirectory' if scope_stock else 'allPublicProducts'}


def database(path):
    db = sqlite3.connect(path)
    db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA synchronous=FULL')
    db.executescript('''CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS products (id TEXT PRIMARY KEY, payload TEXT NOT NULL, seen_run TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, page INTEGER, captured_at TEXT, sha TEXT, source_count INTEGER, accepted_count INTEGER, exclusions TEXT);''')
    return db


def read_state(db, key, default=None):
    found = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
    return json.loads(found[0]) if found else default


def put_state(db, key, value): db.execute('INSERT OR REPLACE INTO state VALUES (?,?)', (key, json_text(value)))


def upgrade_saved_identities(db):
    """Apply parser corrections to original titles without refreshing quotes."""
    if read_state(db, 'parserRevision') == PARSER_REVISION: return
    with db:
        for pid, raw in db.execute('SELECT id,payload FROM products'):
            row = json.loads(raw)
            historical_policy = {'sha256': row['conditionPolicySha256']} if row.get('conditionPolicySha256') else None
            row.update(parse_title(row['rawName'], historical_policy))
            db.execute('UPDATE products SET payload=? WHERE id=?', (json_text(row), pid))
        put_state(db, 'parserRevision', PARSER_REVISION)


def recover_legacy_parser_checkpoint(db, scan):
    """Old parser failures requested a restart despite committing no bad page.

    Resume only if the saved pages are contiguous and the cursor is exactly
    their successor. A malformed checkpoint is retained for manual review.
    """
    if not scan.get('restartRequired') or scan.get('traversalComplete'): return
    cursor = scan.get('nextUrl')
    if not isinstance(cursor, str): raise ValueError('Legacy checkpoint has no resumable cursor')
    official_url(cursor, listing=True)
    records = db.execute('SELECT page,url FROM pages ORDER BY page').fetchall()
    count = scan.get('pages')
    query = parse_qs(urlsplit(cursor).query)
    if (not isinstance(count, int) or isinstance(count, bool) or count < 0
            or [r[0] for r in records] != list(range(1, count + 1))
            or int(query.get('page', ['1'])[0]) != count + 1
            or ('available' in query) != (scan.get('scope') == 'inStockPublicDirectory')):
        raise ValueError('Legacy checkpoint cursor/pages are inconsistent; refusing to discard saved progress')
    for page, url in records:
        official_url(url, listing=True)
        saved = parse_qs(urlsplit(url).query)
        if int(saved.get('page', ['1'])[0]) != page or ('available' in saved) != ('available' in query):
            raise ValueError('Legacy checkpoint page scope differs; refusing to discard saved progress')
    scan.pop('restartRequired', None)
    scan['legacyParserRestartRecoveredAt'] = utcnow()
    with db: put_state(db, 'scan', scan)


def write_snapshot(db, output, status, error=None):
    scan = read_state(db, 'scan', {})
    count = db.execute('SELECT COUNT(*) FROM products').fetchone()[0]
    coverage = 'completePublicDirectory' if scan.get('complete') else 'partial'
    at = utcnow(); progress = {'scope': scan.get('scope', 'inStockPublicDirectory'), 'pagesCompleted': scan.get('pages', 0),
        'advertisedProducts': scan.get('firstTotal'), 'lastAdvertisedProducts': scan.get('lastTotal'), 'nextUrl': scan.get('nextUrl'),
        'uniqueObservedProducts': db.execute('SELECT COUNT(*) FROM seen').fetchone()[0], 'duplicateProducts': scan.get('duplicates', 0),
        'retainedPreviousItems': db.execute('SELECT COUNT(*) FROM products WHERE seen_run!=?', (scan.get('runId', ''),)).fetchone()[0],
        'excludedProducts': scan.get('exclusions', {}), 'traversalComplete': bool(scan.get('traversalComplete')),
        'scanStartedAt': scan.get('startedAt'), 'scanCompletedAt': scan.get('completedAt'),
        'transport': read_state(db, 'transportLastRun')}
    payload = {'meta': {'schemaVersion': 1, 'kind': 'retail', 'generatedAt': at, 'rowsValidated': True,
                       'coverage': coverage, 'rows': count, 'complete': bool(scan.get('complete')), **progress},
               'stores': [{'id': STORE, 'name': 'Card Rush', 'url': ORIGIN + '/product-list' if scan.get('scope') == 'allPublicProducts' else START, 'status': status,
                           'capturedAt': scan.get('lastSuccessAt'), 'error': error, 'coverage': coverage, **progress}]}
    if count:
        target = output / 'cardrush-retail.json.gz'; pending = target.with_name(target.name + '.tmp')
        try:
            with gzip.open(pending, 'wt', encoding='utf-8', compresslevel=6) as stream:
                stream.write('{"meta":' + json_text(payload['meta']) + ',"stores":' + json_text(payload['stores']) + ',"items":[')
                first = True
                for (raw,) in db.execute('SELECT payload FROM products ORDER BY id'):
                    row = json.loads(raw)
                    if error: row.update(failed=True, refreshError=error)
                    if not first: stream.write(',')
                    stream.write(json_text(row)); first = False
                stream.write(']}')
            pending.replace(target)
            if not error:
                last = output / 'cardrush-retail.last-success.json.gz'; temporary = last.with_name(last.name + '.tmp')
                try: shutil.copyfile(target, temporary); temporary.replace(last)
                finally: temporary.unlink(missing_ok=True)
        finally: pending.unlink(missing_ok=True)
    receipt = {'status': status, 'error': error, 'checkedAt': at, 'rows': count, 'snapshotAvailable': bool(count), **progress,
               'blockedUntil': scan.get('blockedUntil')}
    atomic_json(output / 'cardrush-retail-status.json', receipt)
    return receipt


def promote_full_scope(db, output, scan):
    """Archive the finished stock-only pass and seed an independent full pass."""
    if scan.get('scope') != 'inStockPublicDirectory' or not scan.get('traversalComplete'):
        raise ValueError('Full-scope promotion requires a traversed in-stock directory')
    write_snapshot(db, output, 'ok' if scan.get('complete') else 'partial')
    archive = output / 'cardrush-in-stock-seed.json.gz'
    source = output / 'cardrush-retail.json.gz'
    backup_sha = None
    if source.exists():
        pending = archive.with_name(archive.name + '.tmp')
        try: shutil.copyfile(source, pending); pending.replace(archive)
        finally: pending.unlink(missing_ok=True)
        h = hashlib.sha256()
        with archive.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''): h.update(chunk)
        backup_sha = h.hexdigest()
    previous = {**scan, 'seedSnapshotFile': archive.name if backup_sha else None,
                'seedSnapshotSha256': backup_sha, 'archivedAt': utcnow()}
    new = {'runId': uuid.uuid4().hex, 'scope': 'allPublicProducts', 'startedAt': utcnow(),
           'nextUrl': ORIGIN + '/product-list', 'pages': 0, 'duplicates': 0, 'exclusions': {},
           'complete': False, 'traversalComplete': False, 'seededFromInStockRun': scan['runId']}
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS in_stock_pages_archive AS SELECT * FROM pages WHERE 0')
        db.execute('DELETE FROM in_stock_pages_archive')
        db.execute('INSERT INTO in_stock_pages_archive SELECT * FROM pages')
        put_state(db, 'previousInStockScan', previous)
        for pid, raw in db.execute('SELECT id,payload FROM products'):
            row = json.loads(raw)
            row.update(failed=True, retainedPrevious=True,
                       retainedReason='Seeded from previous in-stock directory; original price, stock and time retained pending full-scope revalidation')
            db.execute('UPDATE products SET payload=? WHERE id=?', (json_text(row), pid))
        db.execute('DELETE FROM seen'); db.execute('DELETE FROM pages')
        put_state(db, 'preferredScope', 'allPublicProducts'); put_state(db, 'scan', new)
    return new


def collect(output_dir, max_pages=120, max_seconds=900, min_interval=1, refresh_hours=1,
            all_products=False, promote_to_full=False, fetcher=None, sleeper=time.sleep, clock=time.monotonic):
    output = Path(output_dir); output.mkdir(parents=True, exist_ok=True)
    transport = None
    if fetcher is None:
        from retail_http import PersistentHTTPFetch
        transport = PersistentHTTPFetch(max_response=MAX_BYTES, timeout=40, min_interval=max(1, min_interval),
            headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'text/html', 'Accept-Encoding': 'gzip'})
        fetcher = lambda url: fetch_html(url, transport)
    start_url = ORIGIN + '/product-list' if all_products else START
    scope = 'allPublicProducts' if all_products else 'inStockPublicDirectory'
    started = clock(); last_request = None; pages_this_call = 0
    http_stats = {'httpRetries': 0, 'transientHttpFailures': 0,
                  'maxHttpRetriesPerRequest': len(HTTP_RETRY_DELAYS)}
    with (output / 'cardrush-retail.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = database(output / 'cardrush-retail.sqlite3')
        try:
            upgrade_saved_identities(db)
            scan = read_state(db, 'scan', {})
            if scan.get('blockedUntil') and stamp(utcnow()) < stamp(scan['blockedUntil']):
                return write_snapshot(db, output, 'retained', 'Source access cooldown; no request attempted')
            if promote_to_full:
                if not all_products: raise ValueError('--promote-to-full requires --all-products')
                with db: put_state(db, 'preferredScope', 'allPublicProducts')
            preferred_full = read_state(db, 'preferredScope') == 'allPublicProducts'
            if scan.get('scope') == 'allPublicProducts': all_products = True
            elif scan.get('scope') == 'inStockPublicDirectory' and preferred_full:
                # Finish the already authorized stock pass before changing its
                # scope. The persisted preference advances the next timer run.
                if scan.get('traversalComplete'):
                    scan = promote_full_scope(db, output, scan); all_products = True
                else: all_products = False
            elif not scan and preferred_full: all_products = True
            start_url = ORIGIN + '/product-list' if all_products else START
            scope = 'allPublicProducts' if all_products else 'inStockPublicDirectory'
            if scan and scan.get('scope') != scope: raise ValueError('Existing checkpoint belongs to a different directory scope; use a separate output directory')
            if scan.get('traversalComplete') and stamp(utcnow()) - stamp(scan['completedAt']) < timedelta(hours=refresh_hours):
                return write_snapshot(db, output, 'ok' if scan.get('complete') else 'partial')
            recover_legacy_parser_checkpoint(db, scan)
            if not scan or scan.get('traversalComplete'):
                scan = {'runId': uuid.uuid4().hex, 'scope': scope, 'startedAt': utcnow(), 'nextUrl': start_url,
                        'pages': 0, 'duplicates': 0, 'exclusions': {}, 'complete': False, 'traversalComplete': False}
                with db:
                    db.execute('DELETE FROM seen'); db.execute('DELETE FROM pages'); put_state(db, 'scan', scan)
            def request(url, filename):
                nonlocal last_request
                def save_transport():
                    with db: put_state(db, 'transportLastRun', {**(transport.stats() if transport is not None else {}), **http_stats})
                retry_error = None
                for attempt in range(len(HTTP_RETRY_DELAYS) + 1):
                    pace_delay = max(0, max(1, min_interval) - (clock() - last_request)) if last_request is not None else 0
                    if attempt and clock() - started + pace_delay >= max_seconds:
                        http_stats['lastHttpRetryDecision'] = 'timeBudgetExhausted'
                        save_transport(); raise retry_error
                    if last_request is not None: sleeper(pace_delay)
                    if attempt and clock() - started >= max_seconds:
                        http_stats['lastHttpRetryDecision'] = 'timeBudgetExhausted'
                        save_transport(); raise retry_error
                    last_request = clock()
                    if attempt: http_stats['httpRetries'] += 1
                    try:
                        raw = fetcher(url)
                        if attempt: http_stats['lastHttpRetryDecision'] = 'recovered'
                        break
                    except HTTPError as error:
                        retry_error = error
                        http_stats.update(lastHttpStatus=error.code, lastHttpUrl=url)
                        # Close the failed response before waiting. Only ordinary
                        # transient server failures qualify; denials and 503 do
                        # not gain retries or lose their existing cooldown.
                        error.close()
                        if error.code not in TRANSIENT_HTTP:
                            http_stats['lastHttpRetryDecision'] = 'notRetryable'
                            raise
                        http_stats['transientHttpFailures'] += 1
                        if attempt == len(HTTP_RETRY_DELAYS):
                            http_stats['lastHttpRetryDecision'] = 'attemptsExhausted'
                            raise
                        delay = max(HTTP_RETRY_DELAYS[attempt],
                                    max(1, min_interval) - (clock() - last_request))
                        if clock() - started + delay >= max_seconds:
                            http_stats['lastHttpRetryDecision'] = 'timeBudgetExhausted'
                            raise
                        http_stats.update(lastHttpRetryDecision='waiting', lastHttpRetryDelaySeconds=delay)
                        save_transport()
                        sleeper(delay)
                        if clock() - started >= max_seconds:
                            http_stats['lastHttpRetryDecision'] = 'timeBudgetExhausted'
                            raise
                        http_stats['lastHttpRetryDecision'] = 'retrying'
                    finally:
                        save_transport()
                if not isinstance(raw, bytes) or len(raw) > MAX_BYTES: raise ValueError('Invalid or oversized source response')
                captured = utcnow(); atomic(output / filename, raw)
                atomic_json(output / (filename + '.receipt.json'), {'url': url, 'capturedAt': captured, 'bytes': len(raw), 'sha256': digest(raw)})
                return raw, captured
            policy = read_state(db, 'conditionPolicy')
            if not policy or stamp(utcnow()) - stamp(policy['capturedAt']) >= timedelta(hours=24):
                raw, at = request(CONDITION_URL, 'latest-condition.html'); policy = {**parse_condition_policy(raw), 'capturedAt': at}
                with db: put_state(db, 'conditionPolicy', policy)
            while scan.get('nextUrl') and pages_this_call < max_pages and clock() - started < max_seconds:
                url = scan['nextUrl']; raw, captured = request(url, 'latest-page.html')
                page = parse_listing(raw, url, captured, policy)
                with db:
                    for pid in page['sourceIds']:
                        if db.execute('INSERT OR IGNORE INTO seen VALUES (?)', (pid,)).rowcount == 0: scan['duplicates'] += 1
                    for row in page['items']:
                        db.execute('INSERT OR REPLACE INTO products VALUES (?,?,?)', (row['sourceProductId'], json_text(row), scan['runId']))
                    for excluded in page['exclusions']:
                        previous = db.execute('SELECT payload FROM products WHERE id=?', (excluded['sourceProductId'],)).fetchone()
                        if previous:
                            old = json.loads(previous[0]); old.update(quantity=None, stockStatus='unknown', failed=True, refreshError=excluded['reason'], stockEvidence='Current listing cannot be interpreted as an eligible single-card quote')
                            db.execute('UPDATE products SET payload=?,seen_run=? WHERE id=?', (json_text(old), scan['runId'], excluded['sourceProductId']))
                    counts = Counter(scan['exclusions']); counts.update(e['reason'] for e in page['exclusions']); scan['exclusions'] = dict(counts)
                    scan.setdefault('firstTotal', page['total']); scan['lastTotal'] = page['total']; scan['pages'] += 1
                    scan['countsDrifted'] = scan.get('countsDrifted', False) or page['total'] != scan['firstTotal']
                    scan.update(nextUrl=page['nextUrl'], lastSuccessAt=captured)
                    db.execute('INSERT OR REPLACE INTO pages VALUES (?,?,?,?,?,?,?)', (url, page['page'], captured, page['sha256'], len(page['sourceIds']), len(page['items']), json_text(page['exclusions'])))
                    if not page['nextUrl']:
                        observed = db.execute('SELECT COUNT(*) FROM seen').fetchone()[0]
                        scan.update(traversalComplete=True, completedAt=captured,
                                    complete=not scan['countsDrifted'] and not scan['duplicates'] and observed == page['total'])
                        # A vanished in-stock listing is unknown, never a measured zero.
                        for pid, raw_old in db.execute('SELECT id,payload FROM products WHERE seen_run!=?', (scan['runId'],)):
                            old = json.loads(raw_old); old.update(quantity=None, stockStatus='unknown', failed=True,
                                stockEvidence='Not seen in the completed public in-stock traversal; current availability unknown',
                                stockObservedAt=captured, refreshError='Not observed in the latest directory traversal')
                            db.execute('UPDATE products SET payload=? WHERE id=?', (json_text(old), pid))
                    put_state(db, 'scan', scan)
                pages_this_call += 1
            result = write_snapshot(db, output, 'ok' if scan.get('complete') else 'partial')
            result['pagesThisRun'] = pages_this_call
            return result
        except Exception as error:
            scan = read_state(db, 'scan', {})
            if isinstance(error, HTTPError) and error.code in BLOCKED:
                scan['blockedUntil'] = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(timespec='seconds')
            # Parsing is performed before a page transaction. Its failure must
            # retain the same cursor, not erase previously validated pages.
            with db: put_state(db, 'scan', scan)
            message = type(error).__name__ + ': ' + str(error)
            if isinstance(error, HTTPError): error.close()
            return write_snapshot(db, output, 'retained' if db.execute('SELECT COUNT(*) FROM products').fetchone()[0] else 'error', message)
        finally:
            db.close()
            if transport is not None: transport.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--max-pages', type=int, default=120)
    parser.add_argument('--max-seconds', type=float, default=900)
    parser.add_argument('--min-interval', type=float, default=1)
    parser.add_argument('--refresh-hours', type=float, default=1)
    parser.add_argument('--all-products', action='store_true', help='Scan all SKUs; default prioritizes the official in-stock filter')
    parser.add_argument('--promote-to-full', action='store_true', help='With --all-products, finish the existing in-stock pass, archive it, then continue the full catalog in this same database. Future runs retain full scope.')
    args = parser.parse_args()
    if args.max_pages < 1 or args.max_seconds < 1 or args.min_interval < 1 or args.refresh_hours <= 0: parser.error('Positive bounds required; min-interval must be at least one second')
    result = collect(**vars(args)); print(json.dumps(result, ensure_ascii=False))
    return 0 if result['snapshotAvailable'] else 1


if __name__ == '__main__': raise SystemExit(main())
