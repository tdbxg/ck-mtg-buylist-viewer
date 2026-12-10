"""Evidence-only Warhammer 40K N -> N★ Surge Foil physical splits."""
import re
from collections import defaultdict

from hareruya_rainbow_identity import (PRINT_FIELDS as RAINBOW_PRINT_FIELDS, SOURCE_FIELDS,
                                      printing_identity as rainbow_printing_identity)

PRINT_FIELDS = (*RAINBOW_PRINT_FIELDS, 'digital')


def printing_identity(card):
    return {**rainbow_printing_identity(card), 'digital': card.get('digital')}

METHOD = 'official40KSurgeFoilStarSplit'


def build_surge_split_proofs(cards, source='', source_at=''):
    """Consume the complete catalog before accepting unique numbered pairs."""
    from build_hareruya_opportunities import number
    groups = defaultdict(lambda: {'ordinary': {}, 'star': {}})
    for card in cards:
        if card.get('set') != '40k' or card.get('lang') != 'en' or not card.get('id'):
            continue
        cn = str(card.get('collector_number') or '')
        if re.fullmatch(r'\d+', cn):
            side, base = 'ordinary', cn
        elif re.fullmatch(r'\d+★', cn):
            side, base = 'star', cn[:-1]
        else:
            continue
        groups[number(base)][side][card['id']] = card
    proofs = {}
    for sides in groups.values():
        if len(sides['ordinary']) != 1 or len(sides['star']) != 1:
            continue
        old, target = next(iter(sides['ordinary'].values())), next(iter(sides['star'].values()))
        if (old['id'] == target['id'] or old.get('oversized') or target.get('oversized')
                or old.get('digital') is not False or target.get('digital') is not False
                or old.get('finishes') != ['nonfoil'] or target.get('finishes') != ['foil']
                or set(old.get('promo_types') or []) != {'universesbeyond'}
                or set(target.get('promo_types') or []) != {'universesbeyond', 'surgefoil'}
                or any(not old.get(k) or old.get(k) != target.get(k)
                       for k in ('name', 'oracle_id', 'illustration_id', 'frame', 'layout', 'type_line', 'border_color'))
                or any(type(old.get(k)) is not bool or old.get(k) != target.get(k)
                       for k in ('full_art', 'textless', 'oversized'))
                or set(old.get('frame_effects') or []) != set(target.get('frame_effects') or [])):
            continue
        proofs[old['id']] = {
            'method': METHOD, 'sourceIdentity': printing_identity(old),
            'targetIdentity': printing_identity(target), 'source': source,
            'sourceUpdatedAt': source_at,
            'relation': 'unique40KNumberAndStarSamePhysicalPrintOnlySurgeFoilAdded'}
    return proofs


def valid_surge_proof(proof):
    if not isinstance(proof, dict) or proof.get('method') != METHOD:
        return False
    old, target = proof.get('sourceIdentity') or {}, proof.get('targetIdentity') or {}
    rebuilt = build_surge_split_proofs([old, target], proof.get('source', ''), proof.get('sourceUpdatedAt', ''))
    return rebuilt.get(old.get('id')) == proof


def ck_surge_source_matches(card, proof):
    from build_hareruya_opportunities import number, name_key, card_name_keys, NON_ENGLISH
    if not valid_surge_proof(proof) or card.get('foil') is not True or not card.get('sku') or not card.get('ckName'):
        return False
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    if (card.get('scryfallId') != old['id'] or card.get('scryfallSet') != '40k'
            or number(card.get('collectorNumber')) != number(old['collector_number'])
            or name_key(card.get('name')) not in card_name_keys(old)
            or (card.get('ckName') and name_key(card['ckName']) not in card_name_keys(old))
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))):
        return False
    parts = [part.strip() for part in re.split(r'\s+-\s+', str(card.get('variation') or ''))]
    if not parts or parts[-1].casefold() != 'surge foil':
        return False
    if len(parts) == 1:
        return True
    return (len(parts) == 2 and bool(re.fullmatch(r'\d+[★*]?', parts[0]))
            and number(parts[0]) in {number(old['collector_number']), number(target['collector_number'])})


def ck_surge_pair_matches(card, proof):
    from build_hareruya_opportunities import number
    if not valid_surge_proof(proof):
        return False
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    if card.get('scryfallId') == old['id']:
        return ck_surge_source_matches(card, proof)
    if (card.get('scryfallId') != target['id'] or card.get('scryfallSet') != '40k'
            or number(card.get('collectorNumber')) != number(target['collector_number'])):
        return False
    return ck_surge_source_matches({**card, 'scryfallId': old['id'],
                                    'collectorNumber': old['collector_number']}, proof)


def surge_resolution_key(row):
    from build_hareruya_opportunities import number, name_key
    return '|'.join(('surgeSplit', str(row.get('set') or '').lower(),
                     number(row.get('collectorNumber')), name_key(row.get('name'))))


def hareruya_surge_evidence(row, proof):
    from build_hareruya_opportunities import number, names_match_print, without_names
    from print_treatments import hareruya_treatment
    if (not valid_surge_proof(proof) or row.get('language') != 'EN' or row.get('foil') is not True
            or row.get('set') != '40K-SF' or hareruya_treatment(row.get('variation')) != 'surgefoil'):
        return None
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    markers = without_names(str(row.get('variation') or ''))
    nums = re.findall(r'\((\d+[A-Za-z★*-]*)\)', markers)
    if (len(nums) != 1 or not re.fullmatch(r'\d+', nums[0])
            or not number(row.get('collectorNumber')) or number(nums[0]) != number(row.get('collectorNumber'))
            or number(nums[0]) != number(old['collector_number'])
            or re.findall(r'\[([^\]]+)\]', markers) != ['40K-SF']
            or not names_match_print(row, old) or not names_match_print(row, target)):
        return None
    # Do not erase a second unknown physical treatment or unrelated qualifier.
    tail = re.sub(r'【(?:EN|サージ・Foil)】|\(\d+\)|\[40K-SF\]', '', markers)
    if not re.fullmatch(r'[\s/白青黒赤緑金茶無土地CMRUL]*', tail):
        return None
    return {'method': 'explicitHareruyaSurgeFoilStarSplit',
            'sourceRow': {k: row.get(k) for k in SOURCE_FIELDS}, 'proof': proof,
            'scryfallId': target['id'], 'finish': 'surgefoil'}


def resolve_hareruya_surge(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    entry = (resolutions or {}).get(surge_resolution_key(row))
    if entry is None:
        return None
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    proofs = build_surge_split_proofs(entry.get('cards') or [], entry.get('source', ''), entry.get('checkedAt', ''))
    candidates = [proof for proof in proofs.values() if hareruya_surge_evidence(row, proof)]
    if len(candidates) != 1:
        return None, 'ambiguousPrint' if candidates else 'identityMismatch'
    target = candidates[0]['targetIdentity']
    return (target['set'], number(target['collector_number']), 'surgefoil'), ''


def revalidate_hareruya_surge_evidence(evidence, current_proof):
    if not isinstance(evidence, dict):
        return False
    rebuilt = hareruya_surge_evidence(evidence.get('sourceRow') or {}, current_proof)
    if not rebuilt or not isinstance(evidence.get('proof'), dict):
        return False
    def identity_only(proof):
        return {k: v for k, v in proof.items() if k not in ('source', 'sourceUpdatedAt')}
    return ({k: v for k, v in rebuilt.items() if k != 'proof'}
            == {k: v for k, v in evidence.items() if k != 'proof'}
            and identity_only(rebuilt['proof']) == identity_only(evidence['proof']))
