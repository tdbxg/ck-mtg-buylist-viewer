"""Explicit shop categories that identify a separate physical MTG edition.

Candidates must come from a complete, independently loaded official name/set
group. This module never aliases an oracle identity or rewrites shop quotes.
"""
import copy
import re
from collections import defaultdict

METHOD = 'explicitSourceCategoryAndUniqueOfficialPhysicalPrint'
PW_CATEGORY = 'PWシンボル付き再版'
PLAYTEST_CATEGORY = 'Mystery Booster Playtest Cards'
CATEGORIES = frozenset({PW_CATEGORY, PLAYTEST_CATEGORY, 'CE', 'IE', 'DBL-MID', 'DBL-VOW'})
TARGET_SETS = frozenset({'plst', 'ced', 'cei', 'dbl', 'cmb1', 'cmb2'})
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
CK_FIELDS = ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName',
             'variation', 'edition', 'foil')
OFFICIAL_FIELDS = ('id', 'name', 'lang', 'set', 'collector_number', 'finishes', 'promo_types',
                   'oversized', 'digital', 'card_faces', 'printed_name', 'flavor_name',
                   'layout', 'type_line', 'frame', 'frame_effects', 'border_color',
                   'full_art', 'textless', 'attraction_lights', 'secretLairAliasEvidence')
OFFICIAL_FIELDS += ('categoryOriginalSetName',)
LIST_FIELDS = frozenset({'finishes', 'promo_types', 'card_faces', 'frame_effects', 'attraction_lights'})
STYLE_MARKERS = ('■旧枠■', '■ボーダーレス■', '■ショーケース■', '■フルアート■', '■テキストレス■')


def build_category_set_names(cards):
    """Derive literal set names from a complete independent official catalog."""
    names = defaultdict(set)
    for card in cards:
        if card.get('set') and card.get('set_name'):
            names[str(card['set']).lower()].add(str(card['set_name']))
    return {code: next(iter(values)) for code, values in names.items() if len(values) == 1}


def with_category_set_name(card, names):
    """Bind a List print's original set prefix to the independent set name."""
    result = dict(card)
    result.pop('categoryOriginalSetName', None)
    if card.get('set') == 'plst':
        collector = category_number(card.get('collector_number'), 'plst')
        original = names.get(collector.split('-', 1)[0]) if collector else None
        if original:
            result['categoryOriginalSetName'] = original
    return result


def category_number(value, set_code=''):
    """Preserve a PLST original-set prefix; ordinary numbering stays unchanged."""
    from build_hareruya_opportunities import number
    value = str(value or '').strip()
    if str(set_code).lower() == 'plst':
        match = re.fullmatch(r'([A-Za-z0-9]{2,5})-(\d+[A-Za-z★*]*)', value)
        return match[1].lower() + '-' + number(match[2]) if match else ''
    return number(value)


def category_descriptor(row):
    """Retain the complete source title and require an explicit category."""
    from build_hareruya_opportunities import without_names, number, name_key
    from print_treatments import hareruya_treatment
    code = row.get('set')
    title = str(row.get('variation') or '')
    markers = without_names(title)
    if (code not in CATEGORIES or row.get('language') != 'EN' or not row.get('productId')
            or not row.get('name') or type(row.get('foil')) is not bool
            or re.findall(r'【(EN|JP)】', markers) != ['EN']
            or re.findall(r'\[([^\]]+)\]', markers) != [code]):
        return None
    finish = hareruya_treatment(title)
    if finish not in ('nonfoil', 'foil') or row['foil'] is not (finish == 'foil'):
        return None
    desc = {'sourceCategory': code, 'finish': finish}
    remaining = markers.replace('[' + code + ']', '').replace('【EN】', '').replace('【Foil】', '')
    explicit = re.findall(r'\((\d+[A-Za-z★*]*)\)', markers)
    if len(explicit) > 1:
        return None
    stored = str(row.get('collectorNumber') or '').strip()
    if code == PW_CATEGORY:
        embedded = re.findall(r'\(([A-Z0-9]{2,5})(?:-(\d+[A-Za-z★*]*))?\)', markers)
        if len(embedded) != 1:
            return None
        prefix, collector = embedded[0]
        if stored and (not collector or category_number(stored, 'plst') !=
                       category_number(prefix + '-' + collector, 'plst')):
            return None
        desc.update(set='plst', originalSet=prefix, originalCollector=number(collector) if collector else '')
        remaining = re.sub(r'\(([A-Z0-9]{2,5})(?:-(\d+[A-Za-z★*]*))?\)', '', remaining)
    elif code == PLAYTEST_CATEGORY:
        flags = [m for m in ('■エンブレムあり■', '■エンブレムなし■') if m in markers]
        if len(flags) != 1 or markers.count(flags[0]) != 1 or finish != 'nonfoil':
            return None
        # Explicit numbers are respected. In particular MB2 source numbers
        # 287/322/369 cannot become different official numbers 523/558/608.
        if not str(row['name']).endswith('(Play Test Card)'):
            return None
        desc.update(set='cmb1' if flags[0] == '■エンブレムあり■' else 'cmb2',
                    playtestSymbol=flags[0], collectorNumber=number(explicit[0]) if explicit else '')
        remaining = remaining.replace(flags[0], '')
    else:
        desc['set'] = {'CE': 'ced', 'IE': 'cei', 'DBL-MID': 'dbl', 'DBL-VOW': 'dbl'}[code]
        if finish != 'nonfoil':
            return None
        desc['collectorNumber'] = number(explicit[0]) if explicit else ''
        if code.startswith('DBL-'):
            if not explicit or not re.fullmatch(r'\d+', explicit[0]):
                return None
            value = int(explicit[0])
            if not ((code == 'DBL-MID' and 1 <= value <= 267)
                    or (code == 'DBL-VOW' and 268 <= value <= 534)):
                return None
    if code != PW_CATEGORY:
        if stored and (not explicit or number(stored) != number(explicit[0])):
            return None
        remaining = re.sub(r'\((\d+[A-Za-z★*]*)\)', '', remaining)
    for marker in STYLE_MARKERS:
        if remaining.count(marker) > 1:
            return None
        remaining = remaining.replace(marker, '')
    # Only the display colour/rarity and separators between verified names
    # may remain. Unknown promo, frame, process or edition labels fail closed.
    if not re.fullmatch(r'[\s/]*(?:(?:土地|策略|[白青黒赤緑金茶無分])[CRUMBLT]?)?[\s/]*', remaining):
        return None
    desc['nameKey'] = name_key(category_name_row(row)['name'])
    return desc


def category_name_row(row):
    """Remove the one proven product-type suffix, never arbitrary name text."""
    if row.get('set') == PLAYTEST_CATEGORY:
        return {**row, 'name': re.sub(r'\(Play Test Card\)$', '', str(row.get('name') or '')),
                'variation': str(row.get('variation') or '').replace('(Play Test Card)', '')}
    return row


def category_resolution_key(row):
    desc = category_descriptor(row)
    if not desc:
        return None
    # Full original title distinguishes styles and PW symbol variants.
    return '|'.join(('category', desc['sourceCategory'], desc['set'], desc['finish'],
                     desc['nameKey'], str(row.get('variation') or '')))


def category_matches(row, exact):
    from build_hareruya_opportunities import names_match_print
    from print_treatments import official_treatment_supported
    desc = category_descriptor(row)
    if (not desc or not exact or not exact.get('id') or exact.get('set') != desc['set']
            or exact.get('lang') != 'en' or exact.get('oversized') or exact.get('digital')
            or not names_match_print(category_name_row(row), exact)
            or not official_treatment_supported(exact, desc['finish'])):
        return False
    promo = set(exact.get('promo_types') or [])
    if desc['set'] == 'plst':
        allowed = {'brawldeck', 'ripplefoil'} if desc['finish'] == 'nonfoil' else set()
        if promo - allowed:
            return False
        collector = category_number(exact.get('collector_number'), 'plst')
        if not collector or collector.split('-', 1)[0] != desc['originalSet'].lower():
            return False
        if desc['originalCollector'] and collector.split('-', 1)[1] != desc['originalCollector']:
            return False
    else:
        expected = desc.get('collectorNumber')
        collector = category_number(exact.get('collector_number'), exact['set'])
        if not collector or (expected and collector != expected):
            return False
        if desc['set'] in ('cmb1', 'cmb2'):
            if promo != {'playtest'}:
                return False
        elif promo:
            return False
    title = row['variation']
    return not any((
        '■旧枠■' in title and exact.get('frame') not in ('1993', '1997'),
        '■ボーダーレス■' in title and exact.get('border_color') != 'borderless',
        '■ショーケース■' in title and 'showcase' not in (exact.get('frame_effects') or []),
        '■フルアート■' in title and exact.get('full_art') is not True,
        '■テキストレス■' in title and exact.get('textless') is not True,
    ))


def unique_category_print(row, candidates):
    """Call only with a complete independent target-set/name candidate group."""
    if candidates is None:
        return None
    matches = {c.get('id'): c for c in candidates if category_matches(row, c)}
    return next(iter(matches.values())) if len(matches) == 1 else None


def resolve_hareruya_category(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now
    desc = category_descriptor(row)
    if not desc:
        return None, 'identityMismatch'
    entry = (resolutions or {}).get(category_resolution_key(row), {})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    matches = {c.get('id'): c for c in entry.get('cards', []) if category_matches(row, c)}
    if len(matches) != 1:
        return None, 'ambiguousPrint' if matches else 'identityMismatch'
    exact = next(iter(matches.values()))
    return (exact['set'], category_number(exact['collector_number'], exact['set']), desc['finish']), ''


def ck_category_finish(card, exact):
    """Corroborate a real CK product against this same physical category."""
    from build_hareruya_opportunities import name_key, card_name_keys, NON_ENGLISH
    from print_treatments import ck_treatment, ck_print_number_conflict, official_treatment_supported
    if (not exact or exact.get('set') not in TARGET_SETS or exact.get('lang') != 'en'
            or exact.get('oversized') or exact.get('digital')
            or not card.get('sku') or not card.get('ckName') or type(card.get('foil')) is not bool
            or card.get('scryfallId') != exact.get('id')
            or str(card.get('scryfallSet') or '').lower() != exact['set']
            or not category_number(exact.get('collector_number'), exact['set'])
            or category_number(card.get('collectorNumber'), exact['set']) !=
               category_number(exact.get('collector_number'), exact['set'])):
        return None
    names = card_name_keys(exact)
    ck_name = str(card['ckName'])
    if exact['set'] in ('cmb1', 'cmb2') and ck_name == str(exact.get('name')) + ' - Test Card':
        ck_name = exact['name']
    if (name_key(card.get('name')) not in names or name_key(ck_name) not in names
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))
            or ck_print_number_conflict(card, exact)):
        return None
    edition, variation = str(card.get('edition') or ''), str(card.get('variation') or '')
    if exact['set'] == 'plst':
        if edition != 'Mystery Booster/The List':
            return None
        stated = {'': 'nonfoil', 'foil': 'foil', 'non-foil': 'nonfoil'}
        original = str(exact.get('categoryOriginalSetName') or '').casefold()
        if original:
            stated.update({original: 'nonfoil', 'foil - ' + original: 'foil',
                           original + ' - foil': 'foil', 'non-foil - ' + original: 'nonfoil',
                           original + ' - non-foil': 'nonfoil'})
        finish = stated.get(variation.casefold())
        return finish if (finish and card['foil'] is (finish == 'foil')
                          and official_treatment_supported(exact, finish)) else None
    finish = ck_treatment(card, exact)
    if finish not in ('nonfoil', 'foil'):
        return None
    if exact['set'] in ('ced', 'cei'):
        expected = 'Collectors Ed' if exact['set'] == 'ced' else 'Collectors Ed Intl'
        if finish != 'nonfoil' or edition != expected or variation != 'Not Tournament Legal':
            return None
    elif exact['set'] == 'dbl':
        if finish != 'nonfoil' or edition != 'Innistrad: Double Feature' or variation:
            return None
    else:
        expected = 'PW Symbol - Not Tournament Legal' if exact['set'] == 'cmb1' else 'No PW Symbol - Not Tournament Legal'
        if finish != 'nonfoil' or edition != 'Mystery Booster/The List' or variation != expected:
            return None
    return finish if official_treatment_supported(exact, finish) else None


def ck_category_key(card, exact):
    finish = ck_category_finish(card, exact)
    return (exact['set'], category_number(exact['collector_number'], exact['set']), finish) if finish else None


def _official_projection(exact):
    return {key: copy.deepcopy((exact.get(key) or []) if key in LIST_FIELDS else exact.get(key))
            for key in OFFICIAL_FIELDS}


def category_pair_evidence(row, card, exact, candidates=None):
    """Never infer uniqueness from the selected exact record or saved proof."""
    desc = category_descriptor(row)
    unique = unique_category_print(row, candidates)
    if (not desc or not unique or not exact or unique.get('id') != exact.get('id')
            or _official_projection(unique) != _official_projection(exact)
            or ck_category_finish(card, unique) != desc['finish']):
        return None
    return {'method': METHOD, 'category': desc['sourceCategory'], 'finish': desc['finish'],
            'scryfallId': unique['id'], 'matchingOfficialIds': [unique['id']],
            'hareruya': {key: copy.deepcopy(row.get(key)) for key in SOURCE_FIELDS},
            'ck': {key: copy.deepcopy(card.get(key)) for key in CK_FIELDS},
            'official': _official_projection(unique)}


def revalidate_category_evidence(evidence, exact, candidates=None, row=None, card=None):
    """Require current official group; optionally bind each current shop row."""
    if not isinstance(evidence, dict):
        return False
    rebuilt = category_pair_evidence(row if row is not None else evidence.get('hareruya') or {},
        card if card is not None else evidence.get('ck') or {}, exact, candidates)
    return bool(rebuilt and rebuilt == evidence)
