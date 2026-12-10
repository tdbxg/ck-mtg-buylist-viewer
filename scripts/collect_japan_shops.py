"""Bounded, replayable snapshots of officially linked Japanese store buylists."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from hareruya_capture import Document
from hareruya_bulk_prints import read_cards
from build_hareruya_opportunities import name_key, number, SPECIAL

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    'bigmagic': {'name': 'BIGMAGIC 秋叶原', 'url': 'https://stores.bigmagic.net/akihabara', 'coverage': '官网导航列出的全部 MTG 公开清单；不代表未公开的店内库存'},
    'toretoku': {'name': 'トレトク', 'url': 'https://kaitori-toretoku.jp/buypricelist/mtg', 'coverage': '官方精选回收清单，不代表全店目录'},
}
ALIASES = {'2ED': '2ed', '3ED': '3ed', '4ED': '4ed', '5ED': '5ed', '6ED': '6ed', '7ED': '7ed', '8ED': '8ed', '9ED': '9ed', '10ED': '10e'}
BIGMAGIC_ORIGIN = 'https://stores.bigmagic.net'
MAX_BYTES = 8 * 1024 * 1024


def discover_bigmagic(script):
    """Read the actual official banner configuration, never enumerate IDs."""
    labels = dict(re.findall(r'case"([a-z]+)":return"([^";]+)"', script))
    result = []
    for slug, body in re.findall(r'case"([a-z]+)":return\[(.*?)\](?=;case|;default)', script):
        for banner, type_id in re.findall(r'\{src:"([^"]*MTG[^"]*)",id:(\d+)\}', body):
            path = '/' + slug + '/buyinglist?id=' + type_id
            finish = 'nonfoil' if 'NON_FOIL' in banner else 'foil' if 'FOIL' in banner else 'unknown'
            result.append({'store': 'bigmagic' if slug == 'akihabara' else 'bigmagic_' + slug,
                           'slug': slug, 'name': 'BIGMAGIC ' + labels.get(slug, slug),
                           'typeId': type_id, 'banner': banner, 'finish': finish,
                           'path': path, 'url': BIGMAGIC_ORIGIN + path,
                           'file': 'bigmagic-' + slug + '-' + type_id + '.html'})
    if not result or len({x['url'] for x in result}) != len(result):
        raise ValueError('Official MTG directory configuration is absent or duplicated')
    return result


def bigmagic_document(page, expected_path, type_id, expected_store_id=None, finish='unknown'):
    found = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    heading = 'Magic The Gathering' + (' Non Foil' if finish == 'nonfoil' else ' Foil' if finish == 'foil' else '')
    if not found or heading not in page:
        raise ValueError('Expected the official MTG list heading')
    data = json.loads(found[1])['props']['pageProps']
    if str(data.get('typeId')) != str(type_id) or data.get('storePath') != expected_path:
        raise ValueError('Wrong store or product type')
    if expected_store_id is not None and data.get('storeId') != expected_store_id:
        raise ValueError('Wrong official store ID')
    rows = data.get('data')
    if not isinstance(rows, list):
        raise ValueError('Official list has no complete data array')
    if not rows and data.get('isEmpty') is not True:
        raise ValueError('Empty array without the official empty-list marker')
    if rows and data.get('isEmpty') is True:
        raise ValueError('Contradictory official empty-list marker')
    if len({str(row.get('id')) for row in rows}) != len(rows):
        raise ValueError('Repeated source product ID in the full embedded list')
    for row in rows:
        if not str(row.get('id', '')).strip() or row.get('id') is None:
            raise ValueError('Source product ID is missing')
        if row.get('store_id') is not None and row.get('store_id') != data.get('storeId'):
            raise ValueError('Source row belongs to a different store')
        if row.get('type_id') is not None and str(row['type_id']) != str(type_id):
            raise ValueError('Source row belongs to a different list')
    return data


def parse_bigmagic(page, expected_path='/akihabara/buyinglist?id=1', type_id='1',
                   expected_store_id=None, finish='nonfoil'):
    data = bigmagic_document(page, expected_path, type_id, expected_store_id, finish)
    result = []
    for row in data['data']:
        price = int(row.get('buying_price') or 0)
        if row.get('rarity') == 'Supply' or price <= 0:
            continue
        sealed = row.get('rarity') in ('Pack', 'Box', 'Set')
        text = str(row.get('sub_name', ''))
        row_finish = finish
        if finish == 'unknown':
            if re.search(r'non[ -]?foil|ノンフォイル|非foil', text, re.I): row_finish = 'nonfoil'
            elif re.search(r'foil|フォイル', text, re.I): row_finish = 'foil'
        langs = ['JP', 'EN'] if '日・英' in text else ['EN'] if '英語' in text else ['JP'] if '日本語' in text else []
        parts = re.split(r'\s*(?<!/)/(?!/)\s*', str(row['name']), maxsplit=1)
        for lang in langs or ['unknown']:
            result.append({'id': str(row['id']) + '-' + lang, 'sourceProductId': str(row['id']),
                           'productType': 'sealed' if sealed else 'card',
                           'unit': str(row['rarity']).lower() if sealed else 'card',
                           'condition': 'unknown' if sealed else 'NM', 'conditionRaw': '',
                           'conditionBasis': 'Official standard buylist baseline' if not sealed else 'Sealed product; condition not specified',
                           'finish': 'not_applicable' if sealed else row_finish,
                           'name': parts[-1] if len(parts) > 1 else (str(row['name']) if sealed else ''),
                           'nameJa': parts[0], 'rawName': row['name'], 'rawSet': row['series'],
                           'collectorNumber': str(row.get('card_number') or '').strip('- '), 'language': lang,
                           'foil': None if sealed or row_finish == 'unknown' else row_finish == 'foil',
                           'finishEvidence': 'Sealed product' if sealed else 'Official list heading/banner or explicit source variant: ' + row_finish,
                           'sourceListId': str(type_id),
                           'variant': text, 'comment': row.get('comment', ''), 'buyJpy': price, 'image': ''})
    return result


def parse_toretoku(page):
    result = []
    for node in Document(page).root.find_all(lambda n: n.tag == 'li' and 'data-modelnumber' in n.attrs):
        a = node.attrs
        match = re.fullmatch(r'([A-Z0-9]{2,6})-(.+)', a['data-modelnumber'])
        if not match or not a.get('data-price', '').isdigit():
            continue
        image = next(node.find_all(lambda n: n.tag == 'img'), None)
        name = (image.attrs.get('alt') if image else '') or a.get('data-name', '').split(' ' + a['data-modelnumber'])[0]
        lang = {'英語': 'EN', '日本語': 'JP'}.get(a.get('data-language'), 'unknown')
        foil = True if re.search(r'foil|フォイル', name, re.I) else None
        result.append({'id': hashlib.sha256((a['data-name'] + lang).encode()).hexdigest()[:20],
                       'name': name if lang == 'EN' else '', 'nameJa': name if lang == 'JP' else '',
                       'rawName': a['data-name'], 'rawSet': match[1], 'collectorNumber': match[2],
                       'language': lang, 'foil': foil, 'finishEvidence': 'Explicit foil marker' if foil else 'Finish not explicit in source',
                       'variant': name, 'comment': '', 'buyJpy': int(a['data-price']),
                       'image': image.attrs.get('src', '') if image else ''})
    return result


def index_prints(cards, aliases):
    by_set = defaultdict(list)
    for card in cards:
        if card.get('lang') != 'en' or card.get('oversized'):
            continue
        names = {name_key(card.get('name', ''))} | aliases.get(name_key(card.get('name', '')), set())
        if card.get('printed_name'): names.add(name_key(card['printed_name']))
        images = card.get('image_uris') or (card.get('card_faces') or [{}])[0].get('image_uris') or {}
        by_set[card['set']].append({
            'id': card.get('id'), 'name': card.get('name'), 'set': card['set'],
            'collector_number': card.get('collector_number'),
            'finishes': card.get('finishes', []),
            'image_uris': {'normal': images.get('normal')}, '_names': names,
        })
    return by_set


def resolve(row, index):
    if row.get('productType') == 'sealed':
        return {**row, 'set': row.get('rawSet', '').lower(), 'matchStatus': 'sealedProduct'}
    raw_set = row['rawSet']; base = raw_set.split('-', 1)[0]
    code = ALIASES.get(base, base.lower())
    candidates = index.get(code, [])
    wanted = name_key(row.get('name') or row.get('nameJa'))
    # Strip only explicit descriptive suffixes, never replace a different name.
    clean = re.sub(r'[（(](?:ボーダーレス|拡張|旧枠|Foil|FOIL)[）)]', '', row.get('name') or row.get('nameJa') or '')
    candidates = [c for c in candidates if wanted in c['_names'] or name_key(clean) in c['_names']]
    if row.get('collectorNumber'):
        candidates = [c for c in candidates if number(c.get('collector_number')) == number(row['collectorNumber'])]
    elif '-' in raw_set or row.get('variant', '').startswith('拡張'):
        return {**row, 'set': code, 'matchStatus': 'variantUnverified'}
    if row.get('foil') is not None:
        finish = 'foil' if row['foil'] else 'nonfoil'
        candidates = [c for c in candidates if finish in c.get('finishes', [])]
    if SPECIAL.search(row.get('variant', '') + ' ' + row.get('comment', '')):
        return {**row, 'set': code, 'matchStatus': 'specialFinish'}
    if len(candidates) != 1:
        return {**row, 'set': code, 'matchStatus': 'ambiguousPrint' if candidates else 'unmatched'}
    card = candidates[0]
    foil = row.get('foil')
    if foil is None and card.get('finishes') == ['nonfoil']:
        foil = False
    status = 'verified' if foil is not None and row['language'] in ('EN', 'JP') else 'finishUnspecified'
    images = card.get('image_uris') or (card.get('card_faces') or [{}])[0].get('image_uris') or {}
    return {**row, 'set': code, 'collectorNumber': str(card['collector_number']), 'scryfallId': card['id'],
            'name': card['name'], 'foil': foil, 'sourceImage': row.get('sourceImage') or row.get('image'), 'image': images.get('normal') or row.get('image'),
            'matchStatus': status, 'matchEvidence': 'Official complete print catalog: exact set, name, number or unique printing, and finish'}


class Capture:
    def __init__(self, from_dir=None, evidence_dir=None, fetch=None, min_interval=1, max_requests=24):
        self.from_dir = Path(from_dir) if from_dir else None
        self.evidence_dir = Path(evidence_dir) if evidence_dir else None
        self.fetch = fetch or self.download
        self.min_interval, self.max_requests = min_interval, max_requests
        self.requests, self.last_request, self.receipts = 0, None, []
        self.recorded = []
        if self.from_dir:
            for name in ('discovery-receipt.json', 'bigmagic-catalogs.json', 'capture-receipt.json'):
                path = self.from_dir / name
                if path.exists():
                    obj = json.loads(path.read_text())
                    self.recorded.extend(obj if isinstance(obj, list) else obj.get('catalogs', obj.get('requests', [])))

    @staticmethod
    def download(url):
        with urlopen(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0'}), timeout=30) as response:
            return response.read(MAX_BYTES + 1)

    def get(self, url, filename, legacy_name=None):
        at = datetime.now(timezone.utc).isoformat(timespec='seconds')
        receipt = {'url': url, 'checkedAt': at}
        try:
            if self.from_dir:
                known = next((x for x in reversed(self.recorded) if x.get('url') == url and x.get('file')), {})
                path = self.from_dir / known.get('file', filename)
                if not path.exists() and legacy_name:
                    path = self.from_dir / legacy_name
                if self.from_dir.resolve() not in path.resolve().parents:
                    raise ValueError('Replay evidence path escapes its directory')
                raw = path.read_bytes()
                if known.get('sha256') and hashlib.sha256(raw).hexdigest() != known['sha256']:
                    raise ValueError('Replay evidence hash differs from its receipt')
                captured = known.get('capturedAt') or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec='seconds')
                receipt['replayFile'] = str(path)
            else:
                if self.requests >= self.max_requests:
                    raise ValueError('Public request budget exhausted; retaining earlier scope')
                if self.last_request is not None:
                    time.sleep(max(0, self.min_interval - (time.monotonic() - self.last_request)))
                self.requests += 1
                self.last_request = time.monotonic()
                raw = self.fetch(url)
                captured = datetime.now(timezone.utc).isoformat(timespec='seconds')
            if len(raw) > MAX_BYTES:
                raise ValueError('Unexpected response size')
            digest = hashlib.sha256(raw).hexdigest()
            receipt.update(capturedAt=captured, sha256=digest, bytes=len(raw), status='ok')
            if self.evidence_dir:
                self.evidence_dir.mkdir(parents=True, exist_ok=True)
                saved = digest[:16] + '-' + filename
                (self.evidence_dir / saved).write_bytes(raw)
                receipt['file'] = saved
            self.receipts.append(receipt)
            return raw, captured, digest
        except Exception as error:
            receipt.update(status='error', error=type(error).__name__ + ': ' + str(error))
            self.receipts.append(receipt)
            raise

    def directories(self):
        home_url = BIGMAGIC_ORIGIN + '/akihabara'
        if self.from_dir and (self.from_dir / 'shops-home.js').exists():
            record = next((x for x in self.recorded if x.get('file') == 'shops-home.js'), {})
            url = record.get('url', BIGMAGIC_ORIGIN + '/_next/static/chunks/pages/%5Bshops_top%5D-4ba75a5c797a9859.js')
            raw, captured, digest = self.get(url, 'shops-home.js')
        else:
            home, _, _ = self.get(home_url, 'akihabara-home.html')
            scripts = re.findall(r'<script[^>]+src="([^"]+)"', home.decode('utf-8'))
            path = next((x for x in scripts if re.search(r'/pages/(?:%5B|\[)shops_top(?:%5D|\])-[a-z0-9]+\.js$', x)), None)
            if not path:
                raise ValueError('Official store-directory script not linked by the homepage')
            url = urljoin(home_url, path)
            if urlparse(url).netloc != 'stores.bigmagic.net':
                raise ValueError('Unexpected official directory-script origin')
            raw, captured, digest = self.get(url, 'shops-home.js')
        return discover_bigmagic(raw.decode('utf-8')), {'url': url, 'capturedAt': captured, 'sha256': digest}

    def save(self):
        if self.evidence_dir:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            path = self.evidence_dir / 'capture-receipt.json'
            old = json.loads(path.read_text()).get('requests', []) if path.exists() else []
            path.write_text(json.dumps({'requests': old + self.receipts}, ensure_ascii=False, indent=2) + '\n')


def recent(value):
    if not value: return False
    try:
        elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(value.replace('Z', '+00:00'))
        return timedelta(0) <= elapsed < timedelta(hours=6)
    except (ValueError, TypeError):
        return False


def collect(from_dir=None, input_dir=None, catalog=None, output=None, evidence_dir=None,
            only_bigmagic=False, force=False, fetch=None, min_interval=1, max_requests=24,
            print_index=None, additional_snapshot=None):
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    input_dir, output = Path(input_dir or ROOT), Path(output or ROOT / 'japan_shops_extra.json.gz')
    prior_path = output if output.exists() else input_dir / 'japan_shops_extra.json.gz'
    prior = json.loads(gzip.decompress(prior_path.read_bytes())) if prior_path.exists() else {'stores': [], 'items': []}
    aliases = defaultdict(set)
    if print_index is None:
        alias_file = next((input_dir / name for name in ('hareruya_prices_light.json.gz', 'hareruya_prices.json', 'hareruya_prices.json.gz')
                           if (input_dir / name).exists()), None)
        raw_aliases = alias_file.read_bytes() if alias_file else b'{"items":[]}'
        hr = json.loads(gzip.decompress(raw_aliases) if alias_file and alias_file.suffix == '.gz' else raw_aliases)
        for row in hr.get('items', hr.get('cards', [])):
            if row.get('name') and row.get('nameJa'): aliases[name_key(row['name'])].add(name_key(row['nameJa']))
        index = index_prints(read_cards(Path(catalog or ROOT / '.cache/hareruya-scryfall/default.jsonl.gz')), aliases)
    else:
        index = print_index
    capture = Capture(from_dir, evidence_dir, fetch, min_interval, max_requests)
    stores = {x['id']: dict(x) for x in prior['stores']}
    by_store = defaultdict(list)
    for row in prior['items']: by_store[row['store']].append(row)
    retained, unavailable, checked_scopes = [], [], []
    discovery = None
    try:
        directories, discovery = capture.directories()
    except Exception as error:
        directories = []
        unavailable.append('bigmagic:directoryDiscovery')
        for sid, old in list(stores.items()):
            if sid == 'bigmagic' or sid.startswith('bigmagic_'):
                stores[sid] = {**old, 'status': 'retained' if by_store[sid] else 'unavailable',
                               'checkedAt': at, 'error': 'Directory discovery failed: ' + str(error)}
    grouped = defaultdict(list)
    for source in directories: grouped[source['store']].append(source)
    for sid, sources in grouped.items():
        old, previous = stores.get(sid, {}), by_store[sid]
        gathered, scopes = [], []
        known_store_id = None
        for source in sources:
            scope_id = source['typeId']; key = sid + ':' + scope_id
            checked_scopes.append(key)
            old_scope = next((x for x in old.get('scopes', []) if x.get('id') == scope_id), {})
            older = [row for row in previous if str(row.get('sourceListId', '1')) == scope_id]
            if not from_dir and not force and old_scope.get('complete') and old_scope.get('status') in ('ok', 'officialEmpty') and recent(old_scope.get('checkedAt')):
                scopes.append(old_scope); gathered.extend(older); continue
            try:
                raw, captured, digest = capture.get(source['url'], source['file'], 'bigmagic.html' if sid == 'bigmagic' and scope_id == '1' else None)
                page = raw.decode('utf-8')
                data = bigmagic_document(page, source['path'], scope_id, known_store_id, source['finish'])
                known_store_id = data.get('storeId', known_store_id)
                rows = parse_bigmagic(page, source['path'], scope_id, known_store_id, source['finish'])
                gathered.extend({**resolve(row, index), 'store': sid, 'sourceListId': scope_id,
                                 'capturedAt': captured, 'sourceUpdatedAt': None,
                                 'sourceUrl': source['url'], 'sourceSha256': digest} for row in rows)
                scopes.append({'id': scope_id, 'url': source['url'], 'finish': source['finish'],
                               'complete': True, 'status': 'officialEmpty' if not data['data'] else 'ok',
                               'checkedAt': at, 'capturedAt': captured, 'sourceSha256': digest,
                               'catalogItems': len(data['data']), 'quotes': len(rows),
                               'exclusions': {'nonCardSupply': sum(row.get('rarity') == 'Supply' for row in data['data']),
                                              'nonPositivePrice': sum(row.get('rarity') != 'Supply' and int(row.get('buying_price') or 0) <= 0 for row in data['data'])}})
            except Exception as error:
                complete = bool(old_scope.get('complete') or (older and sid == 'bigmagic' and scope_id == '1'))
                gathered.extend(older)
                scopes.append({**old_scope, 'id': scope_id, 'url': source['url'], 'finish': source['finish'],
                               'complete': complete, 'status': 'retained' if complete else 'unavailable',
                               'checkedAt': at, 'quotes': len(older),
                               'catalogItems': old_scope.get('catalogItems', old.get('catalogItems', len({row.get('sourceProductId', row['id']) for row in older}))),
                               'error': type(error).__name__ + ': ' + str(error)})
                (retained if complete else unavailable).append(key)
        by_store[sid] = gathered
        status = 'retained' if any(x['status'] == 'retained' for x in scopes) else 'unavailable' if any(x['status'] == 'unavailable' for x in scopes) else 'ok'
        times = [x['capturedAt'] for x in scopes if x.get('capturedAt')]
        stores[sid] = {'id': sid, 'name': SOURCES['bigmagic']['name'] if sid == 'bigmagic' else sources[0]['name'],
                       'url': BIGMAGIC_ORIGIN + '/' + sources[0]['slug'],
                       'coverage': '已遍历官网导航列出的 MTG 公开清单；空清单仅表示目前未刊价，不代表无回收业务',
                       'coverageStatus': 'officialEmpty' if all(x['status'] == 'officialEmpty' for x in scopes) else 'officialPublicLists',
                       'scopeComplete': all(x['complete'] for x in scopes), 'scopes': scopes,
                       'status': status, 'checkedAt': at, 'capturedAt': min(times) if times else old.get('capturedAt'),
                       'sourceUpdatedAt': None, 'rows': len(gathered),
                       'verified': sum(row.get('matchStatus') == 'verified' for row in gathered),
                       'cardQuotes': sum(row.get('productType', 'card') == 'card' for row in gathered),
                       'sealedQuotes': sum(row.get('productType') == 'sealed' for row in gathered),
                       'catalogItems': sum(x.get('catalogItems', 0) for x in scopes)}
    if not only_bigmagic:
        sid, source = 'toretoku', SOURCES['toretoku']
        old, previous = stores.get(sid, {}), by_store[sid]
        checked_scopes.append(sid)
        if not (not from_dir and not force and old.get('status') == 'ok' and recent(old.get('checkedAt'))):
            try:
                raw, captured, digest = capture.get(source['url'], 'toretoku.html')
                rows = parse_toretoku(raw.decode('utf-8'))
                if len(rows) < 10: raise ValueError('Unexpected empty or truncated list')
                by_store[sid] = [{**resolve(row, index), 'store': sid, 'capturedAt': captured,
                                  'sourceUpdatedAt': None, 'sourceUrl': source['url'], 'sourceSha256': digest} for row in rows]
                stores[sid] = {'id': sid, **source, 'status': 'ok', 'checkedAt': at, 'capturedAt': captured,
                               'rows': len(rows), 'verified': sum(row.get('matchStatus') == 'verified' for row in by_store[sid]),
                               'cardQuotes': len(rows), 'sealedQuotes': 0, 'catalogItems': len(rows),
                               'coverageStatus': 'curated', 'sourceUpdatedAt': None}
            except Exception as error:
                stores[sid] = {**old, 'id': sid, **source, 'status': 'retained' if previous else 'unavailable',
                               'checkedAt': at, 'rows': len(previous), 'error': type(error).__name__ + ': ' + str(error)}
                (retained if previous else unavailable).append(sid)
    additional_sources = []
    for snapshot in additional_snapshot or []:
        try:
            raw = Path(snapshot).read_bytes()
            extra = json.loads(gzip.decompress(raw) if str(snapshot).endswith('.gz') else raw)
            if not isinstance(extra.get('stores'), list) or not isinstance(extra.get('items'), list):
                raise ValueError('Additional snapshot is missing stores/items')
            source_ids = {store['id'] for store in extra['stores']}
            if len(source_ids) != len(extra['stores']) or any(sid == 'bigmagic' or sid.startswith('bigmagic_') for sid in source_ids):
                raise ValueError('Additional snapshot duplicates stores or attempts to replace BIGMAGIC scopes')
            if any(row.get('store') not in source_ids for row in extra['items']):
                raise ValueError('Additional snapshot row has no corresponding store')
        except Exception as error:
            retained.append('additional:' + Path(snapshot).name)
            additional_sources.append({'file': Path(snapshot).name, 'status': 'retained',
                                       'error': type(error).__name__ + ': ' + str(error),
                                       'policy': 'Existing store records preserved; missing snapshot never clears quotes'})
            continue
        for store in extra['stores']:
            sid = store['id']; fresh_rows = [row for row in extra['items'] if row['store'] == sid]
            store = dict(store)
            sidecar = Path(snapshot).with_name(sid + '-status.json')
            if sidecar.exists():
                try:
                    state = json.loads(sidecar.read_text())
                    if state.get('status') != 'ok':
                        store.update(status='retained' if fresh_rows or by_store[sid] else state.get('status', 'unavailable'),
                                     error=state.get('reason') or state.get('error') or 'Latest source refresh did not succeed',
                                     checkedAt=state.get('lastAttemptAt') or state.get('checkedAt'),
                                     currentSourceStatus=state.get('status'))
                        retained.append(sid)
                except (ValueError, OSError) as error:
                    store.update(status='retained' if fresh_rows or by_store[sid] else 'unavailable',
                                 error='Source status cannot be read: ' + str(error))
                    retained.append(sid)
            if fresh_rows or store.get('status') not in ('blocked', 'unavailable', 'retained'):
                by_store[sid] = fresh_rows
            stores[sid] = store
        additional_sources.append({'file': Path(snapshot).name, 'sha256': hashlib.sha256(raw).hexdigest(),
                                   'stores': sorted(source_ids), 'meta': extra.get('meta', {})})
    items = [row for values in by_store.values() for row in values]
    complete = not unavailable
    payload = {'meta': {'schemaVersion': 2, 'generatedAt': at, 'complete': complete,
                        'completedAt': at if complete else None,
                        'coverage': 'officialPublicListingsOnly',
                        'currentFetchComplete': complete and not retained,
                        'requestedFamilies': ['bigmagic'] if only_bigmagic else ['bigmagic', 'toretoku'],
                        'checkedScopes': checked_scopes, 'retainedScopes': retained, 'unavailableScopes': unavailable,
                        'bigmagicDiscovery': discovery, 'networkRequests': capture.requests,
                        'additionalSources': additional_sources},
               'stores': list(stores.values()), 'items': items}
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix('.tmp'); temp.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode(), mtime=0)); temp.replace(output)
    capture.save()
    print(json.dumps(payload['stores'], ensure_ascii=False))
    return payload


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--from-dir', type=Path, help='Replay saved official HTML/JS without network requests')
    parser.add_argument('--input-dir', type=Path, default=ROOT)
    parser.add_argument('--catalog', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--evidence-dir', type=Path)
    parser.add_argument('--additional-snapshot', type=Path, action='append')
    parser.add_argument('--only-bigmagic', action='store_true')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--min-interval', type=float, default=1)
    parser.add_argument('--max-requests', type=int, default=24)
    args = parser.parse_args()
    if args.min_interval < 1 or args.max_requests < 1:
        parser.error('Minimum interval must be at least one second and request budget must be positive')
    collect(**vars(args))
