"""Exact event products from current shop, complete official groups and CK claims.

Event labels are product evidence, never general set aliases. A saved proof is
not an independent catalogue: callers must supply newly built complete groups.
Prices, stock and acquisition times are intentionally absent from this module.
"""
import copy
import re
from collections import defaultdict
from urllib.parse import parse_qs, urlsplit

METHOD = 'explicitEventProductCompleteOfficialAndCKGroups'
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
EVIDENCE_FIELDS = ('title', 'language', 'kind', 'url', 'listingUrl')
CK_FIELDS = ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'variation', 'edition', 'foil')
OFFICIAL_FIELDS = ('id', 'name', 'set', 'set_name', 'collector_number', 'lang', 'finishes', 'promo_types',
                   'digital', 'oversized', 'card_faces', 'printed_name', 'flavor_name', 'layout', 'type_line',
                   'oracle_id', 'illustration_id', 'frame', 'frame_effects', 'border_color', 'full_art', 'textless')
LIST_FIELDS = frozenset({'finishes', 'promo_types', 'card_faces', 'frame_effects'})
EVENT_LABELS = {'FNM': 'fnm', 'GPプロモ': 'grandPrix', 'WMCQプロモ': 'wmcq',
                'ジャッジ褒賞': 'judge', 'プロモパック': 'baseSetPromoPack'}
CK_MARKERS = {'fnm': {'FNM Foil'}, 'judge': {'Judge Foil'},
              'grandPrix': {'GP Foil', 'Grand Prix Foil'}, 'wmcq': {'WMCQ Foil', 'WMC Qualifier'},
              'baseSetPromoPack': {'Promo Pack'}}
# Public category IDs retained in the c41 capture; titles independently bind
# the event and exact base edition. These IDs alone never choose a print.
PROMOPACK_DIRECTORIES = {'THB': '221', 'SNC': '295', 'EOE': '401', 'LCI': '346', 'BRO': '310',
    'ZNR': '243', 'MID': '272', 'DMU': '303', 'STX': '259', 'TDM': '394', 'NEO': '292', 'ONE': '323',
    'WOE': '338', 'BLB': '376', 'IKO': '233', 'OTJ': '361', 'DFT': '389', 'ELD': '219', 'MOM': '327',
    'MKM': '353', 'M21': '239', 'AFR': '269', 'KHM': '251', 'DSK': '380', 'ECL': '414'}
GOLD_DIRECTORIES = {'WC97': '284', 'WC98': '285', 'WC99': '286', 'WC00': '287',
                    'WC01': '288', 'WC02': '289', 'WC03': '290', 'WC04': '291'}


def event_number(value):
    value = str(value or '').casefold().replace('★', '*')
    if not re.fullmatch(r'[a-z]*\d+[a-z*]*', value):
        return ''
    return re.sub(r'(?<!\d)0+(?=\d)', '', value)


def source_identity(row):
    out = {key: copy.deepcopy(row.get(key)) for key in SOURCE_FIELDS}
    out['identityEvidence'] = {key: (row.get('identityEvidence') or {}).get(key) for key in EVIDENCE_FIELDS}
    return out


def official_identity(exact):
    return {key: copy.deepcopy((exact.get(key) or []) if key in LIST_FIELDS else exact.get(key))
            for key in OFFICIAL_FIELDS}


def event_source_required(row):
    title, code = str(row.get('variation') or ''), str(row.get('set') or '')
    return bool(code == 'ジャッジ褒賞' or code in GOLD_DIRECTORIES
                or any(f'({label})' in title for label in EVENT_LABELS))


def _directory_bound(row, category):
    e = row.get('identityEvidence') or {}
    if (not isinstance(e, dict) or e.get('title') != row.get('variation') or e.get('language') != 'EN'
            or e.get('kind') != 'officialListing'):
        return False
    detail = urlsplit(str(e.get('url') or ''))
    if (detail.scheme != 'https' or detail.netloc != 'www.hareruyamtg.com'
            or detail.path != f"/ja/purchase/detail/{row.get('productId')}"
            or detail.fragment or parse_qs(detail.query) != {'lang': ['EN']}):
        return False
    listing = urlsplit(str(e.get('listingUrl') or ''))
    query = parse_qs(listing.query, keep_blank_values=True)
    if (listing.scheme != 'https' or listing.netloc != 'www.hareruyamtg.com'
            or listing.path != '/ja/purchase/search' or listing.fragment
            or query.get('cardset') != [category] or query.get('language[]') != ['2']
            or query.get('purchaseFlg') != ['1']):
        return False
    # No extra narrowing filter may masquerade as the retained public scope.
    return (set(query) <= {'cardset', 'language[]', 'purchaseFlg', 'sort', 'order', 'page', 'foilFlg[]'}
            and all(len(values) == 1 for values in query.values())
            and query.get('sort', ['price'])[0] in {'price', 'default'}
            and query.get('order', ['DESC'])[0] in {'DESC', 'ASC'}
            and re.fullmatch(r'[1-9]\d*', query.get('page', ['1'])[0]) is not None
            and query.get('foilFlg[]', ['1']) == ['1']
            and ('foilFlg[]' not in query or row.get('foil') is True))


def event_descriptor(row):
    from hareruya_titles import title_names
    from build_hareruya_opportunities import name_key
    title, code = str(row.get('variation') or ''), str(row.get('set') or '')
    if row.get('language') != 'EN' or type(row.get('foil')) is not bool or not row.get('productId'):
        return None
    tags = re.findall(r'【([^】]+)】', title)
    gold = code in GOLD_DIRECTORIES
    if tags != (['EN', '金枠'] if gold else ['EN', 'Foil'] if row['foil'] else ['EN']):
        return None
    if gold and row['foil']:
        return None
    try:
        parsed = title_names(title, 'EN')['name']
    except ValueError:
        return None
    if name_key(row.get('name')) != name_key(parsed) or re.findall(r'\[([^\]]+)\]', title) != [code]:
        return None
    markers = re.sub(r'《[^》]*》(?:/《[^》]*》)*', '', title)
    labels = [label for label in EVENT_LABELS if f'({label})' in markers]
    if gold:
        if labels:
            return None
        family, category = 'worldChampionshipGold', GOLD_DIRECTORIES[code]
    elif code == 'ジャッジ褒賞':
        if labels not in ([], ['ジャッジ褒賞']):
            return None
        family, category = 'judge', '277'
    elif len(labels) == 1:
        family, category = EVENT_LABELS[labels[0]], '277'
    else:
        return None
    if family == 'baseSetPromoPack':
        m = re.fullmatch(r'([A-Z0-9]{2,5})-P', code)
        if not m or m[1] not in PROMOPACK_DIRECTORIES:
            return None
        category = PROMOPACK_DIRECTORIES[m[1]]
    elif not gold and not (code in {'流星マーク', 'DCIマーク', 'ジャッジ褒賞', '旧枠プロモ'}
                           or re.fullmatch(r'[A-Z0-9]{2,5}-P', code)):
        return None
    if not _directory_bound(row, category):
        return None
    rest = markers
    for tag in tags:
        if rest.count(f'【{tag}】') != 1:
            return None
        rest = rest.replace(f'【{tag}】', '')
    for label in labels:
        if rest.count(f'({label})') != 1:
            return None
        rest = rest.replace(f'({label})', '')
    styles = re.findall(r'■([^■]+)■', rest)
    if len(set(styles)) != len(styles) or set(styles) - {'旧枠', '新枠', 'ボーダーレス', 'ショーケース', 'フルアート', 'テキストレス'}:
        return None
    rest = re.sub(r'■[^■]+■', '', rest)
    numbers = re.findall(r'\((\d+[A-Za-z★*]*)\)', rest)
    if len(numbers) > 1:
        return None
    stored = event_number(row.get('collectorNumber'))
    if numbers:
        if not stored or event_number(numbers[0]) != stored:
            return None
        rest = rest.replace(f'({numbers[0]})', '')
    elif row.get('collectorNumber') not in (None, ''):
        return None
    if family == 'baseSetPromoPack' and not numbers:
        return None
    rest = rest.replace(f'[{code}]', '').strip()
    result = {'family': family, 'nameKey': name_key(parsed), 'finish': 'foil' if row['foil'] else 'nonfoil',
              'sourceSet': code, 'directory': category, 'collectorNumber': stored, 'styles': styles}
    if gold:
        m = re.fullmatch(r'(?:[白青黒赤緑金茶無]|土地)\s+([A-Za-zÀ-ž .\'-]+?)(\(SB\))?', rest)
        if not m or numbers or styles:
            return None
        result.update(player=m[1], sideboard=bool(m[2]), set=code.lower())
    elif not re.fullmatch(r'\s*(?:(?:[白青黒赤緑金茶無分]|土地)[CURM]?)?\s*', rest):
        return None
    if family == 'baseSetPromoPack':
        result['set'] = code[:-2].lower()
    return result


def event_official_families(exact):
    if not exact:
        return set()
    promo, code, label = set(exact.get('promo_types') or []), str(exact.get('set') or ''), str(exact.get('set_name') or '')
    families = set()
    if 'fnm' in promo and re.fullmatch(r'Friday Night Magic \d{4}', label):
        families.add('fnm')
    if 'judgegift' in promo and re.fullmatch(r'Judge Gift Cards \d{4}', label):
        families.add('judge')
    if code == 'pgpx' and label == 'Grand Prix Promos':
        families.add('grandPrix')
    if code == 'wmc' and label == 'World Magic Cup Qualifiers':
        families.add('wmcq')
    if 'promopack' in promo and code.upper() in PROMOPACK_DIRECTORIES:
        families.add('baseSetPromoPack')
    if code.upper() in GOLD_DIRECTORIES and exact.get('border_color') == 'gold' and re.fullmatch(r'World Championship Decks \d{4}', label):
        families.add('worldChampionshipGold')
    return families


def event_official_required(exact):
    return bool(event_official_families(exact))


def event_group_member(row, exact):
    """Broad family/name/finish selection; unknown extra features stay rivals."""
    from build_hareruya_opportunities import card_name_keys
    desc = event_descriptor(row)
    return bool(desc and exact and exact.get('lang') == 'en' and exact.get('digital') is not True
                and exact.get('oversized') is not True and desc['finish'] in (exact.get('finishes') or [])
                and desc['family'] in event_official_families(exact)
                and desc['nameKey'] in card_name_keys(exact)
                and (not desc.get('set') or exact.get('set') == desc['set'])
                and (not desc.get('collectorNumber') or event_number(exact.get('collector_number')) == desc['collectorNumber']))


def _official_matches(row, exact):
    from build_hareruya_opportunities import names_match_print
    desc = event_descriptor(row)
    if (not desc or not event_group_member(row, exact) or not names_match_print(row, exact)
            or exact.get('digital') is not False or exact.get('oversized') is not False):
        return False
    allowed = {'fnm': {'tourney', 'fnm'}, 'judge': {'judgegift'}, 'grandPrix': {'tourney'},
               'wmcq': {'tourney'}, 'baseSetPromoPack': {'promopack'}, 'worldChampionshipGold': set()}[desc['family']]
    if (not isinstance(exact.get('finishes'), list) or not isinstance(exact.get('promo_types', []), list)
            or set(exact.get('promo_types') or []) != allowed
            or desc['family'] not in {'baseSetPromoPack', 'worldChampionshipGold'} and exact['finishes'] != ['foil']
            or desc['family'] == 'worldChampionshipGold' and exact['finishes'] != ['nonfoil']):
        return False
    styles = {'旧枠': exact.get('frame') in ('1993', '1997'), '新枠': exact.get('frame') in ('2003', '2015'), 'ボーダーレス': exact.get('border_color') == 'borderless',
              'ショーケース': 'showcase' in (exact.get('frame_effects') or []),
              'フルアート': exact.get('full_art') is True, 'テキストレス': exact.get('textless') is True}
    return all(styles[s] for s in desc['styles'])


def unique_event_print(row, group):
    if not isinstance(group, dict) or group.get('complete') is not True:
        return None
    cards = group.get('cards')
    if not isinstance(cards, list) or len(cards) != 1:
        return None
    exact = cards[0]
    if group.get('numberIds') != [exact.get('id')] or not exact.get('id') or not _official_matches(row, exact):
        return None
    return exact


def event_resolution_key(row):
    desc = event_descriptor(row)
    return ('event|' + desc['family'] + '|' + desc['finish'] + '|' + desc['nameKey'] + '|' + row['variation']) if desc else None


def resolve_event_product(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now
    desc = event_descriptor(row)
    if not desc:
        return None, 'identityMismatch'
    group = (resolutions or {}).get(event_resolution_key(row), {})
    if not fresh(group.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    exact = unique_event_print(row, group)
    return ((exact['set'], event_number(exact['collector_number']), desc['finish']), '') if exact else (None, 'ambiguousPrint')


def ck_event_finish(card, exact):
    from build_hareruya_opportunities import card_name_keys, name_key, NON_ENGLISH
    families = event_official_families(exact)
    if (len(families) != 1 or exact.get('lang') != 'en' or exact.get('digital') is not False
            or exact.get('oversized') is not False or type(card.get('foil')) is not bool
            or not card.get('sku') or card.get('scryfallId') != exact.get('id')
            or str(card.get('scryfallSet') or '').lower() != exact.get('set')
            or not event_number(exact.get('collector_number'))
            or event_number(card.get('collectorNumber')) != event_number(exact['collector_number'])
            or name_key(card.get('name')) not in card_name_keys(exact)
            or name_key(card.get('ckName')) not in card_name_keys(exact)
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))):
        return None
    family = next(iter(families)); finish = 'foil' if card['foil'] else 'nonfoil'
    if finish not in (exact.get('finishes') or []):
        return None
    if family == 'worldChampionshipGold':
        match = re.fullmatch(r'(.+?) (\d{4}) \(([A-Za-zÀ-ž .\'-]+?)( - Sideboard)?\) - Not Tournament Legal', str(card.get('variation') or ''))
        if (finish != 'nonfoil' or card.get('edition') != 'World Championships' or not match
                or exact.get('set_name') != 'World Championship Decks ' + match[2]):
            return None
    elif (card.get('edition') != ('Promo Pack' if family == 'baseSetPromoPack' else 'Promotional')
          or card.get('variation') not in CK_MARKERS[family]
          or family != 'baseSetPromoPack' and finish != 'foil'):
        return None
    return finish


def event_claims_match(row, card, exact, claims):
    """All same-SID OR raw set/number CK claims must be resolved first."""
    desc = event_descriptor(row)
    if not desc or not isinstance(claims, list) or not claims:
        return False
    physical = (exact['set'], event_number(exact['collector_number']))
    if len({c.get('sku') for c in claims}) != len(claims) or any(not c.get('sku') for c in claims):
        return False
    selected = []
    for c in claims:
        raw_key = (str(c.get('scryfallSet') or '').lower(), event_number(c.get('collectorNumber')))
        if c.get('scryfallId') != exact['id'] and raw_key != physical:
            return False
        finish = ck_event_finish(c, exact)
        if finish is None:
            return False
        if finish == desc['finish']:
            selected.append(c)
    if len(selected) != 1 or {k: selected[0].get(k) for k in CK_FIELDS} != {k: card.get(k) for k in CK_FIELDS}:
        return False
    if desc['family'] == 'worldChampionshipGold':
        match = re.fullmatch(r'(.+?) (\d{4}) \(([A-Za-zÀ-ž .\'-]+?)( - Sideboard)?\) - Not Tournament Legal', card['variation'])
        return bool(match and match[3].casefold() == desc['player'].casefold() and bool(match[4]) == desc['sideboard'])
    return True


class EventCatalog:
    """Accumulate one exhaustive official scan; no source row selects records.

    The numeric index deliberately includes every physical English printing,
    including differently named or differently marked rival records. Call
    ``finish`` only after the full input iterator has completed successfully.
    The shared object is runtime-only; ``group`` returns a JSON-safe summary.
    """
    def __init__(self):
        self.complete = False
        self.names = defaultdict(list)
        self.numbers = defaultdict(list)

    def add(self, exact):
        from build_hareruya_opportunities import card_name_keys
        if self.complete:
            raise ValueError('event catalogue already closed')
        if exact.get('lang') != 'en' or exact.get('digital') is True or exact.get('oversized') is True:
            return
        if not exact.get('id') or not exact.get('set') or not exact.get('collector_number'):
            if event_official_required(exact):
                raise ValueError('incomplete physical event catalogue record')
            return
        self.numbers[(exact['set'], event_number(exact['collector_number']))].append(exact['id'])
        families = event_official_families(exact)
        if not families:
            return
        projected = official_identity(exact)
        for family in families:
            for name in card_name_keys(exact):
                for finish in exact.get('finishes') or []:
                    self.names[(family, name, finish)].append(projected)

    def finish(self):
        self.complete = True
        return self

    def group(self, row, checked_at=None):
        desc = event_descriptor(row)
        cards = ([c for c in self.names[(desc['family'], desc['nameKey'], desc['finish'])]
                  if event_group_member(row, c)] if desc and self.complete else [])
        ids = (list(self.numbers[(cards[0]['set'], event_number(cards[0]['collector_number']))])
               if len(cards) == 1 else [])
        return {'complete': self.complete, 'cards': copy.deepcopy(cards), 'numberIds': ids,
                'checkedAt': checked_at}


def event_ck_index(cards):
    """Keep all raw CK claims, including unknown finishes and known other SIDs."""
    by_sid, by_number = defaultdict(list), defaultdict(list)
    for card in cards:
        by_sid[card.get('scryfallId')].append(card)
        by_number[(str(card.get('scryfallSet') or '').lower(), event_number(card.get('collectorNumber')))].append(card)
    return by_sid, by_number


def event_ck_claims(exact, index):
    by_sid, by_number = index
    seen, claims = set(), []
    for card in by_sid.get(exact.get('id'), []) + by_number.get((exact.get('set'), event_number(exact.get('collector_number'))), []):
        # Deduplicate the same object from both indexes, never repeated SKU rows.
        if id(card) not in seen:
            seen.add(id(card)); claims.append(card)
    return claims


def event_physical_index(records):
    index = defaultdict(list)
    for exact in records:
        if event_official_required(exact):
            index[(exact['set'], event_number(exact['collector_number']))].append(exact)
    return index


def event_conflicting_claims(card, index):
    key = str(card.get('scryfallSet') or '').lower(), event_number(card.get('collectorNumber'))
    return [exact for exact in index.get(key, []) if ck_event_finish(card, exact) is None]


def event_pair_evidence(row, card, exact, group=None, claims=None):
    unique = unique_event_print(row, group)
    if (not unique or not exact or official_identity(unique) != official_identity(exact)
            or not event_claims_match(row, card, exact, claims)):
        return None
    desc = event_descriptor(row)
    return {'method': METHOD, 'scryfallId': exact['id'], 'set': exact['set'],
            'collectorNumber': event_number(exact['collector_number']), 'finish': desc['finish'],
            'scope': desc, 'hareruya': source_identity(row), 'ck': {k: card.get(k) for k in CK_FIELDS},
            'official': official_identity(exact)}


def revalidate_event_evidence(evidence, exact, group=None, claims=None, row=None, card=None):
    if not isinstance(evidence, dict):
        return False
    # Independent current rows are mandatory; a saved source projection cannot
    # attest to itself even when the current official print still exists.
    current_row, current_card = row, card
    if not isinstance(current_row, dict) or not isinstance(current_card, dict):
        return False
    return event_pair_evidence(current_row, current_card, exact, group, claims) == evidence
