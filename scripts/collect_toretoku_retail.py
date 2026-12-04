#!/usr/bin/env python3
"""Bounded, resumable Toretoku public sale inventory; never touch its buylist.

Two explicit official Foil filters prove finish, rather than interpreting the
absence of a badge. Source quantities come only from visible 在庫数, never the
cart selector, restock news, or buy limits. Ordinary direct GETs only; no retries
or alternative routes after access restrictions. The scope is in-stock sales.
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
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from hareruya_capture import Document

ORIGIN = 'https://www.toretoku.jp'
POLICY_URL = ORIGIN + '/rank'
STORE = 'toretoku'
STARTS = [ORIGIN + '/item?genre=2&stock=1&number=250&selectFoil2=' + str(n) for n in (0, 1)]
BLOCKED = {401, 403, 429, 451}
MAX_BYTES = 16 * 1024 * 1024
SPECIAL = re.compile(r'サージ|エッチング|テクスチャ|ギャラクシー|コンフェッティ|フラクチャー|オイルスリック|ダブルレインボウ|レイズド|ネオン|ハロー|リップル|ファセット|マナ\s*(?:foil|フォイル)|surge|etched|textured|galaxy|confetti|fracture|oil.slick|raised|neon|halo|ripple|fractured|mana\s*foil', re.I)


def utcnow(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def stamp(value): return datetime.fromisoformat(value.replace('Z', '+00:00'))
def sha256(raw): return hashlib.sha256(raw).hexdigest()
def text_json(obj): return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def atomic(path, raw):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    try:
        temp.write_bytes(raw); temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def save_json(path, obj):
    raw = text_json(obj).encode()
    atomic(path, gzip.compress(raw, mtime=0) if str(path).endswith('.gz') else raw)


def official_url(url, listing=False):
    p = urlsplit(url)
    if p.scheme != 'https' or p.netloc != 'www.toretoku.jp' or p.fragment:
        raise ValueError('Unexpected public source host')
    if listing:
        q = parse_qs(p.query, keep_blank_values=True)
        if p.path != '/item' or set(q) - {'genre', 'stock', 'number', 'selectFoil2', 'page'}:
            raise ValueError('Unexpected listing path or filters')
        if any(len(v) != 1 for v in q.values()): raise ValueError('Repeated listing filter')
        if any(q.get(k) != [v] for k, v in [('genre', '2'), ('stock', '1'), ('number', '250')]):
            raise ValueError('Only MTG in-stock 250-item pages are supported')
        if q.get('selectFoil2') not in (['0'], ['1']): raise ValueError('Explicit finish filter required')
        if not q.get('page', ['1'])[0].isdigit() or int(q.get('page', ['1'])[0]) < 1:
            raise ValueError('Invalid page')
    elif p.path != '/rank' and p.path != '/item' and not re.fullmatch(r'/item/details/\d+', p.path):
        raise ValueError('Unexpected public source path')
    return url


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        official_url(newurl, listing=urlsplit(req.full_url).path == '/item')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_html(url):
    official_url(url, listing=urlsplit(url).path == '/item')
    # No proxy, credentials, cookies, retry or challenge handling.
    opener = build_opener(ProxyHandler({}), OfficialRedirect())
    with opener.open(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'text/html', 'Accept-Encoding': 'gzip'}), timeout=40) as response:
        official_url(response.geturl(), listing=urlsplit(url).path == '/item')
        if response.status != 200: raise ValueError(f'HTTP {response.status}')
        raw = response.read(MAX_BYTES + 1)
        encoding = response.headers.get('Content-Encoding', '').lower()
    if len(raw) > MAX_BYTES: raise ValueError('Public page exceeds bounded size')
    if encoding == 'gzip':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
            raw = compressed.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES: raise ValueError('Uncompressed public page exceeds bounded size')
    elif encoding not in ('', 'identity'): raise ValueError('Unsupported source compression')
    return raw


def node_with(root, cls):
    return next(root.find_all(lambda n: n.has_class(cls)), None)


def policy_evidence(raw):
    root = Document(raw.decode('utf-8')).root
    blocks = list(root.find_all(lambda n: n.has_class('rankSupplementBlock')))
    text = next((unicodedata.normalize('NFKC', b.text()) for b in blocks if 'MTG' in b.text()), '')
    for grade, code in [('NM', 'A'), ('EX', 'B'), ('PLD', 'C'), ('HPLD', 'D')]:
        if not re.search(r'\(' + grade + r'\)\s*→\s*ランク' + code, text):
            raise ValueError('MTG condition mapping changed or missing; do not assume NM')
    return {'url': POLICY_URL, 'sha256': sha256(raw), 'mapping': {'A': 'NM', 'B': 'EX', 'C': 'PLD', 'D': 'HPLD'}}


def parse_listing(raw, url, captured_at, policy):
    official_url(url, listing=True)
    query = parse_qs(urlsplit(url).query); phase = query['selectFoil2'][0]
    page = int(query.get('page', ['1'])[0])
    root = Document(raw.decode('utf-8')).root
    # Verify that the server actually honored the requested filters.
    for name, value in [('genre', '2'), ('stock', '1'), ('selectFoil2', phase)]:
        checked = {n.attrs.get('value') for n in root.find_all(lambda n: n.tag == 'input' and n.attrs.get('name') == name and 'checked' in n.attrs)}
        # Desktop/sidebar duplicate the same controls. The official Foil form
        # also leaves the blank "all" radio checked alongside the selected 0.
        if checked - {''} != {value}: raise ValueError('Public directory filter differs: ' + name)
    listing = node_with(root, 'resultList')
    if listing is None: raise ValueError('Public result list missing')
    blocks = list(listing.find_all(lambda n: n.has_class('js_cartInsertArea')))
    if len(blocks) > 250: raise ValueError('Unexpected result page size')
    links = list(root.find_all(lambda n: n.tag == 'a' and n.has_class('js_paginate')))
    next_links = {urljoin(url, n.attrs.get('href', '')) for n in links if n.attrs.get('rel') == 'next'}
    if len(next_links) > 1: raise ValueError('Conflicting next-page links')
    next_url = next(iter(next_links), None)
    pages = [page]
    for link in links:
        candidate = urljoin(url, link.attrs.get('href', '')); official_url(candidate, listing=True)
        cq = parse_qs(urlsplit(candidate).query)
        if cq['selectFoil2'] != [phase]: raise ValueError('Pagination changes finish scope')
        pages.append(int(cq.get('page', ['1'])[0]))
    total_pages = max(pages)
    if next_url and int(parse_qs(urlsplit(next_url).query).get('page', ['1'])[0]) != page + 1:
        raise ValueError('Pagination skips a page')
    if next_url and len(blocks) != 250: raise ValueError('Non-final public page is incomplete')
    if bool(next_url) != (total_pages > page): raise ValueError('Pagination does not reach advertised final page')
    if not blocks and page != 1: raise ValueError('Unexpected empty continuation page')
    rows, exclusions, ids = [], [], set()
    digest = sha256(raw)
    for block in blocks:
        sku_node = node_with(block, 'js_itemId') or node_with(block, 'js_hidSkuForFavorite')
        sku = sku_node.attrs.get('value', '') if sku_node else ''
        if not re.fullmatch(r'[A-Za-z0-9_-]+', sku) or sku in ids: raise ValueError('Missing or repeated retail SKU')
        ids.add(sku)
        title_node = node_with(block, 'name'); model_node = node_with(block, 'modelNumber')
        title = title_node.text() if title_node else ''
        model = model_node.text() if model_node else ''
        link = next(title_node.find_all(lambda n: n.tag == 'a'), None) if title_node else None
        if not link or not title: raise ValueError('Missing public product title/link')
        # Visible grid text is shortened with "..."; title carries the full name.
        title = link.attrs.get('title') or title
        source_url = official_url(urljoin(ORIGIN, link.attrs.get('href', '')))
        pid = re.fullmatch(r'/item/details/(\d+)', urlsplit(source_url).path)
        if not pid: raise ValueError('Missing product detail identity')
        category_node = node_with(block, 'js_category')
        category = category_node.attrs.get('value', '') if category_node else ''
        model_match = re.fullmatch(r'([A-Za-z0-9]{2,8})-([0-9]+[A-Za-z★☆*]*)', model)
        if not model_match or not category.startswith('MTG/') or re.search(r'福袋|未開封|BOX|パック|サプライ|セット販売', title):
            exclusions.append({'sourceProductId': sku, 'rawName': title, 'modelNumber': model, 'reason': 'notVerifiedSingleCard'}); continue
        price_node = node_with(block, 'price'); grade_node = node_with(price_node, 'rankIcon') if price_node else None
        if not price_node or not grade_node: raise ValueError('Sale price/grade missing: ' + sku)
        grade = grade_node.text()
        # Visible current tax-inclusive amount. Analytics/js_notaxPrice are tax-exclusive.
        price_text = price_node.text(); amounts = re.findall(r'([\d,]+)\s*円', price_text)
        if len(amounts) != 1: raise ValueError('Ambiguous current sale price: ' + sku)
        price = int(amounts[0].replace(',', ''))
        if price <= 0: raise ValueError('Non-positive sale price: ' + sku)
        stock_node = node_with(block, 'stock'); stock_text = stock_node.text() if stock_node else ''
        count = re.fullmatch(r'在庫数\s*[:：]\s*([\d,]+)', stock_text)
        quantity = int(count[1].replace(',', '')) if count else None
        status = 'in_stock' if quantity is not None and quantity > 0 else 'out_of_stock' if quantity == 0 else 'unknown'
        if stock_text in ('在庫なし', '売り切れ', 'SOLD OUT'): quantity, status = 0, 'out_of_stock'
        elif stock_text in ('在庫あり', '在庫有り'): status = 'in_stock'
        lang_node = node_with(block, 'language'); language_raw = lang_node.text() if lang_node else ''
        language = {'日本語': 'JP', '英語': 'EN'}.get(language_raw, 'unknown')
        foil_badge = node_with(block, 'foil')
        if phase == '0' and foil_badge: raise ValueError('Foil badge contradicts nonfoil filter')
        finish = 'foil' if phase == '1' else 'nonfoil'
        # Only source annotation brackets may identify a special treatment; names
        # such as Primal Surge or Etched Oracle must not trigger this rule.
        annotations = re.findall(r'[（(【\[]([^）)】\]]+)[）)】\]]', title)
        special = next((s for s in annotations if SPECIAL.search(s) or
                        (re.search(r'foil|フォイル', s, re.I) and not re.fullmatch(r'\s*(?:foil|フォイル)\s*', s, re.I))), None)
        if special: finish = 'etched' if re.search(r'エッチング|etched', special, re.I) else 'special'
        grade_condition = 'NM' if grade == 'A' else 'PLD' if grade in ('B', 'C', 'D') else 'unknown'
        if not policy or policy.get('mapping', {}).get(grade) != {'A': 'NM', 'B': 'EX', 'C': 'PLD', 'D': 'HPLD'}.get(grade):
            grade_condition = 'unknown'
        image = next(block.find_all(lambda n: n.tag == 'img'), None)
        rows.append({'id': sku, 'store': STORE, 'sourceProductId': sku, 'sourceDetailId': pid[1],
                     'sourceUrl': source_url, 'sourceListUrl': url, 'sourceSha256': digest,
                     'capturedAt': captured_at, 'productType': 'card', 'unit': 'card',
                     'rawName': title, 'nameJa': title if re.search(r'[\u3040-\u30ff\u3400-\u9fff]', title) else '',
                     'name': '' if re.search(r'[\u3040-\u30ff\u3400-\u9fff]', title) else title,
                     'modelNumber': model, 'rawSet': model_match[1], 'set': model_match[1].lower(),
                     'collectorNumber': model_match[2], 'language': language, 'languageRaw': language_raw,
                     'finish': finish, 'foil': finish == 'foil' if finish in ('foil', 'nonfoil') else None,
                     'finishEvidence': 'Official selectFoil2=' + phase + ' filter; original badge/title retained',
                     'treatmentMarkers': annotations, 'variant': ' '.join(annotations),
                     'condition': grade_condition, 'conditionRaw': grade,
                     'conditionBasis': 'MTG-specific official rank policy: A=NM, B=EX, C=PLD, D=HPLD',
                     'conditionPolicyUrl': POLICY_URL, 'conditionPolicySha256': policy.get('sha256') if policy else None,
                     'saleJpy': price, 'currency': 'JPY', 'taxIncluded': True,
                     'quantity': quantity, 'stockStatus': status, 'stockEvidence': stock_text or None,
                     'image': image.attrs.get('src', '') if image else '', 'category': category,
                     'matchStatus': 'unmatched', 'failed': False})
    return {'items': rows, 'exclusions': exclusions, 'observedItems': len(blocks), 'nextUrl': next_url,
            'page': page, 'phase': int(phase), 'totalPages': total_pages, 'sha256': digest, 'sourceIds': sorted(ids)}


def read_state(path):
    if not path.exists(): return {'schemaVersion': 1, 'rows': {}, 'seen': [], 'cursor': STARTS[0], 'cycleStartedAt': None}
    state = json.loads(gzip.decompress(path.read_bytes()))
    if state.get('schemaVersion') != 1 or not isinstance(state.get('rows'), dict): raise ValueError('Invalid saved retail state')
    return state


def snapshot(state, status, at):
    rows = list(state['rows'].values())
    complete = state.get('scanFinished', False) and status == 'ok' and not state.get('issues')
    return {'meta': {'schemaVersion': 1, 'kind': 'retail', 'rowsValidated': True, 'generatedAt': at,
                     'scope': 'inStockPublicDirectory', 'coverage': 'inStockPublicDirectory' if complete else 'partial',
                     'complete': complete, 'scanFinished': state.get('scanFinished', False),
                     'nextUrl': state.get('cursor'), 'nextPage': int(parse_qs(urlsplit(state['cursor']).query).get('page', ['1'])[0]) if state.get('cursor') else None,
                     'observedItems': len(state.get('seenSourceIds', state.get('seen', []))),
                     'observedCardQuotes': len(state.get('seen', [])), 'totalPages': sum(state.get('phasePages', {}).values()),
                     'cycleStartedAt': state.get('cycleStartedAt'), 'lastSuccessfulAt': state.get('lastSuccessfulAt'),
                     'lastAttemptAt': at, 'blockedUntil': state.get('blockedUntil'), 'error': state.get('error'),
                     'issues': state.get('issues', []),
                     'conditionCounts': dict(Counter(row['condition'] for row in rows))},
            'stores': [{'id': STORE, 'name': 'トレトク', 'url': ORIGIN + '/mtg', 'kind': 'retail',
                        'status': status, 'coverageStatus': 'inStockPublicDirectory',
                        'capturedAt': state.get('lastSuccessfulAt'), 'quotes': len(rows)}], 'items': rows}


def prune_evidence(out, state):
    """Keep two collection cycles plus every hash still referenced by rows."""
    keep = set(state.get('cycleHashes', [])) | set(state.get('previousCycleHashes', []))
    keep.update(state.get('failedResponseHashes', [])[-2:])
    keep.update(row.get('sourceSha256') for row in state['rows'].values())
    keep.update(row.get('conditionPolicySha256') for row in state['rows'].values())
    keep.add(state.get('conditionPolicy', {}).get('sha256'))
    for directory, suffix in [('evidence', '.html.gz'), ('receipts', '.json')]:
        for path in (out / directory).glob('*' + suffix):
            digest = path.name[:-len(suffix)]
            if re.fullmatch(r'[a-f0-9]{64}', digest) and digest not in keep: path.unlink()


def add_issue(state, code, detail):
    issue = {'code': code, 'detail': str(detail)}
    issues = state.setdefault('issues', [])
    if issue not in issues and len(issues) < 200: issues.append(issue)


def collect(output_dir, max_pages=120, max_seconds=900, min_interval=1, refresh_hours=1, fetch=fetch_html):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    with (out / 'toretoku-retail.lock').open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return {'status': 'alreadyRunning', 'pagesFetched': 0}
        state_path = out / 'toretoku-retail-state.json.gz'; state = read_state(state_path)
        at = utcnow()
        if state.get('blockedUntil') and stamp(state['blockedUntil']) > stamp(at):
            return {'status': 'cooldown', 'pagesFetched': 0, 'blockedUntil': state['blockedUntil']}
        if state.get('scanFinished') and state.get('completedAt') and stamp(at) - stamp(state['completedAt']) < timedelta(hours=refresh_hours):
            return {'status': 'fresh', 'pagesFetched': 0, 'items': len(state['rows'])}
        if state.get('scanFinished') or not state.get('cycleStartedAt'):
            state.update(cursor=STARTS[0], seen=[], seenSourceIds=[], cycleStartedAt=at, scanFinished=False, phasePages={}, issues=[],
                         previousCycleHashes=state.get('cycleHashes', []), cycleHashes=[])
            # Previously stocked rows are pending revalidation, never re-dated.
            state['rows'] = {key: {**row, 'failed': True} for key, row in state['rows'].items()}
        started = time.monotonic(); pages = 0; status = 'partial'; last_request = None
        def get(url):
            nonlocal last_request
            if last_request is not None:
                time.sleep(max(0, min_interval - (time.monotonic() - last_request)))
            if time.monotonic() - started >= max_seconds: raise TimeoutError('Bounded capture budget exhausted')
            last_request = time.monotonic(); raw = fetch(url)
            digest = sha256(raw)
            # Pending responses may be login/maintenance/schema-error pages.
            # They are never accepted into the unbounded successful-cycle list.
            state['pendingResponseHash'] = digest
            evidence = out / 'evidence' / (digest + '.html.gz')
            if not evidence.exists(): atomic(evidence, gzip.compress(raw, mtime=0))
            return raw
        def checkpoint():
            save_json(state_path, state)
            save_json(out / 'toretoku-retail.json.gz', snapshot(state, status, utcnow()))
            prune_evidence(out, state)
        try:
            policy_raw = get(POLICY_URL); policy = policy_evidence(policy_raw)
            state['conditionPolicy'] = policy
            state.pop('pendingResponseHash', None)
            while state.get('cursor') and pages < max_pages and time.monotonic() - started < max_seconds:
                url = state['cursor']; raw = get(url); captured = utcnow()
                parsed = parse_listing(raw, url, captured, policy)
                hashes = state.setdefault('cycleHashes', [])
                if parsed['sha256'] not in hashes: hashes.append(parsed['sha256'])
                state.pop('pendingResponseHash', None)
                seen = set(state['seen'])
                source_seen = set(state.get('seenSourceIds', []))
                for sku in parsed['sourceIds']:
                    if sku in source_seen: add_issue(state, 'repeatedSourceSku', sku)
                    source_seen.add(sku)
                state['seenSourceIds'] = sorted(source_seen)
                for row in parsed['items']:
                    state['rows'][row['sourceProductId']] = row; seen.add(row['sourceProductId'])
                state['seen'] = sorted(seen)
                previous_pages = state['phasePages'].get(str(parsed['phase']))
                if previous_pages is not None and previous_pages != parsed['totalPages']:
                    add_issue(state, 'sourcePageCountChanged', f"{parsed['phase']}:{previous_pages}->{parsed['totalPages']}")
                state['phasePages'][str(parsed['phase'])] = parsed['totalPages']
                state['cursor'] = parsed['nextUrl'] or (STARTS[1] if parsed['phase'] == 0 else None)
                state['lastSuccessfulAt'] = captured; state['error'] = None; state['blockedUntil'] = None
                receipt = {k: v for k, v in parsed.items() if k != 'items'}
                receipt.update(url=url, capturedAt=captured, quotes=len(parsed['items']))
                save_json(out / 'receipts' / (parsed['sha256'] + '.json'), receipt)
                pages += 1
                if not state['cursor']:
                    # Not seen in a complete new in-stock pass: remove, not invent zero.
                    state['rows'] = {key: row for key, row in state['rows'].items() if key in seen}
                    state.update(scanFinished=True, completedAt=captured); status = 'ok'
                checkpoint()
        except Exception as error:
            blocked = isinstance(error, HTTPError) and error.code in BLOCKED
            status = 'blocked' if blocked else 'retained' if state['rows'] else 'error'
            state['error'] = f'{type(error).__name__}: {error}'
            failed_hash = state.pop('pendingResponseHash', None)
            if failed_hash:
                failed_hashes = [h for h in state.get('failedResponseHashes', []) if h != failed_hash]
                state['failedResponseHashes'] = (failed_hashes + [failed_hash])[-2:]
            if isinstance(error, HTTPError): error.close()
            state['lastAttemptAt'] = utcnow()
            if blocked: state['blockedUntil'] = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat(timespec='seconds')
            checkpoint()
        else:
            checkpoint()
        return {'status': status, 'pagesFetched': pages, 'items': len(state['rows']), 'nextUrl': state.get('cursor'),
                'error': state.get('error'), 'output': str(out / 'toretoku-retail.json.gz')}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir', required=True)
    p.add_argument('--max-pages', type=int, default=120)
    p.add_argument('--max-seconds', type=int, default=900)
    p.add_argument('--min-interval', type=float, default=1)
    p.add_argument('--refresh-hours', type=float, default=1)
    args = p.parse_args()
    if not 1 <= args.max_pages <= 500 or not 1 <= args.max_seconds <= 3600 or not 0.2 <= args.min_interval <= 60 or not 0.1 <= args.refresh_hours <= 168:
        p.error('Invalid bounded collection limits')
    result = collect(args.output_dir, args.max_pages, args.max_seconds, args.min_interval, args.refresh_hours)
    print(text_json(result), flush=True)
    return 1 if result['status'] in ('blocked', 'retained', 'error') else 0


if __name__ == '__main__': raise SystemExit(main())
