"""Three exact SLD N/N★ relations; no generic treatment or suffix aliases."""
import re
from collections import defaultdict

from hareruya_surge_identity import PRINT_FIELDS, printing_identity
from hareruya_rainbow_identity import SOURCE_FIELDS

METHOD = 'officialSLDTreatmentStarSplit'


def sld_star_target(card):
    return bool(card and card.get('set') == 'sld'
                and re.fullmatch(r'\d+★', str(card.get('collector_number') or ''))
                and (card.get('finishes') == ['etched'] or 'galaxyfoil' in (card.get('promo_types') or [])
                     or {'dossier', 'rainbowfoil'} <= set(card.get('promo_types') or [])))


def relation_finish(old, target):
    """Only dossier rainbow, galaxy and the explicit etched frame delta."""
    a, b = set(old.get('promo_types') or []), set(target.get('promo_types') or [])
    af, bf = set(old.get('frame_effects') or []), set(target.get('frame_effects') or [])
    if old.get('finishes') == ['nonfoil'] and target.get('finishes') == ['foil']:
        if a == {'dossier'} and b == {'dossier', 'rainbowfoil'} and af == bf and 'showcase' in af:
            return 'foil'
        if a <= {'sldbonus'} and b == a | {'galaxyfoil'} and af == bf:
            return 'galaxyfoil'
    if (old.get('finishes') == ['nonfoil', 'foil'] and target.get('finishes') == ['etched']
            and not a and not b and not (af & {'inverted', 'etched'}) and bf == af | {'inverted', 'etched'}):
        return 'etched'
    return None


def build_sld_star_proofs(cards, source='', source_at=''):
    from build_hareruya_opportunities import number
    groups = defaultdict(lambda: {'ordinary': {}, 'star': {}})
    for card in cards:
        if card.get('set') != 'sld' or card.get('lang') != 'en' or not card.get('id'):
            continue
        cn = str(card.get('collector_number') or '')
        if re.fullmatch(r'\d+', cn): side, base = 'ordinary', cn
        elif re.fullmatch(r'\d+★', cn): side, base = 'star', cn[:-1]
        else: continue
        # No name/art/finish filtering before number-group uniqueness.
        groups[number(base)][side][card['id']] = card
    proofs = {}
    for sides in groups.values():
        if len(sides['ordinary']) != 1 or len(sides['star']) != 1: continue
        old, target = next(iter(sides['ordinary'].values())), next(iter(sides['star'].values()))
        finish = relation_finish(old, target)
        if (not finish or old['id'] == target['id'] or old.get('oversized') or target.get('oversized')
                or old.get('digital') is not False or target.get('digital') is not False
                or any(not old.get(k) or old.get(k) != target.get(k)
                       for k in ('name', 'oracle_id', 'illustration_id', 'frame', 'layout', 'type_line', 'border_color'))
                or any(type(old.get(k)) is not bool or old.get(k) != target.get(k)
                       for k in ('full_art', 'textless', 'oversized'))):
            continue
        proofs[old['id']] = {'method': METHOD, 'finish': finish,
            'sourceIdentity': printing_identity(old), 'targetIdentity': printing_identity(target),
            'source': source, 'sourceUpdatedAt': source_at,
            'relation': {'foil': 'uniqueSLDDossierNumberStarOnlyRainbowFoilAdded',
                         'galaxyfoil': 'uniqueSLDNumberStarOnlyGalaxyFoilAdded',
                         'etched': 'uniqueSLDNumberStarOnlyEtchedFinishAndInvertedEtchedFramesAdded'}[finish]}
    return proofs


def valid_sld_star_proof(proof):
    if not isinstance(proof, dict) or proof.get('method') != METHOD: return False
    old, target = proof.get('sourceIdentity') or {}, proof.get('targetIdentity') or {}
    return build_sld_star_proofs([old, target], proof.get('source', ''), proof.get('sourceUpdatedAt', '')).get(old.get('id')) == proof


def ck_sld_star_pair_matches(card, proof):
    from build_hareruya_opportunities import number, name_key, card_name_keys
    if (not valid_sld_star_proof(proof) or card.get('foil') is not True
            or not card.get('sku') or not card.get('ckName') or card.get('edition') != 'Secret Lair'):
        return False
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    selected = next((c for c in (old, target) if c['id'] == card.get('scryfallId')), None)
    if (not selected or card.get('scryfallSet') != 'sld'
            or number(card.get('collectorNumber')) != number(selected['collector_number'])
            or name_key(card.get('name')) not in card_name_keys(selected)
            or name_key(card.get('ckName')) not in card_name_keys(selected)):
        return False
    match = re.fullmatch(r'(\d+[★*]?) - (Foil|Galaxy Foil|Foil Etched)', str(card.get('variation') or ''))
    return bool(match and match[2] == {'foil': 'Foil', 'galaxyfoil': 'Galaxy Foil', 'etched': 'Foil Etched'}[proof['finish']]
                and number(match[1]) in {number(old['collector_number']), number(target['collector_number'])})


def ck_sld_star_source_matches(card, proof):
    return bool(valid_sld_star_proof(proof) and card.get('scryfallId') == proof['sourceIdentity']['id']
                and ck_sld_star_pair_matches(card, proof))


def sld_star_resolution_key(row):
    from build_hareruya_opportunities import number, name_key
    from print_treatments import hareruya_treatment
    return '|'.join(('sldTreatmentStar', number(row.get('collectorNumber')),
                     hareruya_treatment(row.get('variation')) or '', name_key(row.get('name'))))


def hareruya_sld_star_evidence(row, proof):
    from build_hareruya_opportunities import number, names_match_print, without_names
    from print_treatments import hareruya_treatment
    if (not valid_sld_star_proof(proof) or row.get('language') != 'EN' or row.get('foil') is not True
            or row.get('set') != 'SLD' or hareruya_treatment(row.get('variation')) != proof['finish']): return None
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    markers = without_names(str(row.get('variation') or ''))
    tag = {'foil': 'Foil', 'galaxyfoil': 'ギャラクシー・Foil', 'etched': 'エッチング・Foil'}[proof['finish']]
    nums = re.findall(r'\((\d+[A-Za-z★*-]*)\)', markers)
    if (re.findall(r'【([^】]+)】', markers) != ['EN', tag]
            or len(nums) != 1 or not re.fullmatch(r'\d+★?', nums[0])
            or number(row.get('collectorNumber')) != number(nums[0])
            or number(nums[0]) not in {number(old['collector_number']), number(target['collector_number'])}
            or re.findall(r'\[([^\]]+)\]', markers) != ['SLD']
            or not names_match_print(row, old) or not names_match_print(row, target)
            or (proof['finish'] == 'foil' and markers.count('■ショーケース■') != 1)
            or ('■ボーダーレス■' in markers and target['border_color'] != 'borderless')
            or ('■ショーケース■' in markers and 'showcase' not in target['frame_effects'])
            or ('■フルアート■' in markers and target['full_art'] is not True)):
        return None
    tail = re.sub(r'【(?:EN|' + re.escape(tag) + r')】|\(\d+★?\)|\[SLD\]|■(?:ボーダーレス|ショーケース|フルアート)■', '', markers)
    if not re.fullmatch(r'[\s/白青黒赤緑金茶無土地CMRUL]*', tail): return None
    return {'method': 'explicitHareruyaSLDTreatmentStarSplit',
            'sourceRow': {k: row.get(k) for k in SOURCE_FIELDS}, 'proof': proof,
            'sourceNumberStyle': 'explicitStar' if nums[0].endswith('★') else 'legacyNumeric',
            'scryfallId': target['id'], 'finish': proof['finish']}


def resolve_hareruya_sld_star(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    entry = (resolutions or {}).get(sld_star_resolution_key(row))
    if entry is None: return None
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    proofs = build_sld_star_proofs(entry.get('cards') or [], entry.get('source', ''), entry.get('checkedAt', ''))
    candidates = [p for p in proofs.values() if hareruya_sld_star_evidence(row, p)]
    if len(candidates) != 1: return None, 'ambiguousPrint' if candidates else 'identityMismatch'
    proof = candidates[0]; target = proof['targetIdentity']
    return (target['set'], number(target['collector_number']), proof['finish']), ''


def revalidate_hareruya_sld_star_evidence(evidence, current_proof):
    if not isinstance(evidence, dict): return False
    rebuilt = hareruya_sld_star_evidence(evidence.get('sourceRow') or {}, current_proof)
    if not rebuilt or not isinstance(evidence.get('proof'), dict): return False
    def identity_only(proof): return {k: v for k, v in proof.items() if k not in ('source', 'sourceUpdatedAt')}
    return ({k: v for k, v in rebuilt.items() if k != 'proof'} == {k: v for k, v in evidence.items() if k != 'proof'}
            and identity_only(rebuilt['proof']) == identity_only(evidence['proof']))
