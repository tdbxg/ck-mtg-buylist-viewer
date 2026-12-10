"""Exact promotional physical prints, kept separate from ordinary editions.

Promo provenance is a print dimension, not a substitute for actual foil.
Unnumbered PRE categories require a unique match in the complete event group.
"""
import re

PROMOS = {
    'prerelease': {'marker': '■プレリリース■', 'suffix': 's',
                   'ckVariation': 'Prerelease Foil',
                   'allowed': {'prerelease', 'datestamped', 'universesbeyond', 'setpromo'}},
    'promopack': {'marker': '■プロモスタンプ付■', 'suffix': 'p',
                 'ckVariation': 'Promo Pack',
                 'allowed': {'promopack', 'stamped', 'setpromo', 'universesbeyond'}},
}
OFFICIAL_NAME_FIELDS = ('card_faces', 'printed_name', 'flavor_name', 'layout', 'type_line',
                        'attraction_lights', 'secretLairAliasEvidence')
OFFICIAL_FIELDS = ('id', 'name', 'lang', 'set', 'collector_number', 'finishes', 'promo_types',
                   'oversized', *OFFICIAL_NAME_FIELDS)
CK_FIELDS = ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName',
             'variation', 'edition', 'foil')
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
LEGACY_PRERELEASE = 'legacyUnnumberedPrerelease'
CK_SET_SUFFIX = 'explicitCKPromoSetSuffix'
CK_SET_SUFFIX_SETS = frozenset({'pfdn'})
NUMBER_GROUP_FIELDS = (*OFFICIAL_FIELDS, 'digital', 'oracle_id', 'illustration_id',
                       'frame', 'frame_effects', 'border_color', 'full_art', 'textless', 'set_name')


def legacy_prerelease_descriptor(row):
    """The old store event syntax is explicit; a bare -P suffix is not proof."""
    from build_hareruya_opportunities import without_names
    title = str(row.get('variation') or '')
    markers = without_names(title)
    code = str(row.get('set') or '')
    match = re.fullmatch(r'([A-Z0-9]{2,5})-P', code)
    if (not match or row.get('language') != 'EN' or row.get('foil') is not True
            or row.get('collectorNumber') or markers.count('(プレリリース)') != 1
            or re.findall(r'【([^】]+)】', markers) != ['EN', 'Foil']
            or re.findall(r'\[([^\]]+)\]', markers) != [code]):
        return None
    # Accept only the actual old event grammar and its color label. Foreign
    # language, oversized/display, signing, serial and other annotations stay
    # unresolved rather than being hidden by removal of the event marker.
    rest = markers.replace('【EN】', '', 1).replace('【Foil】', '', 1)
    rest = rest.replace('(プレリリース)', '', 1).replace('[' + code + ']', '', 1).strip()
    if rest not in {'', '白', '青', '黒', '赤', '緑', '茶', '金', '無', '土地'}:
        return None
    return {'promoType': 'prerelease', 'finish': 'foil', 'baseSet': match[1].lower(),
            'set': 'p' + match[1].lower(), 'collectorNumber': '', 'sourceStyle': LEGACY_PRERELEASE}


def legacy_prerelease_print(exact):
    return bool(exact and re.fullmatch(r'\d+★?', str(exact.get('collector_number') or ''))
                and exact.get('digital') is False)


def legacy_event_candidates(row, cards):
    """Count all physical event rivals before filtering supported suffixes.

    A same-event dagger/other-variant record still prevents a numberless source
    from selecting the ordinary print. Price or CK availability cannot pick it.
    """
    from build_hareruya_opportunities import names_match_print
    desc = legacy_prerelease_descriptor(row)
    if not desc:
        return {}
    return {c['id']: c for c in cards if c.get('id') and c.get('lang') == 'en'
            and c.get('set') == desc['set'] and not c.get('oversized')
            and c.get('digital') is not True and 'foil' in (c.get('finishes') or [])
            and 'prerelease' in (c.get('promo_types') or []) and names_match_print(row, c)}


def hareruya_promo_descriptor(row):
    """Read one explicitly numbered EN promo without rewriting source fields."""
    from build_hareruya_opportunities import number, without_names
    from print_treatments import hareruya_treatment
    legacy = legacy_prerelease_descriptor(row)
    if legacy:
        return legacy
    title = str(row.get('variation') or '')
    markers = without_names(title)
    kinds = [kind for kind, spec in PROMOS.items() if spec['marker'] in markers]
    if row.get('language') != 'EN' or len(kinds) != 1 or type(row.get('foil')) is not bool:
        return None
    kind = kinds[0]
    spec = PROMOS[kind]
    if markers.count(spec['marker']) != 1:
        return None
    # Only the single recognized promo descriptor is removed to determine
    # actual surface finish. Every other unknown marker still fails closed.
    finish = hareruya_treatment(title.replace(spec['marker'], '', 1))
    if finish not in ('foil', 'nonfoil') or row['foil'] is not (finish == 'foil'):
        return None
    if kind == 'prerelease' and finish != 'foil':
        return None
    raw_set = str(row.get('set') or '')
    pattern = r'(?:Pスタンプ_)?([A-Z0-9]{2,5})' if kind == 'promopack' else r'([A-Z0-9]{2,5})(-PRE)?'
    match = re.fullmatch(pattern, raw_set)
    numbers = re.findall(r'\((\d+[A-Za-z★*-]*)\)', markers)
    collector = number(row.get('collectorNumber'))
    if not match or re.findall(r'\[([^\]]+)\]', markers) != [raw_set]:
        return None
    no_number = kind == 'prerelease' and bool(match[2]) and not numbers and not row.get('collectorNumber')
    if not no_number:
        if (len(numbers) != 1 or number(numbers[0]) != collector
                or not re.fullmatch(r'\d+' + (r'p?' if kind == 'promopack' else ''), collector)):
            return None
        collector = collector.removesuffix('p') + spec['suffix']
    return {'promoType': kind, 'finish': finish, 'baseSet': match[1].lower(),
            'set': 'p' + match[1].lower(), 'collectorNumber': '' if no_number else collector}


def official_promo_type(exact, finish):
    """Return a supported p-set/Ns or Np event identity for this actual finish."""
    if (not exact or exact.get('lang') != 'en' or exact.get('oversized')
            or finish not in ('foil', 'nonfoil') or finish not in (exact.get('finishes') or [])
            or not re.fullmatch(r'p[a-z0-9]{2,5}', str(exact.get('set') or ''))):
        return None
    types = set(exact.get('promo_types') or [])
    kinds = [kind for kind in PROMOS if kind in types]
    if len(kinds) != 1:
        return None
    kind = kinds[0]
    legacy = kind == 'prerelease' and legacy_prerelease_print(exact)
    if (types - PROMOS[kind]['allowed']
            or not (legacy or re.fullmatch(r'\d+' + PROMOS[kind]['suffix'], str(exact.get('collector_number') or '')))
            or (kind == 'prerelease' and (finish != 'foil'
                or (not legacy and 'setpromo' in types and 'datestamped' not in types)))):
        return None
    return kind


def hareruya_promo_matches(row, exact):
    from build_hareruya_opportunities import names_match_print, number
    desc = hareruya_promo_descriptor(row)
    return bool(desc and official_promo_type(exact, desc['finish']) == desc['promoType']
                and (desc.get('sourceStyle') != LEGACY_PRERELEASE or legacy_prerelease_print(exact))
                and exact.get('set') == desc['set']
                and (not desc['collectorNumber'] or number(exact.get('collector_number')) == desc['collectorNumber'])
                and names_match_print(row, exact))


def promo_resolution_key(row):
    from build_hareruya_opportunities import name_key
    desc = hareruya_promo_descriptor(row)
    if desc:
        return '|'.join(('promo', desc['promoType'], desc['set'], desc['collectorNumber'],
                         desc['finish'], name_key(row.get('name'))))
    return None


def resolve_hareruya_promo(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    desc = hareruya_promo_descriptor(row)
    if not desc:
        return None, 'specialFinish'
    entry = (resolutions or {}).get(promo_resolution_key(row), {})
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    if desc.get('sourceStyle') == LEGACY_PRERELEASE:
        group = legacy_event_candidates(row, entry.get('cards', []))
        if len(group) != 1:
            return None, 'ambiguousPrint' if group else 'identityMismatch'
    matches = {c.get('id'): c for c in entry.get('cards', []) if c.get('id') and hareruya_promo_matches(row, c)}
    if len(matches) != 1:
        return None, 'ambiguousPrint' if matches else 'identityMismatch'
    exact = next(iter(matches.values()))
    return (exact['set'], number(exact['collector_number']), desc['finish']), ''


def ck_promo_has_set_suffix(card, exact):
    """A complete CK label bound to this independently identified promo set.

Only the audited Foundations product is admitted here. Unknown trailing words,
another set's suffix and an absent CK product name are never stripped.
"""
    if not exact or exact.get('set') not in CK_SET_SUFFIX_SETS or type(card.get('foil')) is not bool:
        return False
    kind = official_promo_type(exact, 'foil' if card['foil'] else 'nonfoil')
    if not kind:
        return False
    label = PROMOS[kind]['ckVariation'] + ' - ' + exact['set'][1:].upper()
    return (str(card.get('variation') or '').casefold() == label.casefold()
            and card.get('edition') == ('Promotional' if kind == 'prerelease' else 'Promo Pack')
            and bool(card.get('ckName')))


def unique_promo_number_group(exact, finish):
    """The complete current set/number group, including different-name rivals."""
    from build_hareruya_opportunities import number
    group = (exact or {}).get('hareruyaPromoNumberCandidates') or {}
    if group.get('complete') is not True or not isinstance(group.get('cards'), list):
        return False
    matches = {}
    for card in group['cards']:
        if (card.get('lang') != 'en' or card.get('set') != exact.get('set')
                or number(card.get('collector_number')) != number(exact.get('collector_number'))
                or card.get('digital') is True or card.get('oversized') is True
                or (card.get('finishes') and finish not in card['finishes'])):
            continue
        sid = card.get('id')
        projection = {k: card.get(k) for k in NUMBER_GROUP_FIELDS}
        if not sid or (sid in matches and matches[sid] != projection):
            return False
        matches[sid] = projection
    return (exact.get('digital') is False and exact.get('oversized') is False
            and matches == {exact.get('id'): {k: exact.get(k) for k in NUMBER_GROUP_FIELDS}})


def ck_promo_evidence(card, exact):
    from build_hareruya_opportunities import number, name_key, card_name_keys, NON_ENGLISH
    if type(card.get('foil')) is not bool:
        return None
    finish = 'foil' if card['foil'] else 'nonfoil'
    kind = official_promo_type(exact, finish)
    if (not kind or not card.get('sku') or not card.get('scryfallId')
            or card['scryfallId'] != exact.get('id')
            or str(card.get('scryfallSet') or '').lower() != exact['set']
            or number(card.get('collectorNumber')) != number(exact['collector_number'])
            or (str(card.get('variation') or '').casefold() != PROMOS[kind]['ckVariation'].casefold()
                and not ck_promo_has_set_suffix(card, exact))
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))
            or name_key(card.get('name')) not in card_name_keys(exact)
            or (kind == 'prerelease' and legacy_prerelease_print(exact) and not card.get('ckName'))
            or (card.get('ckName') and name_key(card['ckName']) not in card_name_keys(exact))):
        return None
    return {'promoType': kind, 'finish': finish, 'scryfallId': exact['id']}


def promo_pair_evidence(row, card, exact, candidates=None):
    """Corroborate both shop labels against the same separate promo printing."""
    desc = hareruya_promo_descriptor(row)
    ck = ck_promo_evidence(card, exact)
    if (not desc or not ck or desc['promoType'] != ck['promoType'] or desc['finish'] != ck['finish']
            or not hareruya_promo_matches(row, exact)):
        return None
    suffixed = ck_promo_has_set_suffix(card, exact)
    if suffixed and not unique_promo_number_group(exact, desc['finish']):
        return None
    if not desc['collectorNumber']:
        saved_group = exact.get('hareruyaPromoCandidates') or {}
        group = candidates if candidates is not None else (saved_group.get('cards') if saved_group.get('complete') is True else None)
        if group is None:
            return None
        matches = (set(legacy_event_candidates(row, group)) if desc.get('sourceStyle') == LEGACY_PRERELEASE
                   else {c.get('id') for c in group if c.get('id') and hareruya_promo_matches(row, c)})
        if matches != {exact['id']}:
            return None
    result = {'method': 'explicitSourcePromoAndExactPhysicalPrinting',
            'promoType': desc['promoType'], 'finish': desc['finish'], 'scryfallId': exact['id'],
            'hareruya': {k: row.get(k) for k in SOURCE_FIELDS},
            'ck': {k: card.get(k) for k in CK_FIELDS},
            'official': {k: exact.get(k) for k in OFFICIAL_FIELDS}}
    if desc.get('sourceStyle') == LEGACY_PRERELEASE:
        result['sourceStyle'] = LEGACY_PRERELEASE
        result['official']['digital'] = exact.get('digital')
    if suffixed:
        result['sourceStyle'] = CK_SET_SUFFIX
        result['official']['digital'] = exact.get('digital')
    return result


def revalidate_promo_evidence(evidence, exact, candidates=None):
    """Re-check against an independently loaded complete catalog record.

    Older proofs omitted name evidence, especially the individual names of
    double-faced cards. Such missing fields may be supplied only by ``exact``;
    every old identity/source field and every present name field still agrees.
    An incomplete saved projection cannot establish a missing face-name alias.
    """
    if not isinstance(evidence, dict):
        return False
    rebuilt = promo_pair_evidence(evidence.get('hareruya') or {}, evidence.get('ck') or {}, exact, candidates)
    if rebuilt is None or not isinstance(evidence.get('official'), dict):
        return False
    missing_names = set(OFFICIAL_NAME_FIELDS) - evidence['official'].keys()
    comparable = {**rebuilt, 'official': {key: value for key, value in rebuilt['official'].items()
                                         if key not in missing_names}}
    return comparable == evidence
