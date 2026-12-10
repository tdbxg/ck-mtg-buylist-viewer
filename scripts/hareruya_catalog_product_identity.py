"""Physical product identity from a retained, language-bound Hareruya directory.

These are product bindings, never global set-code aliases. In particular the
source label CMA in directory 112 means Commander's Arsenal (cm1), not cma.
No price, stock or capture time belongs to an identity proof.
"""
import copy
import re
from urllib.parse import parse_qs, urlparse

METHOD = 'explicitCatalogProductCompletePhysicalGroup'
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
EVIDENCE_FIELDS = ('title', 'language', 'kind', 'url', 'listingUrl')
CK_FIELDS = ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'variation', 'edition', 'foil')
OFFICIAL_FIELDS = ('id', 'name', 'set', 'set_name', 'collector_number', 'lang', 'finishes',
    'promo_types', 'digital', 'oversized', 'layout', 'type_line', 'frame', 'frame_effects',
    'border_color', 'full_art', 'textless', 'card_faces', 'printed_name', 'flavor_name',
    'oracle_id', 'illustration_id', 'watermark')
# Source label: (official set, official complete product name, directory, CK edition)
BINDINGS = {
    'CMA': ('cm1', "Commander's Arsenal", '112', "Commander's Arsenal"),
    'UBT': ('puma', 'Ultimate Box Topper', '209', 'Ultimate Box Topper'),
    'GRB': ('pd3', 'Premium Deck Series: Graveborn', '103', 'Premium Deck Series: Graveborn'),
    'FAL': ('pd2', 'Premium Deck Series: Fire and Lightning', '94', 'Premium Deck Series: Fire & Lightning'),
    'MED14': ('md1', 'Modern Event Deck 2014', '125', 'Modern Event Deck'),
    'CSP構築済み-ICE': ('cst', 'Coldsnap Theme Decks', '196', 'Coldsnap Theme Decks'),
    'CSP構築済み-ALL': ('cst', 'Coldsnap Theme Decks', '196', 'Coldsnap Theme Decks'),
    'ウギンの運命': ('ugin', "Ugin's Fate", '137', 'Promotional'),
    'Guruランド': ('pgru', 'Guru', '277', 'Promotional'),
    'Ponies: The Galloping': ('ptg', 'Ponies: The Galloping', '277', 'Promotional'),
    'Tarkir Dragonfury': ('ptkdf', 'Tarkir Dragonfury', '277', 'Promotional'),
}
GUILDS = {
    'GK1-UB': ('191', 'dimir'), 'GK1-UR': ('192', 'izzet'),
    'GK1-BG': ('194', 'golgari'), 'GK1-RW': ('186', 'boros'), 'GK1-GW': ('193', 'selesnya'),
    'GK2-WU': ('197', 'azorius'), 'GK2-WB': ('198', 'orzhov'),
    'GK2-BR': ('199', 'rakdos'), 'GK2-RG': ('200', 'gruul'), 'GK2-GU': ('201', 'simic'),
}
for label, (directory, _) in GUILDS.items():
    first = label.startswith('GK1')
    BINDINGS[label] = ('gk1' if first else 'gk2', 'GRN Guild Kit' if first else 'RNA Guild Kit',
        directory, 'Guilds of Ravnica: Guild Kits' if first else 'Ravnica Allegiance: Guild Kits')
TARGET_SETS = frozenset(v[0] for v in BINDINGS.values())
FOIL_ONLY = frozenset({'cm1', 'puma', 'pd2', 'pd3', 'ptg'})
NONFOIL_ONLY = frozenset({'md1', 'cst', 'ugin', 'pgru', 'ptkdf'})
PROMOTIONAL_VARIATIONS = {'ugin': "Ugin's Fate", 'pgru': 'Guru Land',
    'ptg': 'Ponies: The Galloping', 'ptkdf': 'Dragonfury Promo'}


def catalog_product_source_scope(row):
    return (row.get('rawSet') or row.get('set')) in BINDINGS


def catalog_product_official_required(exact):
    return bool(exact and exact.get('set') in TARGET_SETS)


def catalog_product_number(value, set_code=''):
    from build_hareruya_opportunities import number
    if str(set_code).lower() == 'puma':
        match = re.fullmatch(r'[Uu]([1-9]\d*)', str(value or '').strip())
        return 'u' + str(int(match[1])) if match else ''
    return number(value)


def source_identity(row):
    result = {k: copy.deepcopy(row.get(k)) for k in SOURCE_FIELDS}
    result['identityEvidence'] = {k: (row.get('identityEvidence') or {}).get(k) for k in EVIDENCE_FIELDS}
    return result


def official_identity(card):
    result = {k: copy.deepcopy(card.get(k)) for k in OFFICIAL_FIELDS}
    for key in ('promo_types', 'frame_effects', 'card_faces'):
        result[key] = result[key] or []
    return result


def catalog_product_descriptor(row):
    from build_hareruya_opportunities import name_key, number, without_names
    from hareruya_titles import title_names
    from print_treatments import hareruya_treatment
    binding = BINDINGS.get(row.get('set'))
    if not binding or row.get('language') != 'EN' or not str(row.get('productId') or '').isdigit():
        return None
    target, product, directory, _ = binding
    title = str(row.get('variation') or '')
    markers = without_names(title)
    if re.findall(r'【(EN|JP)】', markers) != ['EN'] or re.findall(r'\[([^\]]+)\]', markers) != [row['set']]:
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
    if (target in FOIL_ONLY and finish != 'foil') or (target in NONFOIL_ONLY and finish != 'nonfoil'):
        return None
    ev = row.get('identityEvidence') or {}
    detail, listing = (urlparse(str(ev.get(k) or '')) for k in ('url', 'listingUrl'))
    query = parse_qs(listing.query, keep_blank_values=True)
    if (ev.get('title') != title or ev.get('language') != 'EN' or ev.get('kind') != 'officialListing'
        or detail.scheme != 'https' or detail.netloc != 'www.hareruyamtg.com' or detail.fragment
        or detail.path != f'/ja/purchase/detail/{row["productId"]}'
        or parse_qs(detail.query, keep_blank_values=True) != {'lang': ['EN']}
        or listing.scheme != 'https' or listing.netloc != 'www.hareruyamtg.com' or listing.fragment
        or listing.path != '/ja/purchase/search'
        or set(query) - {'cardset', 'language[]', 'purchaseFlg', 'sort', 'order', 'page'}
        or query.get('cardset') != [directory] or query.get('language[]') != ['2']
        or query.get('purchaseFlg') != ['1']
        or (query.get('sort'), query.get('order')) not in [(['price'], ['DESC']), (['default'], ['ASC'])]
        or len(query.get('page', [])) != 1 or not query['page'][0].isdigit() or int(query['page'][0]) < 1):
        return None
    numbers = re.findall(r'\((\d+)\)', markers)
    if len(numbers) > 1:
        return None
    explicit = number(numbers[0]) if numbers else ''
    stored = str(row.get('collectorNumber') or '').strip()
    if stored and (not explicit or number(stored) != explicit):
        return None
    if target == 'puma' and (explicit or stored):
        return None
    remainder = markers.replace('【EN】', '').replace('[' + row['set'] + ']', '').replace('【Foil】', '')
    if title.count('【Foil】') != (1 if finish == 'foil' else 0):
        return None
    remainder = re.sub(r'\(\d+\)', '', remainder)
    if not re.fullmatch(r'[\s/]*(?:(?:土地|策略|[白青黒赤緑金茶無分])[CRUMBLT]?)?[\s/]*', remainder):
        return None
    return {'set': target, 'nameKey': name_key(row['name']), 'finish': finish,
        'collectorNumber': explicit, 'product': product, 'sourceLabel': row['set'], 'sourceDirectory': directory}


def catalog_product_resolution_key(row):
    desc = catalog_product_descriptor(row)
    return '|'.join(('catalogProduct', str(row.get('productId')), desc['sourceLabel'],
        desc['nameKey'], desc['finish'], desc['collectorNumber'])) if desc else None


def unique_catalog_product_print(row, candidates):
    from build_hareruya_opportunities import card_name_keys, number
    desc = catalog_product_descriptor(row)
    if not desc or candidates is None:
        return None
    same = {}
    for card in candidates:
        if card.get('set') != desc['set'] or card.get('lang') != 'en' or desc['nameKey'] not in card_name_keys(card):
            continue
        sid = card.get('id')
        if not sid or (sid in same and official_identity(same[sid]) != official_identity(card)):
            return None
        same[sid] = card
    # Count all compatible physical claims before frame/art/product validation;
    # an incomplete or differently illustrated rival must not disappear.
    matches = [c for c in same.values() if c.get('digital') is not True and c.get('oversized') is not True
        and (not c.get('finishes') or desc['finish'] in c['finishes'])
        and (not desc['collectorNumber'] or catalog_product_number(c.get('collector_number'), c['set']) == desc['collectorNumber'])]
    if len(matches) != 1:
        return None
    card = matches[0]
    code = card['set']
    # The caller supplies the complete target product set, not merely the
    # same-name subset. A different title/art claiming this exact number is
    # an ambiguity too, even when its name would otherwise be filtered out.
    number_group = {}
    collector = catalog_product_number(card.get('collector_number'), code)
    for rival in candidates:
        if (rival.get('set') != code or rival.get('lang') != 'en'
            or catalog_product_number(rival.get('collector_number'), code) != collector
            or rival.get('digital') is True or rival.get('oversized') is True
            or (rival.get('finishes') and desc['finish'] not in rival['finishes'])):
            continue
        sid = rival.get('id')
        if not sid or (sid in number_group and official_identity(number_group[sid]) != official_identity(rival)):
            return None
        number_group[sid] = rival
    if len(number_group) != 1 or card.get('id') not in number_group:
        return None
    if (card.get('digital') is not False or card.get('oversized') is not False
        or card.get('set_name') != desc['product'] or not catalog_product_number(card.get('collector_number'), code)
        or desc['finish'] not in (card.get('finishes') or [])
        or card.get('layout') not in (('normal', 'transform') if code == 'ptg' else ('normal',))
        or not isinstance(card.get('type_line'), str) or not card['type_line'] or 'Token' in card['type_line']
        or not card.get('oracle_id') or card.get('full_art') is not False or card.get('textless') is not False):
        return None
    if card['layout'] == 'transform':
        faces = card.get('card_faces') or []
        if len(faces) != 2 or any(not f.get('name') or not f.get('illustration_id') for f in faces):
            return None
    elif not card.get('illustration_id'):
        return None
    expected_frame = '1997' if code == 'pgru' else '2003' if code in {'cm1', 'pd2', 'pd3', 'md1', 'cst'} else '2015'
    expected_promos = {'puma': {'boxtopper'}, 'ugin': {'setpromo'}, 'pgru': {'instore'}, 'ptkdf': {'instore'}}.get(code, set())
    effects = set(card.get('frame_effects') or [])
    if (card.get('frame') != expected_frame or set(card.get('promo_types') or []) != expected_promos
        or card.get('border_color') != ('silver' if code == 'ptg' else 'black')):
        return None
    if code == 'puma':
        if not {'extendedart'} <= effects <= {'extendedart', 'legendary'}:
            return None
    elif code in {'gk1', 'gk2'}:
        if not effects <= {'legendary'} or card.get('watermark') not in (None, GUILDS[desc['sourceLabel']][1]):
            return None
    elif code == 'ptg':
        if effects != ({'legendary', 'waxingandwaningmoondfc'} if card['layout'] == 'transform' else {'legendary'}):
            return None
    elif effects:
        return None
    if code in FOIL_ONLY and card.get('finishes') != ['foil']:
        return None
    if code in NONFOIL_ONLY and card.get('finishes') != ['nonfoil']:
        return None
    if code in {'gk1', 'gk2'} and card.get('finishes') != [desc['finish']]:
        return None
    return card


def ck_catalog_product_matches(card, exact, finish=None):
    from build_hareruya_opportunities import name_key, card_name_keys, number
    if not card or not catalog_product_official_required(exact) or not card.get('sku') or not isinstance(card.get('variation'), str):
        return False
    code = exact['set']
    binding = next(v for v in BINDINGS.values() if v[0] == code)
    if (card.get('scryfallId') != exact.get('id') or card.get('scryfallSet') != code
        or not catalog_product_number(card.get('collectorNumber'), code)
        or catalog_product_number(card.get('collectorNumber'), code) != catalog_product_number(exact.get('collector_number'), code)
        or name_key(card.get('name')) not in card_name_keys(exact) or name_key(card.get('ckName')) not in card_name_keys(exact)
        or card.get('edition') != binding[3]):
        return False
    variation = str(card.get('variation') or '')
    if code in PROMOTIONAL_VARIATIONS:
        if variation != PROMOTIONAL_VARIATIONS[code]:
            return False
        treatment = 'foil' if code == 'ptg' else 'nonfoil'
    elif code in {'pd2', 'pd3'}:
        if variation:
            return False
        treatment = 'foil'
    elif code == 'cst':
        # Basic-land CK art letters accompany the exact, independently checked
        # printed collector number; they cannot select an unnumbered rival.
        if variation and not re.fullmatch(re.escape(str(exact['collector_number'])) + r' [ABC]', variation):
            return False
        treatment = 'nonfoil'
    else:
        treatment = 'foil' if variation == 'Foil' else 'nonfoil' if variation == '' else None
    return bool(treatment and card.get('foil') is (treatment == 'foil')
        and treatment in (exact.get('finishes') or []) and (finish is None or finish == treatment))


def ck_catalog_product_finish(card, exact):
    for finish in ('foil', 'nonfoil'):
        if ck_catalog_product_matches(card, exact, finish):
            return finish
    return None


def catalog_product_physical_index(official):
    from build_hareruya_opportunities import number
    result = {}
    for exact in official:
        if catalog_product_official_required(exact):
            key = (exact['set'], catalog_product_number(exact.get('collector_number'), exact['set']))
            result.setdefault(key, {})[exact['id']] = exact
    return result


def catalog_product_conflicting_claims(card, index):
    from build_hareruya_opportunities import number
    code = str(card.get('scryfallSet') or '').lower()
    key = (code, catalog_product_number(card.get('collectorNumber'), code))
    return [exact for exact in index.get(key, {}).values() if not ck_catalog_product_matches(card, exact)]


def catalog_product_pair_evidence(row, card, exact, candidates=None):
    unique = unique_catalog_product_print(row, candidates)
    desc = catalog_product_descriptor(row)
    if not unique or not exact or official_identity(unique) != official_identity(exact) or not ck_catalog_product_matches(card, exact, desc['finish']):
        return None
    return {'method': METHOD, 'scryfallId': exact['id'], 'set': exact['set'],
        'collectorNumber': catalog_product_number(exact['collector_number'], exact['set']), 'finish': desc['finish'], 'scope': desc,
        'hareruya': source_identity(row), 'ck': {k: card.get(k) for k in CK_FIELDS}, 'official': official_identity(exact)}


def revalidate_catalog_product_evidence(evidence, exact, candidates=None, row=None, card=None):
    if not isinstance(evidence, dict):
        return False
    source = row if row is not None else evidence.get('hareruya')
    ck = card if card is not None else evidence.get('ck')
    if not isinstance(source, dict) or not isinstance(ck, dict):
        return False
    return catalog_product_pair_evidence(source, ck, exact, candidates) == evidence


def resolve_catalog_product(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now
    desc = catalog_product_descriptor(row)
    if not desc:
        return None, 'setUnknown'
    entry = (resolutions or {}).get(catalog_product_resolution_key(row), {})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    exact = unique_catalog_product_print(row, entry.get('cards'))
    if not exact:
        return None, 'ambiguousPrint'
    return (exact['set'], catalog_product_number(exact['collector_number'], exact['set']), desc['finish']), ''
