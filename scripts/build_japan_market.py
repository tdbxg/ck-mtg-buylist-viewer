"""Publish lossless source quotes separately from conservative exact-print spreads.

The source snapshots are the inventory. Identity matching enriches those rows;
its failure never removes a positive public quote from the Japan listings.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import quote_plus

from build_hareruya_opportunities import SPECIAL, NON_ENGLISH
from collect_japan_shops import ALIASES, index_prints, resolve
from hareruya_bulk_prints import read_cards
from cardrush_health import source_health
from match_cardrush_buylist import parse_name, set_code, number
from build_hareruya_opportunities import card_name_keys, name_key
from japan_retail import load_snapshots, resolve_cardrush, retail_summary, stock_state

ROOT = Path(__file__).resolve().parents[1]
CARD_FIELDS = ('name', 'nameJa', 'cn', 'set', 'rawSet', 'collectorNumber', 'language',
               'foil', 'finish', 'image', 'scryfallId', 'productType', 'condition',
               'conditionRaw', 'unit', 'sourceProductId', 'matchStatus', 'cnSource', 'productTypeEvidence', 'sourceLanguage', 'languageStatus')


def read(name, root=None, default=None):
    path = Path(root or ROOT) / name
    if not path.exists() and default is not None: return default
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def write(name, value, root=None):
    """Atomically export without allocating a second full JSON document.

    The combined market can exceed a gigabyte before compression. Keep the
    UTF-8 buffer bounded while preserving strict JSON and deterministic gzip.
    """
    path = Path(root or ROOT) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    def emit(stream):
        buffer = bytearray()
        for chunk in encoder.iterencode(value):
            buffer.extend(chunk.encode('utf-8'))
            if len(buffer) >= 1024 * 1024:
                stream.write(buffer); buffer.clear()
        if buffer: stream.write(buffer)
    try:
        with temp.open('wb') as stream:
            if path.suffix == '.gz':
                with gzip.GzipFile(filename='', mode='wb', fileobj=stream, compresslevel=6, mtime=0) as zipped:
                    emit(zipped)
            else:
                emit(stream)
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def fresh(value, at, hours=24):
    try:
        then = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if then.tzinfo is None: return False
        return 0 <= (datetime.fromisoformat(at) - then).total_seconds() <= hours * 3600
    except (TypeError, ValueError, AttributeError): return False


def quote_fresh(offer, at, hours=24):
    document_date = offer.get('sourceDocumentDate')
    document_fresh = not document_date or (isinstance(document_date, str) and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', document_date)) and fresh(document_date + 'T00:00:00+09:00', at, hours))
    return not offer.get('failed') and fresh(offer.get('capturedAt'), at, hours) and document_fresh


def key(sid, foil, lang):
    if foil is None: raise ValueError('Unknown finish has no canonical print key')
    return f'{sid}|{int(foil)}|{lang}'


def newer_ck_quote(row, old_meta, recent, recent_meta):
    observed = old_meta['generatedAt']; source_time = old_meta.get('cardKingdomCreatedAt')
    if recent and all(recent.get(k) == row.get(k) for k in ('sku', 'scryfallId', 'foil')):
        newer = recent_meta.get('capturedAt')
        if fresh(observed, newer, 24 * 365):
            row = {**row, **{k: recent[k] for k in ('conditions', 'cashUsd', 'qtyBuying') if k in recent}}
            observed, source_time = newer, recent_meta.get('sourceCreatedAtRaw')
    return row, observed, source_time


def opportunity(card, sale, buy, at, fx_fresh):
    if any(x.get('productType') != 'card' for x in (card, sale, buy)): return None
    if sale['store'] == buy['store'] or not sale['verified'] or not buy['verified']: return None
    if not sale.get('scryfallId') or sale['language'] not in ('EN', 'JP'): return None
    if sale['finish'] not in ('foil', 'nonfoil'): return None
    if any(sale.get(k) != buy.get(k) for k in ('language', 'finish', 'scryfallId')): return None
    range_grade = sale['condition'] == 'NM_RANGE' and sale['store'] == 'cardrush' and sale.get('retailSource') is True and sale.get('conditionRaw') == 'NM～NM-'
    if (sale['condition'] != 'NM' and not range_grade) or buy['condition'] != 'NM': return None
    if sale['priceJpy'] <= 0 or buy['priceJpy'] <= sale['priceJpy']: return None
    reasons = []
    for label, offer in [('售价', sale), ('回收价', buy)]:
        hours = 6 if offer['store'] == 'ck' else 24
        if not quote_fresh(offer, at, hours): reasons.append(label + '需重新核价')
        if offer.get('failed'): reasons.append(label + '采集异常')
    if stock_state(sale) == 'unknown': reasons.append('库存待确认')
    elif stock_state(sale) == 'out_of_stock': reasons.append('当前缺货')
    if sale['condition'] == 'NM_RANGE': reasons.append('销售品相为 NM～NM-，回收需验品')
    if sale.get('retailSource') and sale.get('taxIncluded') is not True: reasons.append('售价税费需核对')
    if buy.get('quantity') == 0: return None
    if not fx_fresh and (sale['store'] == 'ck' or buy['store'] == 'ck'): reasons.append('汇率需更新')
    offer_id = card['key'] + '|' + sale['store'] + '|' + buy['store']
    if sale.get('retailSource'): offer_id += '|' + sale['sourceProductId']
    return {'id': offer_id,
            **{field: card.get(field) for field in CARD_FIELDS}, 'sale': sale, 'buy': buy,
            'grossJpy': round(buy['priceJpy'] - sale['priceJpy'], 2),
            'status': 'recentInStock' if not reasons else 'review', 'reasons': reasons}


def condition(raw, default='unknown'):
    text = str(raw or '').strip(' 〔〕[]【】').upper()
    if not text: return default
    if text in ('NM', 'M', 'MINT', 'NEAR MINT'): return 'NM'
    if text in ('NM-', 'EX+', 'EX', 'SP', 'MP', 'LP', 'PLD', 'HP', 'PLAYED'): return 'PLD'
    if text in ('PR', 'POOR', 'DAMAGED', 'DMG') or '傷' in text: return 'DAMAGED'
    if 'SIGNED' in text or 'サイン' in text: return 'SIGNED'
    return 'unknown'


def product_classification(row):
    """Prefer structured product type; require packaging phrases in fallback.

    A card named Booster Tutor or Teferi's Puzzle Box is not packaging.
    Neither a standalone BOX/promo marker nor the Japanese character 箱 is
    sufficient evidence of a sealed product.
    """
    declared = row.get('productType')
    title = str(row.get('rawName') or row.get('name') or row.get('nameJa') or '')
    box_prefix = bool(re.match(r'^\s*(?:【[^】]*】\s*)*\d+\s*BOX\b', title, re.I))
    if declared in ('card', 'sealed'):
        if declared == 'sealed' and box_prefix: return 'sealed', 'box', 'Explicit BOX quantity prefix in source product name'
        return declared, row.get('unit') or ('card' if declared == 'card' else 'product'), 'Explicit source product type'
    if row.get('is_box') is True: return 'sealed', 'box', 'Explicit source is_box=true'
    if box_prefix: return 'sealed', 'box', 'Explicit BOX quantity prefix in source product name'
    category = str(row.get('product_category') or row.get('category') or '').strip().lower()
    if category in ('sealed', 'booster box', 'booster pack'):
        return 'sealed', {'booster box': 'box', 'booster pack': 'pack'}.get(category, 'product'), 'Explicit source product category'
    text = ' '.join(str(row.get(k) or '') for k in ('rawName', 'name', 'nameJa'))
    # Edition/promo annotations describe a single card's provenance, not the
    # sale unit. Keep packaging phrases in the actual product title only.
    text = re.sub(r'【[^】]*】', '', text)
    text = re.sub(r'(?:ブースター[・\s]*)?(?:BOX|ボックス)(?:購入)?特典|\bbooster\s+box\s+promo\b', '', text, flags=re.I)
    if re.search(r'(?:ブースター|スターター|ディスプレイ)[・\s]*(?:BOX|ボックス|箱)|\b(?:booster|display|starter)\s+box(?:es)?\b', text, re.I):
        return 'sealed', 'box', 'Explicit booster/display box expression in source product name'
    if re.search(r'ブースター[・\s]*パック|\bbooster\s+pack(?:s)?\b', text, re.I):
        return 'sealed', 'pack', 'Explicit booster pack expression in source product name'
    if re.search(r'[（(]1\s*パック[)）]', text) and 'ブースター' in text:
        return 'sealed', 'pack', 'Explicit one-pack booster quantity in source product name'
    if re.search(r'構築済みデッキ|スターター[・\s]*(?:キット|セット|パック)|統率者デッキ[「『]|プレリリース[・\s]*(?:パック|キット)|\b(?:starter|commander)\s+deck\b', text, re.I):
        return 'sealed', 'product', 'Explicit packaged deck/kit expression in source product name'
    if re.search(r'《[^》]*\bBundle\b[^》]*》', text, re.I) and re.search(r'英語版|日本語版', text):
        return 'sealed', 'product', 'Explicit packaged Bundle title with edition language'
    return 'card', 'card', 'Source single-card listing; no explicit packaging expression'


def packaging_languages(text):
    named = {'英語版': 'EN', '日本語版': 'JP', 'フランス語版': 'FR', 'ドイツ語版': 'DE',
             'イタリア語版': 'IT', 'スペイン語版': 'ES', 'ポルトガル語版': 'PT', 'ロシア語版': 'RU',
             '韓国語版': 'KO', '中国語版': 'ZH', '簡体字中国語版': 'ZH-CN', '繁体字中国語版': 'ZH-TW',
             '中国語簡体字版': 'ZH-CN', '中国語繁体字版': 'ZH-TW', 'ファイレクシア語版': 'PHY'}
    codes = {'EN': 'EN', 'JP': 'JP', 'JA': 'JP', 'FR': 'FR', 'DE': 'DE', 'IT': 'IT', 'ES': 'ES',
             'PT': 'PT', 'RU': 'RU', 'KO': 'KO', 'KR': 'KO', 'ZH': 'ZH', 'CN': 'ZH-CN', 'TW': 'ZH-TW', 'PHY': 'PHY'}
    pattern = '|'.join(re.escape(k) for k in sorted(named, key=len, reverse=True))
    langs = {named[m.group()] for m in re.finditer(pattern, text)}
    langs.update(codes[m.group(1).upper()] for m in re.finditer(r'【(' + '|'.join(codes) + r')】', text, re.I))
    # Unsupported explicit language text must not inherit a stale JP search
    # locale. Recognized language phrases are removed before this check.
    unsupported = bool(re.search(r'[一-鿿ァ-ヶー]+語版', re.sub(pattern, '', text)))
    return langs, unsupported


def normalize(row):
    result = dict(row)
    kind, unit, evidence = product_classification(result)
    result['productType'] = kind; result['unit'] = unit
    result.setdefault('productTypeEvidence', evidence)
    result.setdefault('condition', 'NM' if result['productType'] == 'card' else 'unknown')
    result.setdefault('conditionRaw', '')
    result.setdefault('sourceProductId', str(result.get('id') or result.get('productId') or ''))
    result['sourceProductId'] = str(result['sourceProductId'])
    result.setdefault('language', 'unknown'); result.setdefault('foil', None)
    result.setdefault('finish', 'not_applicable' if result['productType'] == 'sealed' else ('unknown' if result['foil'] is None else 'foil' if result['foil'] else 'nonfoil'))
    if result['finish'] not in ('foil', 'nonfoil'): result['foil'] = None
    result.setdefault('matchStatus', 'unmatched')
    if kind == 'sealed':
        result.update(condition='unknown', finish='unknown', foil=None, identityResolved=False, matchStatus='sealedProduct')
        if result.get('scryfallId'): result['sourceScryfallId'] = result.pop('scryfallId')
        text = ' '.join(str(result.get(k) or '') for k in ('rawName', 'name', 'nameJa'))
        langs, unsupported = packaging_languages(text)
        if (langs or unsupported) and result.get('languageStatus') != 'conflictingSourceLanguages':
            result.setdefault('sourceLanguage', result['language'])
            if len(langs) == 1 and not unsupported:
                result['language'] = next(iter(langs)); result['languageStatus'] = 'explicitPackagingLanguage'
            else:
                result['language'] = 'unknown'
                result['languageStatus'] = 'unsupportedPackagingLanguage' if unsupported else 'conflictingPackagingLanguage'
    return result


def positive_price(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def source_name_keys(value):
    """Read explicit source wrappers/split separators, never a positional alias."""
    text = str(value or '')
    wrapped = re.search(r'《([^》]+)》', text)
    if wrapped:
        text = re.split(r'(?<!/)/(?!/)', wrapped[1], maxsplit=1)[-1]
    return {name_key(text), name_key(text.replace('+', ' // '))} - {''}


def chinese_name_index(ck_cards):
    by_name = defaultdict(set); by_print_name = defaultdict(set)
    for row in ck_cards:
        if not row.get('name') or not row.get('cn'): continue
        name = name_key(row['name'])
        by_name[name].add(row['cn'])
        if row.get('scryfallId'): by_print_name[(row['scryfallId'], name)].add(row['cn'])
    return by_name, by_print_name


def trusted_chinese_name(row, indexes):
    """CN is a name-bound display label, not a product-position/number join."""
    by_name, by_print_name = indexes
    name = name_key(row.get('name'))
    exact = by_print_name.get((row.get('scryfallId'), name), set())
    if len(exact) == 1: return next(iter(exact)), 'ckExactPrintName'
    candidates = by_name.get(name, set())
    if len(candidates) == 1: return next(iter(candidates)), 'ckExactName'
    return '', 'unavailable'


def identity_references(ck_cards, catalog_path, needed):
    references = {}
    for row in ck_cards:
        sid = row.get('scryfallId')
        if sid and row.get('name'):
            references.setdefault(sid, {'name': row['name'], 'names': set()})['names'].update(source_name_keys(row['name']))
    if catalog_path.exists():
        for card in read_cards(catalog_path):
            if card['id'] in needed:
                references[card['id']] = {'name': card['name'], 'names': card_name_keys(card)}
    return references


def name_matches_identity(row, references):
    ref = references.get(row.get('scryfallId'))
    return not ref or bool(source_name_keys(row.get('name')) & ref['names'])


def bigweb_indexes(cards, aliases):
    """Remember uniqueness across the entire catalog, including JP-only art.

    The regular index uses English canonical cards. Counting only that index
    would incorrectly make WAR Karn unique while omitting Japanese art #1★.
    """
    unique = {}
    def remembering():
        for card in cards:
            names = {card.get('name')} | {f.get('name') for f in card.get('card_faces') or []}
            for name in names:
                if not name or not card.get('set'): continue
                identity = (card['set'], name_key(name))
                if identity not in unique:
                    images = card.get('image_uris') or (card.get('card_faces') or [{}])[0].get('image_uris') or {}
                    unique[identity] = {k: card.get(k) for k in ('id', 'name', 'set', 'collector_number', 'finishes', 'lang', 'oversized')}
                    unique[identity]['image'] = images.get('normal')
                elif unique[identity] and unique[identity]['id'] != card.get('id'):
                    unique[identity] = None
            yield card
    index = index_prints(remembering(), aliases)
    return index, unique


def resolve_bigweb(row, index, unique):
    """Allow missing numbers only for a proven unique ordinary printing.

    A bare numeric comment may corroborate that unique printing, but it never
    chooses between variants. Mixed text, alternate-set suffixes and special
    treatments retain their source-specific identity for review.
    """
    if row['productType'] == 'sealed': return {**row, 'matchStatus': 'sealedProduct'}
    if row['finish'] not in ('foil', 'nonfoil'):
        return {**row, 'matchStatus': 'specialFinish' if row['finish'] != 'unknown' else 'finishUnspecified'}
    raw_set = str(row.get('rawSet') or row.get('set') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9]{2,6}', raw_set): return {**row, 'matchStatus': 'variantUnverified'}
    code = ALIASES.get(raw_set, raw_set.lower())
    context = ' '.join(str(row.get(k) or '') for k in ('rawName', 'variant', 'comment', 'description'))
    if SPECIAL.search(context): return {**row, 'matchStatus': 'specialFinish'}
    if row.get('collectorNumber'):
        return resolve({**row, 'rawSet': raw_set}, index)
    comment = str(row.get('comment') or '').strip()
    if (comment and not re.fullmatch(r'\d+[a-zA-Z★]?', comment)) or row.get('description') or row.get('variant'):
        return {**row, 'matchStatus': 'variantUnverified'}
    card = unique.get((code, name_key(row.get('name') or '')))
    if not card or card.get('oversized'): return {**row, 'matchStatus': 'numberMissing'}
    if row['language'] not in ('EN', 'JP') or (card.get('lang') != 'en' and not (card.get('lang') == 'ja' and row['language'] == 'JP')):
        return {**row, 'matchStatus': 'languageUnverified'}
    if row['finish'] not in (card.get('finishes') or []): return {**row, 'matchStatus': 'finishMismatch'}
    if comment and number(comment) != number(card.get('collector_number')):
        return {**row, 'matchStatus': 'commentNumberMismatch'}
    return {**row, 'set': code, 'scryfallId': card['id'], 'name': card['name'],
            'collectorNumber': card['collector_number'], 'sourceImage': row.get('sourceImage') or row.get('image'),
            'image': card.get('image') or row.get('image'), 'matchStatus': 'verified',
            'matchEvidence': 'Exact official set/name/finish; only one printing across the complete available catalog, including all catalog languages; comment not used to disambiguate'}


def raw_records(hr, cr, matched, compare, catalog, extra):
    """Exactly one row per positive source product/language, before enrichment."""
    proof = {str(x['productId']): x for x in catalog['items'] if x['matchStatus'] == 'verified'}
    old_hr = defaultdict(list)
    for row in compare['items']:
        pid = re.search(r'/detail/(\d+)', row.get('hareruyaUrl', ''))
        if pid: old_hr[(pid[1], row['language'])].append(row)
    matched_cr = defaultdict(list)
    for row in matched['items']:
        matched_cr[(str(row.get('ochaProductId')), row.get('cardRushName'), row.get('language'))].append(row)
    for row in hr['items']:
        price = (row.get('buy') or {}).get(row['language'])
        if not price or price <= 0: continue
        pid = str(row['productId']); evidence = proof.get(pid) if row['language'] == 'EN' else None
        base = normalize({**row, 'store': 'hareruya', 'sourceProductId': pid, 'buyJpy': price,
                          'rawSet': row.get('set'), 'capturedAt': row.get('buyCapturedAt') or row.get('capturedAt'),
                          'sourceUrl': row.get('buyUrl'), 'conditionBasis': 'Official standard buylist baseline',
                          'failed': bool(row.get('captureError'))})
        if base['productType'] == 'sealed':
            yield base
            continue
        if evidence and row.get('foil') is not None and evidence['finish'] == base['finish']:
            base.update({k: evidence[k] for k in ('scryfallId', 'set', 'collectorNumber') if evidence.get(k)})
            base.update(matchStatus='verified', identityResolved=True)
        else:
            # The historical comparison provides a display identity only. Its
            # unknown-finish inference is deliberately not imported.
            candidates = old_hr.get((pid, row['language']), [])
            if len(candidates) == 1 and row.get('foil') is not None and candidates[0].get('foil') == row['foil']:
                base.update({k: candidates[0].get(k) for k in ('scryfallId', 'set', 'collectorNumber')})
                base.update(matchStatus='sourceMatchedUnverified', identityResolved=True)
            else: base['matchStatus'] = 'finishUnspecified' if row.get('foil') is None else 'identityUnverified'
        yield base
    for row in cr['items']:
        if not row.get('amount') or row['amount'] <= 0: continue
        num, finish, ja, en, _ = parse_name(row.get('name', ''))
        signed = bool(re.search(r'signed|signature|サイン', row.get('name', '') + ' ' + row.get('condition', ''), re.I))
        language = {'日本語': 'JP', '英語': 'EN', 'イタリア語': 'IT'}.get(row.get('language'), 'unknown')
        base = normalize({'store': 'cardrush', 'sourceProductId': str(row['id']), 'name': en, 'nameJa': ja,
                          'rawName': row.get('name'), 'rawSet': row.get('pack_code'), 'set': set_code(row.get('pack_code')) or row.get('pack_code', ''),
                          'collectorNumber': num or '', 'language': language, 'foil': finish == 'foil' if finish != 'etched' else None,
                          'finish': finish, 'condition': 'SIGNED' if signed else condition(row.get('condition'), 'NM'), 'conditionRaw': row.get('condition', ''),
                          'conditionBasis': 'Explicit source condition' if row.get('condition') else 'Official standard buylist baseline',
                          'buyJpy': row['amount'], 'capturedAt': cr['meta'].get('collectedAt'), 'sourceUpdatedAt': row.get('updated_at'),
                          'sourceUrl': 'https://cardrush.media/mtg/buying_prices?name=' + quote_plus(row.get('name', '')),
                          'image': (row.get('ocha_product') or {}).get('image_source', ''), 'ochaProductId': row.get('mtg_ocha_product_id')})
        if base['productType'] == 'sealed':
            yield base
            continue
        candidates = matched_cr.get((str(row.get('mtg_ocha_product_id')), row.get('name'), row.get('language')), [])
        identities = {(x.get('scryfallId'), x.get('foil')) for x in candidates}
        special = bool(SPECIAL.search(row.get('name', '') + ' ' + str(row.get('extra_difference') or '')))
        if len(identities) == 1 and finish in ('foil', 'nonfoil') and not special:
            source = candidates[0]
            base.update({k: source[k] for k in ('scryfallId', 'set', 'collectorNumber')})
            base.update(matchStatus='verified', identityResolved=True)
        else: base['matchStatus'] = 'specialFinish' if finish == 'etched' or special else 'identityUnverified'
        yield base
    failed_stores = {s['id'] for s in extra.get('stores', []) if s.get('error') or s.get('status') in ('retained', 'unavailable', 'blocked', 'reviewRequired')}
    for row in extra['items']:
        if row.get('buyJpy', 0) > 0:
            base = normalize(row)
            if row.get('store') in failed_stores: base['failed'] = True
            base['identityResolved'] = base['matchStatus'] == 'verified'
            yield base


def make_offer(card, store, price, captured, url, verified=True, quantity=None, currency='JPY', original=None, failed=False, source=None):
    source = normalize(source or card)
    qid = ':'.join(str(x) for x in (store, source['sourceProductId'], source['language'], source['condition'], source['finish']))
    return {'id': qid, 'store': store, 'priceJpy': round(float(price), 4), 'currency': currency,
            'originalPrice': float(original if original is not None else price), 'capturedAt': captured,
            'url': url, 'verified': bool(verified), 'quantity': quantity, 'failed': failed,
            **{k: source.get(k) for k in ('productType', 'condition', 'conditionRaw', 'conditionBasis', 'finish', 'foil', 'unit', 'sourceProductId', 'matchStatus', 'sourceUpdatedAt', 'image', 'rawName', 'rawSet', 'sourceSha256', 'finishEvidence', 'matchEvidence', 'variant', 'comment', 'quantityMeaning')},
            **{k: source[k] for k in ('sourceFile', 'sourcePage', 'sourceRow', 'sourceCol', 'sourceDocumentDate', 'sourceUpdatedAtRaw', 'perCustomerLimit') if source.get(k) is not None},
            **{k: source[k] for k in ('retailSource', 'stockStatus', 'stockEvidence', 'taxIncluded', 'priceEvidence') if k in source},
            'sourceImage': source.get('sourceImage') or source.get('image'),
            'sourceName': source.get('sourceName') or source.get('name'),
            'sourceCn': source.get('sourceCn', source.get('cn')),
            'sourceScryfallId': source.get('sourceScryfallId'),
            'productTypeEvidence': source.get('productTypeEvidence'),
            'sourceLanguage': source.get('sourceLanguage'), 'languageStatus': source.get('languageStatus'),
            'scryfallId': card.get('scryfallId'), 'language': source['language']}


def validated_partial(path):
    data = read(str(path))
    meta = data.get('meta', {})
    if (meta.get('complete') is not False or meta.get('coverage') != 'verifiedPartialDirectory'
            or meta.get('rowsValidated') is not True or not meta.get('snapshotId')
            or meta.get('completedAt') or not isinstance(data.get('items'), list)):
        raise ValueError('BIGWEB partial snapshot requires validated rows and explicit incomplete coverage')
    identifiers = set()
    for row in data['items']:
        identifier = str(row.get('sourceProductId') or row.get('id') or '')
        if (not identifier or identifier in identifiers or not row.get('capturedAt')
                or not row.get('sourceUrl') or not re.fullmatch('[a-f0-9]{64}', row.get('sourceSha256', ''))):
            raise ValueError('BIGWEB partial row is duplicated or lacks source evidence')
        identifiers.add(identifier)
    return data


def build(input_dir=None, output_dir=None, bigweb_snapshot=None, bigweb_progress=None, catalog_path=None,
          bigweb_partial=None, shops_snapshot=None, retail_snapshots=None, cardrush_status=None):
    input_dir = Path(input_dir or ROOT); output_dir = Path(output_dir or input_dir)
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    load = lambda name, default=None: read(name, input_dir, default)
    compare = load('cardrush_hareruya_compare.json.gz')
    extra = read(str(shops_snapshot)) if shops_snapshot else load('japan_shops_extra.json.gz')
    if len({s['id'] for s in extra['stores']}) != len(extra['stores']):
        raise ValueError('Duplicate Japanese shop identity')
    hr = load('hareruya_prices_light.json.gz'); cr = load('cardrush_buylist_raw.json.gz'); matched = load('cardrush_buylist_matched.json.gz')
    catalog = load('hareruya_opportunity_catalog.json.gz'); ck = load('data.json.gz'); fx = load('hareruya_ck_fx.json')
    recent_ck = load('hareruya_ck_retail.json.gz', {'meta': {}, 'cards': []})
    bigweb = read(str(bigweb_snapshot), default={'meta': {}, 'stores': [], 'items': []}) if bigweb_snapshot else {'meta': {}, 'stores': [], 'items': []}
    if bigweb['items'] and not (bigweb.get('meta', {}).get('completedAt') and (bigweb['meta'].get('complete') is True or bigweb['meta'].get('coverage') == 'completePublicDirectory')):
        raise ValueError('BIGWEB publication requires an explicitly completed directory snapshot')
    if bigweb_partial:
        if bigweb_snapshot: raise ValueError('Choose one BIGWEB complete or partial snapshot')
        bigweb = validated_partial(bigweb_partial)
    progress = read(str(bigweb_progress), default={}) if bigweb_progress else {}
    quarantine = set()
    if progress.get('publishedSnapshotId') and progress.get('publishedSnapshotId') == bigweb.get('meta', {}).get('snapshotId'):
        quarantine = {str(x) for x in progress.get('quarantineProductIds', [])}
    records = list(raw_records(hr, cr, matched, compare, catalog, extra))
    # Source rows have now become independent normalized records. Release the
    # redundant raw dictionaries before adding the full retail catalogs.
    cr_item_count = len(cr.pop('items'))
    extra.pop('items')
    del matched, compare
    bigweb_item_count = len(bigweb['items'])
    bigweb_nonpositive = sum(not positive_price(r.get('buyJpy')) for r in bigweb['items'])
    retail_records, retail_stores = load_snapshots(retail_snapshots)
    path = Path(catalog_path or input_dir / '.cache/hareruya-scryfall/default.jsonl.gz')
    if bigweb['items'] or any(r['store'] in ('bigweb_online', 'toretoku') for r in retail_records):
        aliases = defaultdict(set)
        for r in hr['items']:
            if r.get('name') and r.get('nameJa'): aliases[name_key(r['name'])].add(name_key(r['nameJa']))
        index, unique = bigweb_indexes(read_cards(path), aliases) if path.exists() else ({}, {})
        for source in bigweb['items']:
            if str(source.get('sourceProductId') or source.get('id')) in quarantine: continue
            if not positive_price(source.get('buyJpy')): continue
            row = normalize({**source, 'store': 'bigweb_online'})
            row = normalize(resolve_bigweb(row, index, unique))
            row['identityResolved'] = row['matchStatus'] == 'verified'; records.append(row)
        bigweb.pop('items')
        for source in retail_records:
            if source['store'] not in ('bigweb_online', 'toretoku'): continue
            row = normalize(source)
            if source['store'] == 'bigweb_online': row = normalize(resolve_bigweb(row, index, unique))
            elif row['finish'] in ('foil', 'nonfoil') and row['language'] in ('EN', 'JP'):
                row = normalize(resolve(row, index))
            else: row['matchStatus'] = 'unsupportedRetailIdentity'
            source.update(row, identityResolved=row['matchStatus'] == 'verified')
        del index, unique, aliases
    retail_records = [r for r in retail_records if r['store'] != 'cardrush'] + resolve_cardrush([r for r in retail_records if r['store'] == 'cardrush'], path)
    needed = {r.get('scryfallId') for r in records + retail_records if r.get('identityResolved')} | {r.get('scryfallId') for r in ck['cards']}
    references = identity_references(ck['cards'], path, needed)
    cn_indexes = chinese_name_index(ck['cards'])
    # Explicit packaging language can correct old search-locale labels. If
    # that would collapse distinct source rows, retain original labels and
    # mark them for review rather than merging their prices.
    language_groups = defaultdict(list)
    for row in records:
        language_groups[tuple(row.get(k) for k in ('store', 'sourceProductId', 'language', 'condition', 'finish'))].append(row)
    for group in language_groups.values():
        if len(group) > 1 and any(r.get('languageStatus') in ('explicitPackagingLanguage', 'unsupportedPackagingLanguage', 'conflictingPackagingLanguage') for r in group):
            for row in group:
                row['language'] = row.get('sourceLanguage', row['language'])
                row['languageStatus'] = 'conflictingSourceLanguages'
    identity_mismatches = 0; cn_corrected = 0; cn_omitted = 0
    for row in records + retail_records:
        row['sourceName'] = row.get('name'); row['sourceCn'] = row.get('cn')
        if row.get('identityResolved') and not name_matches_identity(row, references):
            row['sourceScryfallId'] = row.pop('scryfallId', None)
            row.update(identityResolved=False, matchStatus='identityNameMismatch')
            identity_mismatches += 1
    usd_jpy = float(fx['rates']['JPY']); jpy_cny = float(hr['meta']['jpyCny'])
    cards = {}; buys = defaultdict(list); sales = defaultdict(list); quote_ids = set()
    def add_card(row, identity):
        if identity not in cards:
            cards[identity] = {field: row.get(field) for field in CARD_FIELDS}
            reference = references.get(row.get('scryfallId'))
            if reference and name_matches_identity(row, references): cards[identity]['name'] = reference['name']
            cards[identity]['cn'], cards[identity]['cnSource'] = trusted_chinese_name(cards[identity], cn_indexes)
            cards[identity].update(key=identity, quotes=[])
        return cards[identity]
    for row in records:
        if row.get('identityResolved') and row.get('scryfallId') and row['foil'] is not None and row['productType'] == 'card':
            identity = key(row['scryfallId'], row['foil'], row['language'])
        else: identity = ':'.join(str(row.get(k, '')) for k in ('store', 'sourceProductId', 'language', 'condition', 'finish'))
        card = add_card(row, identity)
        if row.get('cn') and row['cn'] != card.get('cn'):
            if card.get('cn'): cn_corrected += 1
            else: cn_omitted += 1
        quote = make_offer(card, row['store'], row['buyJpy'], row.get('capturedAt'), row.get('sourceUrl'),
                           row['matchStatus'] == 'verified', row.get('quantity'), failed=bool(row.get('failed')), source=row)
        if quote['id'] in quote_ids: raise ValueError('Duplicate source quote ID: ' + quote['id'])
        quote_ids.add(quote['id']); card['quotes'].append(quote)
        if quote['verified'] and quote['condition'] == 'NM': buys[identity].append(quote)
    # Preserve every listing but do not calculate spreads from conflicting NM
    # quotations for the same store and canonical printing.
    conflicts = 0
    for identity, offers in list(buys.items()):
        grouped = defaultdict(list)
        for q in offers: grouped[q['store']].append(q)
        valid = []
        for group in grouped.values():
            if len({q['priceJpy'] for q in group}) != 1:
                conflicts += 1
                for q in group: q['opportunityExcludedReason'] = 'conflictingQuotes'
            else: valid.append(group[0])
        buys[identity] = valid
    by_product = {(str(x['productId']), x['language']): x for x in hr['items']}
    for proof in catalog['items']:
        if proof['matchStatus'] != 'verified' or proof.get('language') != 'EN': continue
        pid = str(proof['productId']); row = by_product.get((pid, 'EN'), {})
        price = row.get('sale', {}).get('EN', {}).get('NM')
        if not price or row.get('retailVerified') is not True: continue
        if normalize(row)['productType'] != 'card': continue
        if not name_matches_identity(proof, references) or not name_matches_identity({**row, 'scryfallId': proof['scryfallId']}, references): continue
        identity = key(proof['scryfallId'], proof['finish'] == 'foil', 'EN')
        source = normalize({**proof, 'sourceProductId': pid, 'sourceCn': row.get('cn'), 'foil': proof['finish'] == 'foil', 'condition': 'NM', 'conditionBasis': 'Explicit NM retail table'})
        card = add_card(source, identity)
        sales[identity].append(make_offer(card, 'hareruya', price, row.get('saleCapturedAt'), row.get('saleUrl'),
                            quantity=(row.get('saleStock') or {}).get('EN', {}).get('NM'), failed=bool(row.get('saleCaptureError')), source=source))
    for row in retail_records:
        if (not row.get('identityResolved') or row.get('productType') != 'card'
                or row.get('finish') not in ('foil', 'nonfoil') or row.get('language') not in ('EN', 'JP')
                or row.get('condition') not in ('NM', 'NM_RANGE')): continue
        identity = key(row['scryfallId'], row['finish'] == 'foil', row['language'])
        card = add_card(row, identity)
        sales[identity].append(make_offer(card, row['store'], row['saleJpy'], row['capturedAt'], row['sourceUrl'],
                                          quantity=row.get('quantity'), failed=row.get('failed', False), source=row))
    recent_skus = defaultdict(list)
    for row in recent_ck['cards']: recent_skus[row['sku']].append(row)
    ck_index = defaultdict(list)
    for row in ck['cards']:
        if not row.get('scryfallId') or row.get('foil') is None or SPECIAL.search(row.get('variation', '')) or NON_ENGLISH.search(row.get('edition', '') + ' ' + row.get('variation', '')): continue
        if not name_matches_identity(row, references): continue
        identity = key(row['scryfallId'], row['foil'], 'EN')
        if identity in cards: ck_index[identity].append(row)
    for identity, rows in ck_index.items():
        if len(rows) != 1: continue
        row = rows[0]; card = cards[identity]; recent_rows = recent_skus.get(row['sku'], [])
        row, observed, source_time = newer_ck_quote(row, ck['meta'], recent_rows[0] if len(recent_rows) == 1 else None, recent_ck['meta'])
        source = normalize({**card, 'sourceProductId': row['sku'], 'condition': 'NM', 'matchStatus': 'verified', 'conditionBasis': 'Explicit CK NM retail / standard buylist'})
        conditions = row.get('conditions', {}); cost = float(conditions.get('nm_price') or 0)
        if cost > 0:
            sales[identity].append({**make_offer(card, 'ck', cost * usd_jpy, observed, row['ckUrl'], quantity=conditions.get('nm_qty'), currency='USD', original=cost, source=source), 'sourceTimeRaw': source_time})
        if row.get('cashUsd', 0) > 0 and row.get('qtyBuying', 0) > 0:
            buys[identity].append({**make_offer(card, 'ck', row['cashUsd'] * usd_jpy, observed, row['ckUrl'], quantity=row['qtyBuying'], currency='USD', original=row['cashUsd'], source=source), 'sourceTimeRaw': source_time})
    opportunities = []
    for identity, offers in sales.items():
        sellers = defaultdict(list)
        for q in offers: sellers[q['store']].append(q)
        for group in sellers.values():
            # Each new retail SKU is independently quoted. Do not silently drop
            # known-stock SKUs because another condition range shares a print.
            if len(group) != 1 and not all(q.get('retailSource') for q in group): continue
            for sale in group:
                for buy in buys.get(identity, []):
                    result = opportunity(cards[identity], sale, buy, at, fresh(fx.get('sourceAt'), at, 72))
                    if result: opportunities.append(result)
    opportunities.sort(key=lambda x: -x['grossJpy'])
    rows = sorted((c for c in cards.values() if c['quotes']), key=lambda x: x['key'])
    for card in rows:
        if len({q['condition'] for q in card['quotes']}) > 1: card['condition'] = 'mixed'
        card['matchStatus'] = 'verified' if any(q['verified'] for q in card['quotes']) else card['matchStatus']
    sources = [
        {'id': 'hareruya', 'name': '晴屋', 'status': 'partial', 'coverageStatus': 'partial', 'catalogItems': len(hr['items']), 'coverage': '已采集公开目录的全部正价；含历史报价，轮换更新未完成', 'url': 'https://www.hareruyamtg.com/ja/purchase/', 'capturedAt': hr['meta'].get('lastSuccessfulAt'), 'exclusions': {'nonPositivePrice': len(hr['items']) - sum(r['store'] == 'hareruya' for r in records)}},
        {'id': 'cardrush', 'name': 'Card Rush', 'status': 'ok', 'coverageStatus': 'snapshotComplete', 'catalogItems': cr_item_count, 'coverage': '公开清单全部正价；未核对版本也保留展示', 'url': 'https://cardrush.media/mtg/buying_prices', 'capturedAt': cr['meta'].get('collectedAt'), 'exclusions': {'nonPositivePrice': cr_item_count - sum(r['store'] == 'cardrush' for r in records)}},
        *[dict(x) for x in extra['stores']], *[dict(x) for x in bigweb.get('stores', [])],
    ]
    if not any(s['id'] == 'dorasuta' for s in sources):
        sources.append({'id': 'dorasuta', 'name': '龙星 Dragon Star', 'status': 'unavailable', 'coverageStatus': 'unavailable', 'coverage': '接口返回 HTTP 403，尚未接入', 'url': 'https://buy.dorasuta.jp/mtg/product-list', 'rows': 0})
    if progress or bigweb_snapshot or bigweb_partial:
        bw = next((x for x in sources if x['id'] == 'bigweb_online'), None)
        if bw is None:
            bw = {'id': 'bigweb_online', 'name': 'BIGWEB', 'status': 'collecting', 'coverageStatus': 'collecting', 'coverage': '公开在线回收目录，已核实记录分批发布', 'url': 'https://www.bigweb.co.jp/ja/purchase/mtg'}; sources.append(bw)
        bw['progress'] = progress
        if bigweb_item_count:
            bm = bigweb.get('meta', {})
            bw['coverageStatus'] = 'snapshotComplete' if bm.get('complete') is True or bm.get('coverage') == 'completePublicDirectory' else 'partial'
            bw['snapshotId'] = bm.get('snapshotId'); bw['completedAt'] = bm.get('completedAt')
            bw['catalogItems'] = bm.get('totalCatalogItems', bm.get('reportedItems', bigweb_item_count))
            bw['exclusions'] = dict(bm.get('exclusions') or {'nonPositivePrice': bigweb_nonpositive})
            if quarantine: bw['exclusions']['refreshQuarantined'] = len(quarantine)
            if bigweb_partial:
                bw.update(status='partial', coverageStatus='partial', coverage='已核实的公开回收报价；全目录扫描及缺口核对仍在进行',
                          capturedAt=bm.get('capturedAt') or bm.get('generatedAt'),
                          catalogCoverage={k: bm.get(k) for k in ('reportedItems', 'observedItems', 'scanFinished', 'duplicateItems', 'conflictingItems', 'missingItems', 'reconciliation')})
                if bm.get('scanFinished'):
                    bw['coverage'] = '已扫描所有初始公开分页；计数、重复与冲突核对结果另列，不代表全目录完整'
    next(x for x in sources if x['id'] == 'cardrush').update(source_health(cr['meta'], read(str(cardrush_status)) if cardrush_status else load('cardrush_buylist_status.json', default={}), datetime.fromisoformat(at)))
    all_quotes = defaultdict(list)
    for card in rows:
        for q in card['quotes']: all_quotes[q['store']].append(q)
    for source in sources:
        quotes = all_quotes[source['id']]
        source.update(displayQuotes=len(quotes), validQuotes=len(quotes), verifiedQuotes=sum(q['verified'] for q in quotes),
                      recentQuotes=sum(quote_fresh(q, at) for q in quotes), cardQuotes=sum(q['productType'] == 'card' for q in quotes),
                      sealedQuotes=sum(q['productType'] == 'sealed' for q in quotes), uniquePrints=len({(q['scryfallId'], q['language'], q['finish']) for q in quotes if q['verified']}))
        source.setdefault('catalogItems', len({q['sourceProductId'] for q in quotes})); source.setdefault('exclusions', {})
        source.setdefault('coverageStatus', 'curated' if source['id'] in ('bigmagic', 'toretoku') else 'partial')
        source['matchReasons'] = dict(Counter(q['matchStatus'] for q in quotes))
    for sid, source in retail_stores.items():
        registered = next((s for s in sources if s['id'] == sid), None)
        if registered is None:
            registered = {'id': sid, 'name': source['name'], 'url': source['url'], 'status': 'retailOnly',
                          'coverageStatus': 'retailOnly', 'coverage': '已接入售价；尚无回收目录', 'displayQuotes': 0,
                          'validQuotes': 0, 'cardQuotes': 0, 'sealedQuotes': 0, 'verifiedQuotes': 0}
            sources.append(registered)
        registered['retail'] = retail_summary(source, [r for r in retail_records if r['store'] == sid])
    meta = {'schemaVersion': 2, 'generatedAt': at, 'rows': len(rows), 'validQuotes': len(quote_ids), 'opportunities': len(opportunities), 'conflictingQuotesExcluded': conflicts,
            'usdJpy': usd_jpy, 'jpyCny': jpy_cny, 'fxSourceAt': fx.get('sourceAt'), 'fxSource': 'https://open.er-api.com/v6/latest/USD',
            'ckObservedAt': ck['meta']['generatedAt'], 'ckSourceTimeRaw': ck['meta'].get('cardKingdomCreatedAt'),
            'ckRecentObservedAt': recent_ck['meta'].get('capturedAt'), 'ckRecentSourceTimeRaw': recent_ck['meta'].get('sourceCreatedAtRaw'),
            'scope': 'All positive source quotes displayed; spreads require exact printing, same language/finish, card product, NM buy grade, and NM sale grade or explicitly reviewed Card Rush NM-to-NM-minus range.',
            'retailSources': ['ck', 'hareruya'] + sorted(retail_stores), 'buySources': ['ck'] + [s['id'] for s in sources if s['displayQuotes']],
            'additionalRetailQuotes': len(retail_records),
            'additionalRetailMatched': sum(r.get('identityResolved', False) for r in retail_records)}
    meta.update(bigwebSnapshotId=bigweb.get('meta', {}).get('snapshotId'), bigwebCompletedAt=bigweb.get('meta', {}).get('completedAt'))
    meta.update(bigwebCoverage=bigweb.get('meta', {}).get('coverage'), bigwebComplete=bool(bigweb.get('meta', {}).get('complete') is True or bigweb.get('meta', {}).get('coverage') == 'completePublicDirectory'))
    meta.update(identityNameMismatchesExcluded=identity_mismatches, sourceCnCorrected=cn_corrected, sourceCnOmitted=cn_omitted)
    shards = []
    for source in sources:
        for product_type in ('card', 'sealed'):
            selected = [{**card, 'quotes': [q for q in card['quotes'] if q['store'] == source['id'] and q['productType'] == product_type]} for card in rows if card['productType'] == product_type and any(q['store'] == source['id'] for q in card['quotes'])]
            if not selected: continue
            pending = output_dir / 'japan-data' / 'pending.json.gz'
            write(pending.name, {'items': selected}, pending.parent)
            digestor = hashlib.sha256()
            with pending.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''): digestor.update(chunk)
            digest = digestor.hexdigest(); size = pending.stat().st_size
            name = f"japan-data/{source['id']}-{product_type}-{digest[:16]}.json.gz"
            path = output_dir / name; path.parent.mkdir(parents=True, exist_ok=True)
            pending.replace(path)
            shards.append({'store': source['id'], 'productType': product_type, 'url': name, 'sha256': digest,
                           'bytes': size, 'rows': len(selected), 'quotes': sum(len(x['quotes']) for x in selected)})
    manifest = {'schemaVersion': 2, 'meta': meta, 'stores': sources, 'shards': shards}
    write('japan-market.json.gz', {'meta': meta, 'stores': sources, 'items': rows}, output_dir)
    write('japan-opportunities.json.gz', {'meta': meta, 'stores': sources, 'items': opportunities}, output_dir)
    write('japan-sources.json', {'meta': meta, 'stores': sources}, output_dir)
    write('japan-market-manifest.json', manifest, output_dir)
    current = {s['url'] for s in shards}
    for path in (output_dir / 'japan-data').glob('*.json.gz'):
        if re.fullmatch(r'[a-z0-9_]+-(?:card|sealed)-[a-f0-9]{16}\.json\.gz', path.name) and str(path.relative_to(output_dir)) not in current:
            path.unlink()
    print(json.dumps({'meta': meta, 'stores': sources, 'shards': shards}, ensure_ascii=False))
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cardrush-status', type=Path)
    parser.add_argument('--input-dir', type=Path, default=ROOT)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--bigweb-snapshot', type=Path)
    parser.add_argument('--bigweb-progress', type=Path)
    parser.add_argument('--bigweb-partial', type=Path)
    parser.add_argument('--shops-snapshot', type=Path)
    parser.add_argument('--catalog', type=Path)
    parser.add_argument('--retail-snapshot', action='append', type=Path, default=[])
    args = parser.parse_args()
    build(args.input_dir, args.output_dir, args.bigweb_snapshot, args.bigweb_progress, args.catalog,
          args.bigweb_partial, args.shops_snapshot, args.retail_snapshot, args.cardrush_status)
