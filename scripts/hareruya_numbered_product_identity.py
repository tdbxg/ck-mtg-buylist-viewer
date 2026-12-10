"""Numbered LCC box toppers and strict competing CK physical claims."""
import re
from urllib.parse import parse_qs, urlparse

from hareruya_catalog_product_identity import (SOURCE_FIELDS, OFFICIAL_FIELDS, CK_FIELDS,
    EVIDENCE_FIELDS, source_identity, official_identity)

METHOD = 'explicitNumberedBorderlessBoxTopper'
TARGET_SETS = frozenset({'lcc'})
BOX_TOPPER_NUMBERS = frozenset(str(n) for n in range(101, 121))
PRODUCT = 'The Lost Caverns of Ixalan Commander'
CK_EDITION = 'The Lost Caverns of Ixalan Commander Decks Variants'


def numbered_product_source_scope(row):
    from build_hareruya_opportunities import number
    return ((row.get('rawSet') or row.get('set')) == 'LCC'
            and number(row.get('collectorNumber')) in BOX_TOPPER_NUMBERS
            and '■ボーダーレス■' in str(row.get('variation') or ''))


def numbered_product_official_required(exact):
    from build_hareruya_opportunities import number
    return bool(exact and exact.get('set') == 'lcc'
                and (number(exact.get('collector_number')) in BOX_TOPPER_NUMBERS
                     or 'boxtopper' in (exact.get('promo_types') or [])))


def numbered_product_descriptor(row):
    from build_hareruya_opportunities import name_key, number, without_names
    from hareruya_titles import title_names
    from print_treatments import hareruya_treatment
    if not numbered_product_source_scope(row) or row.get('set') != 'LCC' or row.get('language') != 'EN':
        return None
    if not str(row.get('productId') or '').isdigit():
        return None
    title = str(row.get('variation') or '')
    markers = without_names(title)
    if (re.findall(r'【(EN|JP)】', markers) != ['EN'] or re.findall(r'\[([^\]]+)\]', markers) != ['LCC']
            or markers.count('■ボーダーレス■') != 1):
        return None
    try:
        parsed = title_names(title, 'EN')['name']
    except ValueError:
        return None
    if name_key(parsed) != name_key(row.get('name')):
        return None
    finish = hareruya_treatment(title)
    if finish not in ('foil', 'nonfoil') or row.get('foil') is not (finish == 'foil'):
        return None
    nums = re.findall(r'\((\d+)\)', markers)
    if len(nums) != 1 or number(nums[0]) != number(row.get('collectorNumber')):
        return None
    rest = markers.replace('【EN】', '').replace('【Foil】', '').replace('[LCC]', '').replace('■ボーダーレス■', '')
    rest = re.sub(r'\(\d+\)', '', rest)
    if (markers.count('【Foil】') != (1 if finish == 'foil' else 0)
            or not re.fullmatch(r'[\s/]*(?:(?:土地|[白青黒赤緑金茶無分])[CRUMBLT]?)?[\s/]*', rest)):
        return None
    evidence = row.get('identityEvidence') or {}
    detail = urlparse(str(evidence.get('url') or ''))
    listing = urlparse(str(evidence.get('listingUrl') or ''))
    query = parse_qs(listing.query, keep_blank_values=True)
    if (evidence.get('title') != title or evidence.get('language') != 'EN' or evidence.get('kind') != 'officialListing'
            or detail.scheme != 'https' or detail.netloc != 'www.hareruyamtg.com' or detail.fragment
            or detail.path != f'/ja/purchase/detail/{row["productId"]}'
            or parse_qs(detail.query, keep_blank_values=True) != {'lang': ['EN']}
            or listing.scheme != 'https' or listing.netloc != 'www.hareruyamtg.com' or listing.fragment
            or listing.path != '/ja/purchase/search'
            or set(query) - {'cardset', 'language[]', 'purchaseFlg', 'sort', 'order', 'page'}
            or query.get('cardset') != ['347'] or query.get('language[]') != ['2'] or query.get('purchaseFlg') != ['1']
            or (query.get('sort'), query.get('order')) not in [(['price'], ['DESC']), (['default'], ['ASC'])]
            or len(query.get('page', [])) != 1 or not query['page'][0].isdigit() or int(query['page'][0]) < 1):
        return None
    return {'set': 'lcc', 'collectorNumber': number(row['collectorNumber']), 'nameKey': name_key(row['name']),
            'finish': finish, 'product': PRODUCT, 'sourceDirectory': '347'}


def numbered_product_resolution_key(row):
    d = numbered_product_descriptor(row)
    return '|'.join(('numberedBoxTopper', str(row.get('productId')), d['collectorNumber'], d['finish'], d['nameKey'])) if d else None


def unique_numbered_product_print(row, candidates):
    from build_hareruya_opportunities import number, card_name_keys
    d = numbered_product_descriptor(row)
    if not d or candidates is None:
        return None
    matches = {}
    for card in candidates:
        if (card.get('set') != 'lcc' or card.get('lang') != 'en' or number(card.get('collector_number')) != d['collectorNumber']
                or card.get('digital') is True or card.get('oversized') is True
                or (card.get('finishes') and d['finish'] not in card['finishes'])):
            continue
        sid = card.get('id')
        if not sid or (sid in matches and official_identity(matches[sid]) != official_identity(card)):
            return None
        matches[sid] = card
    if len(matches) != 1:
        return None
    exact = next(iter(matches.values()))
    if (d['nameKey'] not in card_name_keys(exact) or exact.get('set_name') != PRODUCT
            or exact.get('digital') is not False or exact.get('oversized') is not False
            or set(exact.get('finishes') or []) != {'foil', 'nonfoil'}
            or set(exact.get('promo_types') or []) != {'boxtopper'}
            or not {'inverted'} <= set(exact.get('frame_effects') or []) <= {'inverted', 'legendary'}
            or exact.get('frame') != '2015' or exact.get('border_color') != 'borderless'
            or exact.get('full_art') is not False or exact.get('textless') is not False
            or exact.get('layout') != 'normal' or not exact.get('type_line') or 'Token' in exact['type_line']
            or not exact.get('oracle_id') or not exact.get('illustration_id')):
        return None
    return exact


def ck_numbered_product_finish(card, exact):
    from build_hareruya_opportunities import number, name_key, card_name_keys
    if not numbered_product_official_required(exact) or type(card.get('foil')) is not bool:
        return None
    collector = number(exact.get('collector_number'))
    finish = 'foil' if card['foil'] else 'nonfoil'
    if (not card.get('sku') or card.get('scryfallId') != exact.get('id') or card.get('scryfallSet') != 'lcc'
            or number(card.get('collectorNumber')) != collector
            or card.get('edition') != CK_EDITION
            or card.get('variation') != collector.zfill(4) + ' - Borderless Box Topper'
            or name_key(card.get('name')) not in card_name_keys(exact)
            or name_key(card.get('ckName')) not in card_name_keys(exact)
            or finish not in (exact.get('finishes') or [])):
        return None
    return finish


def numbered_product_pair_evidence(row, card, exact, candidates=None):
    d = numbered_product_descriptor(row)
    selected = unique_numbered_product_print(row, candidates)
    if not d or not selected or not exact or official_identity(selected) != official_identity(exact) or ck_numbered_product_finish(card, exact) != d['finish']:
        return None
    return {'method': METHOD, 'scryfallId': exact['id'], 'set': exact['set'], 'collectorNumber': d['collectorNumber'],
            'finish': d['finish'], 'scope': d, 'hareruya': source_identity(row),
            'ck': {k: card.get(k) for k in CK_FIELDS}, 'official': official_identity(exact)}


def revalidate_numbered_product_evidence(evidence, exact, candidates=None, row=None, card=None):
    if not isinstance(evidence, dict):
        return False
    source = row if row is not None else evidence.get('hareruya')
    ck = card if card is not None else evidence.get('ck')
    return bool(isinstance(source, dict) and isinstance(ck, dict)
                and numbered_product_pair_evidence(source, ck, exact, candidates) == evidence)


def resolve_numbered_product(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now
    d = numbered_product_descriptor(row)
    if not d:
        return None, 'identityMismatch'
    entry = (resolutions or {}).get(numbered_product_resolution_key(row), {})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    exact = unique_numbered_product_print(row, entry.get('cards'))
    return ((exact['set'], d['collectorNumber'], d['finish']), '') if exact else (None, 'ambiguousPrint')


def numbered_ck_claim_index(cards, official):
    """Active new CK label families must retain all SID and original-number rivals."""
    from build_hareruya_opportunities import number
    from hareruya_promo_identity import ck_promo_has_set_suffix
    by_id = {c['id']: c for c in official if c and c.get('id')}
    targets = {sid: c for sid, c in by_id.items() if numbered_product_official_required(c)}
    for card in cards:
        exact = by_id.get(card.get('scryfallId'))
        if ck_promo_has_set_suffix(card, exact):
            targets[exact['id']] = exact
    physical = {}
    for sid, c in targets.items():
        physical.setdefault((c['set'], number(c['collector_number'])), {})[sid] = c
    return {'byId': targets, 'physical': physical}


def numbered_ck_conflicting_claims(card, index):
    from build_hareruya_opportunities import number
    from hareruya_promo_identity import ck_promo_evidence
    physical = (str(card.get('scryfallSet') or '').lower(), number(card.get('collectorNumber')))
    candidates = dict(index['physical'].get(physical, {}))
    exact = index['byId'].get(card.get('scryfallId'))
    if exact:
        candidates[exact['id']] = exact
    return [e for e in candidates.values()
            if not (ck_numbered_product_finish(card, e) if numbered_product_official_required(e) else ck_promo_evidence(card, e))]
