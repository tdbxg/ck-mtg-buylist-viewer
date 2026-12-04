"""Conservative public-source capture for Toretoku and Dragon Star.

Toretoku publishes a curated price page, not its complete acquisition catalog.
Dragon Star's full buylist currently rejects ordinary requests; this adapter
records that restriction and never substitutes sales pages or search caches.
No browser session, proxy, authentication, or challenge-solving is used.
"""
import argparse
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from collect_japan_shops import parse_toretoku
from hareruya_capture import Document

SOURCES = {
    'toretoku': {'name': 'トレトク', 'url': 'https://kaitori-toretoku.jp/buypricelist/mtg'},
    'dorasuta': {'name': '龙星 Dragon Star 网络回收', 'url': 'https://buy.dorasuta.jp/mtg/product-list'},
}
MAX_BYTES = 8 * 1024 * 1024
BLOCKED_CODES = {401, 403, 429}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def atomic_json(path, value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if path.suffix == '.gz': raw = gzip.compress(raw, mtime=0)
    temp = path.with_suffix(path.suffix + '.tmp'); temp.write_bytes(raw); temp.replace(path)


def load_json(path, default):
    if not path.exists(): return default
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def finish_fields(title):
    if re.search(r'etched|エッチング', title, re.I): return None, 'etched'
    if re.search(r'surge|textured|galaxy|confetti|fracture|ダブルレインボウ|特殊|サージ|テクスチャ|ギャラクシー', title, re.I): return None, 'special'
    if re.search(r'non[- ]?foil|非フォイル', title, re.I): return False, 'nonfoil'
    if re.search(r'foil|フォイル', title, re.I): return True, 'foil'
    return None, 'unknown'


def parse_toretoku_page(raw, captured_at):
    """Account for every advertised row; fail rather than publish truncation."""
    page = raw.decode('utf-8')
    root = Document(page).root
    is_mtg = any(n.attrs.get('id') == 'cardtitle' and n.attrs.get('value') == 'mtg'
                 for n in root.find_all(lambda n: n.tag == 'input'))
    if not is_mtg or '買取価格' not in page:
        raise ValueError('Not the official MTG buy-price page')
    nodes = list(root.find_all(lambda n: n.tag == 'li' and 'data-modelnumber' in n.attrs))
    if not nodes: raise ValueError('No priced source rows; retain prior snapshot')
    # The current page is complete HTML and its official list.js only filters
    # those DOM rows. A new next-page control requires a new reviewed adapter.
    continuation = [n.attrs.get('href') for n in root.find_all(lambda n: n.tag == 'a')
                    if n.attrs.get('rel') == 'next' or re.search(r'(?:[?&]page=|/page/\d)', n.attrs.get('href', ''))]
    if continuation: raise ValueError('New pagination discovered; refusing incomplete single-page capture')
    parsed = parse_toretoku(page)
    if len(parsed) != len(nodes):
        raise ValueError(f'Unaccounted source rows: {len(nodes)} advertised, {len(parsed)} parsed')
    original = {hashlib.sha256((n.attrs['data-name'] + {'英語': 'EN', '日本語': 'JP'}.get(n.attrs.get('data-language'), 'unknown')).encode()).hexdigest()[:20]: n.attrs for n in nodes}
    if len(original) != len(nodes) or len({x['id'] for x in parsed}) != len(parsed):
        raise ValueError('Duplicate source IDs; retain prior snapshot')
    update_nodes = [n.attrs.get('value', '') for n in root.find_all(lambda n: n.tag == 'input' and n.attrs.get('type') == 'hidden')]
    source_update_raw = next((x for x in update_nodes if re.fullmatch(r'\d{4}年\d{1,2}月\d{1,2}日更新', x)), None)
    mint_reference = '完品・美品でない場合' in page
    digest = hashlib.sha256(raw).hexdigest(); items = []
    for row in parsed:
        attrs = original[row['id']]
        if row['buyJpy'] <= 0: continue
        foil, finish = finish_fields(row['rawName'])
        items.append({**row, 'store': 'toretoku', 'sourceProductId': row['id'], 'productType': 'card', 'unit': 'card',
                      'foil': foil, 'finish': finish, 'condition': 'NM' if mint_reference else 'unknown',
                      'conditionRaw': '完品・美品でない場合や市場価値がない場合などは減額対象となります。' if mint_reference else '',
                      'conditionBasis': 'Official public standard buy-price reference; non-mint reductions disclosed' if mint_reference else 'Not explicit in source',
                      'quantity': None, 'capturedAt': captured_at, 'sourceUpdatedAt': None, 'sourceUpdatedAtRaw': source_update_raw,
                      'sourceUrl': SOURCES['toretoku']['url'], 'sourceSha256': digest,
                      'image': urljoin(SOURCES['toretoku']['url'], row['image']) if row.get('image') else '',
                      'sourceRarity': attrs.get('data-rarity'), 'sourcePack': attrs.get('data-pack'),
                      'cardReleasedAtRaw': attrs.get('data-date'), 'matchStatus': 'unmatched',
                      'finishEvidence': 'Explicit source marker' if foil is not None or finish != 'unknown' else 'No explicit finish in source'})
    meta = {'capturedAt': captured_at, 'sourceUpdatedAtRaw': source_update_raw, 'sourceSha256': digest,
            'sourceRows': len(nodes), 'validQuotes': len(items), 'excludedNonPositive': len(nodes) - len(items),
            'completePublicPage': True, 'completeDirectory': False, 'coverage': 'allPublishedCuratedRows',
            'scope': 'All rows published on the official curated MTG buy-price page; not all products the store buys'}
    return {'meta': meta, 'stores': [{'id': 'toretoku', **SOURCES['toretoku'], 'status': 'ok', 'coverageStatus': 'curated',
                                    'coverage': '已收齐官方公开精选报价页；店铺全部收购品种未公开', 'capturedAt': captured_at,
                                    'sourceUpdatedAtRaw': source_update_raw, 'catalogItems': len(nodes), 'rows': len(items),
                                    'displayQuotes': len(items), 'completePublicPage': True, 'completeDirectory': False}], 'items': items}


def fetch_once(url):
    try:
        with urlopen(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'text/html'}), timeout=30) as response:
            raw = response.read(MAX_BYTES + 1); status = response.status
    except HTTPError as error:
        raw = error.read(MAX_BYTES + 1); status = error.code
    if len(raw) > MAX_BYTES: raise ValueError('Source response exceeds bounded size')
    return status, raw


def capture(source, output_dir, from_html=None, captured_at=None, http_status=None, fetcher=fetch_once):
    output_dir = Path(output_dir); output_dir.mkdir(parents=True, exist_ok=True)
    state_path = output_dir / 'additional-collector-state.json'
    state = load_json(state_path, {'schemaVersion': 1, 'sources': {}})
    old = state['sources'].get(source, {}); at = timestamp()
    if not from_html and old.get('blockedUntil') and datetime.fromisoformat(old['blockedUntil']) > datetime.now(timezone.utc):
        return {**old, 'status': 'blockedCooldown', 'requestAttempted': False}
    captured = captured_at or (datetime.fromtimestamp(Path(from_html).stat().st_mtime, timezone.utc).isoformat(timespec='seconds') if from_html else at)
    try:
        if from_html:
            raw = Path(from_html).read_bytes(); status = http_status or 200
        else: status, raw = fetcher(SOURCES[source]['url'])
        digest = hashlib.sha256(raw).hexdigest()
        evidence = output_dir / f'{source}-{digest[:16]}.html'
        if not evidence.exists(): evidence.write_bytes(raw)
        receipt = {'id': source, 'url': SOURCES[source]['url'], 'lastAttemptAt': at, 'capturedAt': captured,
                   'httpStatus': status, 'sourceSha256': digest, 'bytes': len(raw), 'evidenceFile': evidence.name,
                   'requestAttempted': not bool(from_html), 'completeDirectory': False}
        if status in BLOCKED_CODES:
            receipt.update(status='blocked', blockedUntil=(datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(timespec='seconds'),
                           reason=f'HTTP {status}; no retry, challenge handling, or alternate route attempted')
        elif status != 200:
            receipt.update(status='failed', reason=f'HTTP {status}')
        elif source == 'dorasuta':
            receipt.update(status='adapterRequired', reason='Full directory parser requires an accessible official HTML fixture; no price extraction guessed')
        else:
            payload = parse_toretoku_page(raw, captured)
            payload['meta']['evidenceFile'] = evidence.name
            atomic_json(output_dir / 'toretoku-latest.json.gz', payload)
            receipt.update(status='ok', lastSuccessAt=captured, rows=len(payload['items']), completePublicPage=True,
                           coverage='allPublishedCuratedRows', completeDirectory=False)
    except Exception as error:
        receipt = {'id': source, 'url': SOURCES[source]['url'], 'lastAttemptAt': at, 'status': 'failed',
                   'reason': f'{type(error).__name__}: {error}', 'completeDirectory': False}
    # Failures retain the last complete public-page file and its observation.
    if receipt['status'] != 'ok' and old.get('lastSuccessAt'): receipt['lastSuccessAt'] = old['lastSuccessAt']
    state['sources'][source] = receipt; atomic_json(state_path, state)
    atomic_json(output_dir / f'{source}-status.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=tuple(SOURCES), required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--from-html', type=Path)
    parser.add_argument('--captured-at')
    parser.add_argument('--http-status', type=int, help='Status of a previously saved source response; for --from-html only')
    args = parser.parse_args()
    if args.http_status and not args.from_html: parser.error('--http-status requires --from-html')
    result = capture(args.source, args.output_dir, args.from_html, args.captured_at, args.http_status)
    print(json.dumps(result, ensure_ascii=False))
