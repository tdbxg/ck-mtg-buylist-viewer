"""Bounded public buylist snapshots for BIGMAGIC Akihabara and Toretoku."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

from hareruya_capture import Document
from hareruya_bulk_prints import read_cards
from build_hareruya_opportunities import name_key, number, SPECIAL

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    'bigmagic': {'name': 'BIGMAGIC 秋叶原', 'url': 'https://stores.bigmagic.net/akihabara/buyinglist?id=1', 'coverage': '秋叶原公开清单：非闪单卡及密封产品，不代表线上全目录'},
    'toretoku': {'name': 'トレトク', 'url': 'https://kaitori-toretoku.jp/buypricelist/mtg', 'coverage': '官方精选回收清单，不代表全店目录'},
}
ALIASES = {'2ED': '2ed', '3ED': '3ed', '4ED': '4ed', '5ED': '5ed', '6ED': '6ed', '7ED': '7ed', '8ED': '8ed', '9ED': '9ed', '10ED': '10e'}


def parse_bigmagic(page):
    found = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not found or 'Magic The Gathering Non Foil' not in page:
        raise ValueError('Expected the official nonfoil list')
    data = json.loads(found[1])['props']['pageProps']
    if str(data.get('typeId')) != '1' or data.get('storePath') != '/akihabara/buyinglist?id=1':
        raise ValueError('Wrong store or product type')
    result = []
    for row in data['data']:
        if row.get('rarity') == 'Supply' or not row.get('buying_price'):
            continue
        sealed = row.get('rarity') in ('Pack', 'Box', 'Set')
        text = str(row.get('sub_name', ''))
        langs = ['JP', 'EN'] if '日・英' in text else ['EN'] if '英語' in text else ['JP'] if '日本語' in text else []
        parts = re.split(r'\s*(?<!/)/(?!/)\s*', str(row['name']), maxsplit=1)
        for lang in langs or ['unknown']:
            result.append({'id': str(row['id']) + '-' + lang, 'sourceProductId': str(row['id']),
                           'productType': 'sealed' if sealed else 'card',
                           'unit': str(row['rarity']).lower() if sealed else 'card',
                           'condition': 'unknown' if sealed else 'NM', 'conditionRaw': '',
                           'conditionBasis': 'Official standard buylist baseline' if not sealed else 'Sealed product; condition not specified',
                           'finish': 'not_applicable' if sealed else 'nonfoil',
                           'name': parts[-1] if len(parts) > 1 else (str(row['name']) if sealed else ''),
                           'nameJa': parts[0], 'rawName': row['name'], 'rawSet': row['series'],
                           'collectorNumber': str(row.get('card_number') or '').strip('- '), 'language': lang,
                           'foil': None if sealed else False, 'finishEvidence': 'Sealed product' if sealed else 'Official Magic The Gathering Non Foil heading',
                           'variant': text, 'comment': row.get('comment', ''), 'buyJpy': int(row['buying_price']), 'image': ''})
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
        by_set[card['set']].append({**card, '_names': names})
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


def collect(from_dir=None):
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    output = ROOT / 'japan_shops_extra.json.gz'
    prior = json.loads(gzip.decompress(output.read_bytes())) if output.exists() else {'stores': [], 'items': []}
    aliases = defaultdict(set)
    hr = json.loads(gzip.decompress((ROOT / 'hareruya_prices_light.json.gz').read_bytes()))
    for row in hr['items']:
        if row.get('name') and row.get('nameJa'): aliases[name_key(row['name'])].add(name_key(row['nameJa']))
    index = index_prints(read_cards(ROOT / '.cache/hareruya-scryfall/default.jsonl.gz'), aliases)
    stores, items = [], []
    for sid, source in SOURCES.items():
        old = next((x for x in prior['stores'] if x['id'] == sid), {})
        previous_rows = [x for x in prior['items'] if x['store'] == sid]
        checked = old.get('checkedAt')
        if not from_dir and checked and datetime.now(timezone.utc) - datetime.fromisoformat(checked) < timedelta(hours=6):
            stores.append(old); items.extend(previous_rows); continue
        try:
            if from_dir:
                path = Path(from_dir) / (sid + '.html'); raw = path.read_bytes()
                captured = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec='seconds')
            else:
                with urlopen(Request(source['url'], headers={'User-Agent': 'MTG-Price-Viewer/1.0'}), timeout=30) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                captured = at
            if len(raw) > 8 * 1024 * 1024: raise ValueError('Unexpected response size')
            page = raw.decode('utf-8')
            rows = (parse_bigmagic if sid == 'bigmagic' else parse_toretoku)(page)
            if len(rows) < 10: raise ValueError('Unexpected empty or truncated list; retaining last success')
            counts = {}
            if sid == 'bigmagic':
                raw_rows = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)[1])['props']['pageProps']['data']
                counts = {'catalogItems': len(raw_rows), 'exclusions': {
                    'nonCardSupply': sum(r.get('rarity') == 'Supply' for r in raw_rows),
                    'nonPositivePrice': sum(r.get('rarity') != 'Supply' and not r.get('buying_price') for r in raw_rows)}}
            for row in rows:
                items.append({**resolve(row, index), 'store': sid, 'capturedAt': captured,
                              'sourceUpdatedAt': None, 'sourceUrl': source['url'], 'sourceSha256': hashlib.sha256(raw).hexdigest()})
            stores.append({'id': sid, **source, 'status': 'ok', 'checkedAt': at, 'capturedAt': captured,
                           'rows': len(rows), 'verified': sum(r['matchStatus'] == 'verified' for r in items if r['store'] == sid),
                           'cardQuotes': sum(r.get('productType', 'card') == 'card' for r in rows),
                           'sealedQuotes': sum(r.get('productType') == 'sealed' for r in rows),
                           'catalogItems': len({r.get('sourceProductId', r['id']) for r in rows}),
                           'coverageStatus': 'curated',
                           'sourceUpdatedAt': None, **counts})
        except Exception as error:
            items.extend(previous_rows)
            stores.append({**old, 'id': sid, **source, 'status': 'retained' if previous_rows else 'unavailable',
                           'checkedAt': at, 'rows': len(previous_rows), 'error': f'{type(error).__name__}: {error}'})
    payload = {'meta': {'generatedAt': at}, 'stores': stores, 'items': items}
    temp = output.with_suffix('.tmp'); temp.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode(), mtime=0)); temp.replace(output)
    print(json.dumps(stores, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--from-dir', type=Path)
    collect(parser.parse_args().from_dir)
