"""Publish separate Japan buylist and exact-print retail-to-buylist opportunities."""
from collections import defaultdict
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import re

from build_hareruya_opportunities import SPECIAL, NON_ENGLISH

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    raw = (ROOT / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def write(name, value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
    path = ROOT / name; temp = path.with_suffix('.tmp')
    temp.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0) if name.endswith('.gz') else raw)
    temp.replace(path)


def fresh(value, at, hours=24):
    try:
        then = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if then.tzinfo is None: return False
        return 0 <= (datetime.fromisoformat(at) - then).total_seconds() <= hours * 3600
    except (TypeError, ValueError, AttributeError): return False


def key(sid, foil, lang):
    return f'{sid}|{int(foil)}|{lang}'


def newer_ck_quote(row, old_meta, recent, recent_meta):
    """Use a newer observation only when both exact SKU and print identity agree."""
    observed = old_meta['generatedAt']
    source_time = old_meta.get('cardKingdomCreatedAt')
    if recent and all(recent.get(k) == row.get(k) for k in ('sku', 'scryfallId', 'foil')):
        newer = recent_meta.get('capturedAt')
        if fresh(observed, newer, 24 * 365):
            row = {**row, **{k: recent[k] for k in ('conditions', 'cashUsd', 'qtyBuying') if k in recent}}
            observed, source_time = newer, recent_meta.get('sourceCreatedAtRaw')
    return row, observed, source_time


def opportunity(card, sale, buy, at, fx_fresh):
    if sale['store'] == buy['store'] or not sale['verified'] or not buy['verified']:
        return None
    if sale['language'] != buy['language'] or sale['finish'] != buy['finish'] or sale['scryfallId'] != buy['scryfallId']:
        return None
    if sale['condition'] != 'NM' or sale['priceJpy'] <= 0 or buy['priceJpy'] <= sale['priceJpy']:
        return None
    reasons = []
    for label, offer in [('售价', sale), ('回收价', buy)]:
        if not fresh(offer.get('capturedAt'), at, 6 if offer['store'] == 'ck' else 24): reasons.append(label + '需重新核价')
        if offer.get('failed'): reasons.append(label + '采集异常')
    if sale.get('quantity') is None: reasons.append('库存待确认')
    elif sale['quantity'] <= 0: reasons.append('当前缺货')
    if buy.get('quantity') == 0: return None
    if not fx_fresh and (sale['store'] == 'ck' or buy['store'] == 'ck'): reasons.append('汇率需更新')
    return {'id': card['key'] + '|' + sale['store'] + '|' + buy['store'],
            **{field: card.get(field) for field in ('name', 'nameJa', 'cn', 'set', 'collectorNumber', 'language', 'foil', 'image', 'scryfallId')},
            'sale': sale, 'buy': buy, 'grossJpy': round(buy['priceJpy'] - sale['priceJpy'], 2),
            'status': 'recentInStock' if not reasons else 'review', 'reasons': reasons}


def build():
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    compare = read('cardrush_hareruya_compare.json.gz')
    extra = read('japan_shops_extra.json.gz')
    hr = read('hareruya_prices_light.json.gz')
    catalog = read('hareruya_opportunity_catalog.json.gz')
    ck = read('data.json.gz'); fx = read('hareruya_ck_fx.json')
    recent_ck = read('hareruya_ck_retail.json.gz')
    recent_skus = defaultdict(list)
    for row in recent_ck['cards']: recent_skus[row['sku']].append(row)
    usd_jpy = float(fx['rates']['JPY']); jpy_cny = float(hr['meta']['jpyCny'])
    by_product = {(str(x['productId']), x['language']): x for x in hr['items']}
    verified_hr = {str(x['productId']): x for x in catalog['items'] if x['matchStatus'] == 'verified'}
    cards = {}; buys = defaultdict(list); sales = defaultdict(list)

    def add_card(row, identity=None):
        identity = identity or key(row['scryfallId'], row['foil'], row['language'])
        if identity not in cards:
            cards[identity] = {field: row.get(field) for field in ('name', 'nameJa', 'cn', 'set', 'collectorNumber', 'language', 'foil', 'image', 'scryfallId')}
            cards[identity].update(key=identity, quotes=[])
        return cards[identity]

    def offer(card, store, price, captured, url, verified=True, quantity=None, currency='JPY', original=None, failed=False):
        return {'store': store, 'priceJpy': round(float(price), 4), 'currency': currency,
                'originalPrice': float(original if original is not None else price), 'capturedAt': captured,
                'url': url, 'verified': verified, 'quantity': quantity, 'condition': 'NM',
                'conditionBasis': 'NM 售价 / 店铺公开美品回收参考', 'failed': failed,
                'scryfallId': card.get('scryfallId'), 'language': card['language'],
                'finish': 'foil' if card['foil'] else 'nonfoil'}

    for row in compare['items']:
        card = add_card(row)
        for store in ('hareruya', 'cardrush'):
            price = row.get(store + 'BuyJpy')
            if price is None or price <= 0: continue
            verified, failed = True, False
            if store == 'hareruya':
                pid = re.search(r'/detail/(\d+)', row.get('hareruyaUrl', ''))
                proof = verified_hr.get(pid[1], {}) if pid and row['language'] == 'EN' else {}
                verified = proof.get('scryfallId') == row['scryfallId'] and (proof.get('finish') == 'foil') == row['foil']
                old = by_product.get((pid[1], row['language']), {}) if pid else {}
                failed = bool(old.get('captureError'))
            quote = offer(card, store, price, row.get(store + 'CapturedAt'), row.get(store + 'Url'), verified, failed=failed)
            card['quotes'].append(quote)
            if verified: buys[card['key']].append(quote)

    for row in extra['items']:
        verified = row['matchStatus'] == 'verified'
        identity = key(row['scryfallId'], row['foil'], row['language']) if verified else f"{row['store']}:{row['id']}"
        card = add_card(row, identity)
        quote = offer(card, row['store'], row['buyJpy'], row['capturedAt'], row['sourceUrl'], verified)
        quote['matchStatus'] = row['matchStatus']; quote['sourceUpdatedAt'] = row.get('sourceUpdatedAt')
        card['quotes'].append(quote)
        if verified: buys[identity].append(quote)

    # Conflicting quotations do not silently take the highest price.
    conflicts = 0
    for identity, offers in list(buys.items()):
        grouped = defaultdict(list)
        for q in offers: grouped[q['store']].append(q)
        valid = []
        for store, group in grouped.items():
            if len({q['priceJpy'] for q in group}) != 1:
                conflicts += 1
                for q in group: q['verified'] = False; q['matchStatus'] = 'conflictingQuotes'
            else: valid.append(group[0])
        buys[identity] = valid

    for pid, proof in verified_hr.items():
        row = by_product.get((pid, 'EN'), {})
        price = row.get('sale', {}).get('EN', {}).get('NM')
        if not price or row.get('retailVerified') is not True: continue
        identity = key(proof['scryfallId'], proof['finish'] == 'foil', 'EN')
        card = add_card({**proof, 'set': proof['set'].lower(), 'foil': proof['finish'] == 'foil'}, identity)
        sales[identity].append(offer(card, 'hareruya', price, row.get('saleCapturedAt'), row.get('saleUrl'),
                                    quantity=(row.get('saleStock') or {}).get('EN', {}).get('NM'), failed=bool(row.get('saleCaptureError'))))

    ck_index = defaultdict(list)
    for row in ck['cards']:
        if not row.get('scryfallId') or SPECIAL.search(row.get('variation', '')) or NON_ENGLISH.search(row.get('edition', '') + ' ' + row.get('variation', '')): continue
        identity = key(row['scryfallId'], row['foil'], 'EN')
        if identity in cards: ck_index[identity].append(row)
    for identity, rows in ck_index.items():
        if len(rows) != 1: continue
        row = rows[0]; card = cards[identity]
        recent_rows = recent_skus.get(row['sku'], [])
        row, observed, source_time = newer_ck_quote(row, ck['meta'], recent_rows[0] if len(recent_rows) == 1 else None, recent_ck['meta'])
        conditions = row.get('conditions', {}); cost = float(conditions.get('nm_price') or 0)
        if cost > 0:
            sales[identity].append({**offer(card, 'ck', cost * usd_jpy, observed, row['ckUrl'], quantity=conditions.get('nm_qty'), currency='USD', original=cost), 'sourceTimeRaw': source_time})
        if row.get('cashUsd', 0) > 0 and row.get('qtyBuying', 0) > 0:
            buys[identity].append({**offer(card, 'ck', row['cashUsd'] * usd_jpy, observed, row['ckUrl'], quantity=row['qtyBuying'], currency='USD', original=row['cashUsd']), 'sourceTimeRaw': source_time})

    opportunities = []
    for identity, offers in sales.items():
        # Multiple products sharing one print and language need manual review.
        sellers = defaultdict(list)
        for q in offers: sellers[q['store']].append(q)
        for group in sellers.values():
            if len(group) != 1: continue
            for buy in buys.get(identity, []):
                result = opportunity(cards[identity], group[0], buy, at, fresh(fx.get('sourceAt'), at, 72))
                if result: opportunities.append(result)
    opportunities.sort(key=lambda x: -x['grossJpy'])
    rows = [c for c in cards.values() if c['quotes']]
    rows.sort(key=lambda x: x['key'])
    sources = [
        {'id': 'hareruya', 'name': '晴屋', 'status': 'partial', 'coverage': '公开目录回收价；含历史报价', 'url': 'https://www.hareruyamtg.com/ja/purchase/', 'capturedAt': hr['meta'].get('lastSuccessfulAt')},
        {'id': 'cardrush', 'name': 'Card Rush', 'status': 'ok', 'coverage': '已核对版本的回收清单', 'url': 'https://cardrush.media/mtg/buying_prices', 'capturedAt': compare['meta'].get('cardrushCollectedAt')},
        *extra['stores'],
        {'id': 'dorasuta', 'name': '龙星 Dragon Star', 'status': 'unavailable', 'coverage': '接口返回 HTTP 403，尚未接入', 'url': 'https://buy.dorasuta.jp/mtg/product-list', 'rows': 0},
    ]
    for source in sources:
        quotes = [q for c in rows for q in c['quotes'] if q['store'] == source['id']]
        source['displayQuotes'] = len(quotes)
        source['verifiedQuotes'] = sum(q['verified'] for q in quotes)
        source['recentQuotes'] = sum(fresh(q['capturedAt'], at) for q in quotes)
    meta = {'generatedAt': at, 'rows': len(rows), 'opportunities': len(opportunities), 'conflictingQuotesExcluded': conflicts,
            'usdJpy': usd_jpy, 'jpyCny': jpy_cny, 'fxSourceAt': fx.get('sourceAt'), 'fxSource': 'https://open.er-api.com/v6/latest/USD',
            'ckObservedAt': ck['meta']['generatedAt'], 'ckSourceTimeRaw': ck['meta']['cardKingdomCreatedAt'],
            'ckRecentObservedAt': recent_ck['meta'].get('capturedAt'), 'ckRecentSourceTimeRaw': recent_ck['meta'].get('sourceCreatedAtRaw'),
            'scope': 'All positive gross spreads among published, unambiguously matched EN/NM offers. No fuzzy cross-language matching.',
            'retailSources': ['ck', 'hareruya'], 'buySources': ['ck', 'hareruya', 'cardrush', 'bigmagic', 'toretoku']}
    write('japan-market.json.gz', {'meta': meta, 'stores': sources, 'items': rows})
    write('japan-opportunities.json.gz', {'meta': meta, 'stores': sources, 'items': opportunities})
    write('japan-sources.json', {'meta': meta, 'stores': sources})
    print(json.dumps({'meta': meta, 'stores': sources}, ensure_ascii=False))


if __name__ == '__main__': build()
