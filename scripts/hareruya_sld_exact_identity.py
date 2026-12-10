"""Exact SLD identities backed by complete number groups and named products.

No prices or timestamps are rewritten. A saved proof is never a substitute for
rebuilding the same proof from the current complete English official catalog.
"""
import re
from collections import defaultdict

METHOD = 'officialSLDExactPhysicalProduct'
SHARED_PROMOS = frozenset({'poster', 'universesbeyond', 'sldbonus'})
PRINT_FIELDS = ('id', 'name', 'lang', 'set', 'collector_number', 'oracle_id',
                'illustration_id', 'frame', 'layout', 'type_line', 'border_color',
                'finishes', 'promo_types', 'frame_effects', 'full_art', 'textless',
                'oversized', 'digital', 'flavor_name', 'printed_name', 'card_faces',
                'secretLairAliasEvidence', 'attraction_lights')
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')
CK_FIELDS = ('sku', 'name', 'ckName', 'edition', 'variation', 'foil', 'scryfallId',
             'scryfallSet', 'collectorNumber')
EVERYONES_URL = 'https://magic.wizards.com/en/news/announcements/secret-lair-everyones-invited-commander-decklist'
MSCHF_URL = 'https://secretlair.wizards.com/us/product/696840/secret-lair-x-mschf'
EVERYONES_CARDS = dict(zip(map(str, range(1896, 1910)), (
    'Morophon, the Boundless', 'Raise the Palisade', 'Bitterblossom', 'Taurean Mauler',
    'Avenger of Zendikar', 'Kindred Summons', 'Tendershoot Dryad', 'Coat of Arms',
    'Maskwood Nexus', 'Sol Ring', 'Shapeshifter', 'Shapeshifter', 'Shapeshifter', 'Shapeshifter')))
MSCHF_ETCHED = {'364': 'Swords to Plowshares', '366': 'Blood Moon', '367': 'Cut // Ribbons'}


def sld_exact_number(value):
    match = re.fullmatch(r'0*(\d+)([★*]?)', str(value or ''))
    return (str(int(match[1])) + ('★' if match[2] else '')) if match else ''


def sld_exact_base(value):
    # Count all numeric-prefix rivals, including unfamiliar suffixes, before
    # selecting a recognized N / N-star relation.
    match = re.fullmatch(r'0*(\d+)([^\d].*)?', str(value or ''))
    return str(int(match[1])) if match else ''


def printing_identity(card):
    result = {key: card.get(key) for key in PRINT_FIELDS}
    for key in ('promo_types', 'frame_effects'):
        result[key] = sorted(set(card.get(key) or []))
    return result


def _physical(card):
    return bool(card.get('set') == 'sld' and card.get('lang') == 'en'
                and card.get('digital') is False and card.get('oversized') is False
                and all(isinstance(card.get(k), str) and card[k].strip()
                        for k in ('id', 'name', 'collector_number', 'oracle_id',
                                  'illustration_id', 'frame', 'layout', 'type_line', 'border_color'))
                and all(type(card.get(k)) is bool for k in ('full_art', 'textless'))
                and isinstance(card.get('finishes'), list)
                and all(card.get(k) is None or isinstance(card[k], list) for k in ('promo_types', 'frame_effects')))


def _same_physical(left, right):
    return all(left.get(k) == right.get(k) for k in (
        'name', 'oracle_id', 'illustration_id', 'frame', 'layout', 'type_line',
        'border_color', 'full_art', 'textless', 'oversized', 'digital')) and (
            set(left.get('frame_effects') or []) == set(right.get('frame_effects') or []))


def build_sld_exact_proofs(cards, source='', source_at=''):
    """Input must include every English SLD record, not a name-filtered subset."""
    groups = defaultdict(dict)
    conflicts = set()
    for card in cards:
        if card.get('set') != 'sld' or card.get('lang') != 'en':
            continue
        base = sld_exact_base(card.get('collector_number'))
        if not base:
            continue
        sid = card.get('id')
        if not sid or (sid in groups[base] and printing_identity(groups[base][sid]) != printing_identity(card)):
            conflicts.add(base)
        groups[base][sid] = card
    proofs = {}
    for base, found in groups.items():
        if base in conflicts or not all(_physical(c) for c in found.values()):
            continue
        group = list(found.values())
        kind = finish = target = product = None
        star = [c for c in group if sld_exact_number(c['collector_number']) == base + '★']
        plain = [c for c in group if sld_exact_number(c['collector_number']) == base]
        if len(star) == 1 and len(group) in (1, 2):
            candidate = star[0]
            tags = set(candidate.get('promo_types') or [])
            if (candidate['finishes'] == ['foil'] and {'rainbowfoil', 'sldbonus'} <= tags
                    and tags - {'rainbowfoil'} <= SHARED_PROMOS):
                if len(group) == 1:
                    kind, finish, target = 'uniqueRainbowStar', 'foil', candidate
                elif (len(plain) == 1 and plain[0]['finishes'] == ['nonfoil']
                      and set(plain[0].get('promo_types') or []) | {'rainbowfoil'} == tags
                      and _same_physical(plain[0], candidate)):
                    kind, finish, target = 'pairedRainbowStar', 'foil', candidate
        if len(group) == 1 and len(plain) == 1:
            candidate = plain[0]
            tags = set(candidate.get('promo_types') or [])
            if (base in MSCHF_ETCHED and candidate['name'] == MSCHF_ETCHED[base]
                    and candidate['finishes'] == ['etched'] and not tags
                    and candidate['border_color'] == 'black' and candidate['full_art'] is True):
                kind, finish, target = 'uniqueMSCHFGoldEtched', 'etched', candidate
                product = {'sourceUrl': MSCHF_URL, 'product': 'Secret Lair x MSCHF',
                           'name': candidate['name'], 'collectorNumber': base,
                           'treatment': 'Gold Foil Etched'}
            token = base in {'1906', '1907', '1908', '1909'}
            if (base in EVERYONES_CARDS and candidate['name'] == EVERYONES_CARDS[base]
                    and candidate['finishes'] == ['foil']
                    and tags == (set() if token else {'rainbowfoil'})
                    and (candidate['layout'] == 'token' if token else candidate['layout'] == 'normal')
                    and candidate['border_color'] == ('black' if token else 'borderless')):
                kind, finish, target = 'everyonesInvitedDoubleRainbow', 'doublerainbowfoil', candidate
                product = {'sourceUrl': EVERYONES_URL, 'product': "Everyone's Invited!",
                           'name': candidate['name'], 'collectorNumber': base,
                           'treatment': 'Double rainbow foil', 'token': token}
        if target:
            proofs[target['id']] = {'method': METHOD, 'kind': kind, 'finish': finish,
                'baseNumber': base, 'targetIdentity': printing_identity(target),
                'officialGroup': sorted((printing_identity(c) for c in group), key=lambda c: c['id']),
                'productEvidence': product, 'source': source, 'sourceUpdatedAt': source_at}
    return proofs


def valid_sld_exact_proof(proof):
    if not isinstance(proof, dict) or proof.get('method') != METHOD:
        return False
    target = proof.get('targetIdentity') or {}
    return build_sld_exact_proofs(proof.get('officialGroup') or [], proof.get('source', ''),
                                  proof.get('sourceUpdatedAt', '')).get(target.get('id')) == proof


def sld_exact_source_evidence(row, proof):
    from build_hareruya_opportunities import names_match_print, without_names
    if (not valid_sld_exact_proof(proof) or row.get('language') != 'EN'
            or row.get('set') != 'SLD' or row.get('foil') is not True or not row.get('productId')):
        return None
    target = proof['targetIdentity']
    title = str(row.get('variation') or '')
    markers = without_names(title)
    tag = 'ダブルレインボウ・Foil' if proof['finish'] == 'doublerainbowfoil' else 'Foil'
    nums = re.findall(r'\(([^()]*)\)', markers)
    if (re.findall(r'【([^】]*)】', markers) != ['EN', tag]
            or re.findall(r'\[([^\]]*)\]', markers) != ['SLD'] or len(nums) != 1
            or not sld_exact_number(nums[0])
            or sld_exact_number(nums[0]) != sld_exact_number(row.get('collectorNumber'))
            or sld_exact_number(nums[0]) not in {proof['baseNumber'], sld_exact_number(target['collector_number'])}
            or not names_match_print(row, target)):
        return None
    styles = re.findall(r'■([^■]*)■', markers)
    if len(styles) != len(set(styles)) or not set(styles) <= {'ボーダーレス', 'ショーケース', 'フルアート'}:
        return None
    mismatches = []
    for style in styles:
        agrees = {'ボーダーレス': target['border_color'] == 'borderless',
                  'ショーケース': 'showcase' in target['frame_effects'],
                  'フルアート': target['full_art'] is True}[style]
        if not agrees:
            bounded = (style == 'ボーダーレス' and (
                proof['kind'] == 'uniqueMSCHFGoldEtched' or (
                    proof['kind'] == 'everyonesInvitedDoubleRainbow' and proof['productEvidence']['token'])))
            if not bounded:
                return None
            mismatches.append({'sourceStyle': style, 'officialBorderColor': target['border_color'],
                'officialFullArt': target['full_art'], 'basis': 'namedProductAndUniqueCompleteNumberGroup',
                'productEvidence': proof['productEvidence']})
    tail = re.sub(r'【(?:EN|' + re.escape(tag) + r')】|\(\d+[★*]?\)|\[SLD\]|■(?:ボーダーレス|ショーケース|フルアート)■', '', markers)
    if not re.fullmatch(r'[\s/白青黒赤緑金茶無土地分CMRUL]*', tail):
        return None
    return {'method': METHOD, 'scryfallId': target['id'], 'finish': proof['finish'],
            'sourceRow': {k: row.get(k) for k in SOURCE_FIELDS}, 'proof': proof,
            'styleDifferences': mismatches}


def ck_sld_exact_matches(card, proof):
    from build_hareruya_opportunities import card_name_keys, name_key
    from secret_lair_identity import official_variation_aliases
    if not valid_sld_exact_proof(proof):
        return False
    exact = proof['targetIdentity']
    if (not card.get('sku') or card.get('foil') is not True or card.get('edition') != 'Secret Lair'
            or card.get('scryfallId') != exact['id'] or card.get('scryfallSet') != 'sld'
            or sld_exact_number(card.get('collectorNumber')) != sld_exact_number(exact['collector_number'])
            or not card.get('ckName') or name_key(card.get('name')) not in card_name_keys(exact)
            or name_key(card['ckName']) not in card_name_keys(exact)):
        return False
    parts = re.split(r'\s+-\s+', str(card.get('variation') or ''))
    expected = {'Foil Etched'} if proof['finish'] == 'etched' else (
        {'Foil', 'Double Rainbow Foil'} if proof['finish'] == 'doublerainbowfoil' else {'Foil', 'Rainbow Foil'})
    if (len(parts) not in (2, 3) or parts[-1] not in expected
            or not sld_exact_number(parts[0])
            or sld_exact_number(parts[0]) not in {proof['baseNumber'], sld_exact_number(exact['collector_number'])}):
        return False
    return len(parts) == 2 or parts[1] in official_variation_aliases(exact)


def sld_exact_pair_evidence(row, card, proof):
    evidence = sld_exact_source_evidence(row, proof)
    if not evidence or not ck_sld_exact_matches(card, proof):
        return None
    return {**evidence, 'ckSource': {k: card.get(k) for k in CK_FIELDS}}


def _proven_nonfoil_sibling(card, proof):
    from build_hareruya_opportunities import card_name_keys, name_key
    from secret_lair_identity import official_variation_aliases
    siblings = [c for c in proof['officialGroup'] if c['id'] == card.get('scryfallId')
                and c['id'] != proof['targetIdentity']['id'] and c['finishes'] == ['nonfoil']]
    if len(siblings) != 1:
        return False
    exact = siblings[0]
    if (card.get('foil') is not False or not card.get('sku') or card.get('edition') != 'Secret Lair'
            or card.get('scryfallSet') != 'sld'
            or sld_exact_number(card.get('collectorNumber')) != sld_exact_number(exact['collector_number'])
            or not card.get('ckName') or name_key(card.get('name')) not in card_name_keys(exact)
            or name_key(card['ckName']) not in card_name_keys(exact)):
        return False
    parts = re.split(r'\s+-\s+', str(card.get('variation') or ''))
    return bool(len(parts) in (2, 3) and parts[-1] == 'Non-Foil'
                and sld_exact_number(parts[0]) == sld_exact_number(exact['collector_number'])
                and (len(parts) == 2 or parts[1] in official_variation_aliases(exact)))


def sld_exact_ck_claims(card, proofs):
    """Keep wrong-SID/wrong-set/unknown-treatment competitors in each claim.

    Return (targetSID, status), where status is target or unknown. The only
    excluded related SKU is a fully proven nonfoil sibling physical printing.
    Call before ordinary number-conflict filters and while compacting raw CK.
    """
    claims = []
    raw_base = sld_exact_base(card.get('collectorNumber'))
    raw_set = str(card.get('scryfallSet') or '').lower()
    for sid, proof in proofs.items():
        raw_claim = raw_set == 'sld' and raw_base == proof['baseNumber']
        sid_claim = card.get('scryfallId') in {c['id'] for c in proof['officialGroup']}
        if not (raw_claim or sid_claim) or not valid_sld_exact_proof(proof) or _proven_nonfoil_sibling(card, proof):
            continue
        claims.append((sid, 'target' if ck_sld_exact_matches(card, proof) else 'unknown'))
    return claims


def sld_exact_resolution_key(row):
    from build_hareruya_opportunities import name_key
    # N nonfoil and N->N-star foil are distinct physical requests. A proven
    # foil-only entry must not intercept its ordinary nonfoil sibling.
    finish = 'foil' if row.get('foil') is True else 'nonfoil' if row.get('foil') is False else 'unknown'
    return '|'.join(('sldExact', sld_exact_base(row.get('collectorNumber')),
                     name_key(row.get('name')), finish))


def resolve_sld_exact(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    entry = (resolutions or {}).get(sld_exact_resolution_key(row))
    if entry is None:
        return None
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    proofs = build_sld_exact_proofs(entry.get('cards') or [], entry.get('source', ''), entry.get('checkedAt', ''))
    matches = [p for p in proofs.values() if sld_exact_source_evidence(row, p)]
    if len(matches) != 1:
        return None, 'ambiguousPrint' if matches else 'identityMismatch'
    proof = matches[0]
    return ('sld', number(proof['targetIdentity']['collector_number']), proof['finish']), ''


def revalidate_sld_exact_evidence(evidence, current_proof, row=None, card=None):
    if not isinstance(evidence, dict) or not valid_sld_exact_proof(current_proof):
        return False
    # Explicit current sources are mandatory; saved fields cannot self-prove.
    if not isinstance(row, dict) or not isinstance(card, dict):
        return False
    rebuilt = sld_exact_pair_evidence(row, card, current_proof)
    if not rebuilt or not isinstance(evidence.get('proof'), dict):
        return False
    def identity(proof):
        return {k: v for k, v in proof.items() if k not in ('source', 'sourceUpdatedAt')}
    return ({k: v for k, v in rebuilt.items() if k != 'proof'} ==
            {k: v for k, v in evidence.items() if k != 'proof'}
            and identity(rebuilt['proof']) == identity(evidence['proof']))
