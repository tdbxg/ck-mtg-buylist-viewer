"""Evidence-only SLD ordinary Rainbow Foil N -> N★ physical splits."""
import re
from collections import defaultdict

METHOD = 'officialSLDRainbowFoilStarSplit'
SHARED_PROMOS = frozenset({'poster', 'universesbeyond'})
PRINT_FIELDS = ('id', 'name', 'oracle_id', 'illustration_id', 'frame', 'lang', 'set',
                'collector_number', 'finishes', 'promo_types', 'oversized',
                'flavor_name', 'printed_name', 'card_faces', 'secretLairAliasEvidence',
                'layout', 'type_line', 'attraction_lights')
PRINT_FIELDS += ('border_color', 'frame_effects', 'full_art', 'textless')
SOURCE_FIELDS = ('productId', 'name', 'language', 'variation', 'set', 'collectorNumber', 'foil')


def printing_identity(card):
    identity = {k: card.get(k) for k in PRINT_FIELDS}
    # Missing optional set-valued fields mean no tags in the official API.
    # Source projections and raw cloud records must retain the same evidence.
    for field in ('promo_types', 'frame_effects'):
        identity[field] = sorted(set(card.get(field) or []))
    return identity


def build_rainbow_split_proofs(cards, source='', source_at=''):
    """Count all same-number rivals before checking the shared artwork."""
    from build_hareruya_opportunities import name_key, number
    groups = defaultdict(lambda: {'ordinary': {}, 'star': {}})
    for card in cards:
        if card.get('set') != 'sld' or card.get('lang') != 'en' or not card.get('id') or not card.get('name'):
            continue
        cn = str(card.get('collector_number') or '')
        if re.fullmatch(r'\d+', cn):
            side, base = 'ordinary', cn
        elif re.fullmatch(r'\d+★', cn):
            side, base = 'star', cn[:-1]
        else:
            continue
        groups[(number(base), name_key(card['name']))][side][card['id']] = card
    proofs = {}
    for sides in groups.values():
        if len(sides['ordinary']) != 1 or len(sides['star']) != 1:
            continue
        original, target = next(iter(sides['ordinary'].values())), next(iter(sides['star'].values()))
        old_types, new_types = set(original.get('promo_types') or []), set(target.get('promo_types') or [])
        if (original['id'] == target['id'] or original.get('oversized') or target.get('oversized')
                or original.get('finishes') != ['nonfoil'] or target.get('finishes') != ['foil']
                or not old_types <= SHARED_PROMOS or new_types != old_types | {'rainbowfoil'}
                or any(not original.get(k) or original.get(k) != target.get(k)
                       for k in ('oracle_id', 'illustration_id', 'frame'))
                or any(original.get(k) is None or target.get(k) is None or original[k] != target[k]
                       for k in ('border_color', 'full_art', 'textless'))
                or set(original.get('frame_effects') or []) != set(target.get('frame_effects') or [])):
            continue
        proofs[original['id']] = {
            'method': METHOD, 'sourceIdentity': printing_identity(original),
            'targetIdentity': printing_identity(target),
            'source': source, 'sourceUpdatedAt': source_at,
            'relation': 'uniqueSLDNumberAndStarSameNameOracleArtworkFrameOnlyRainbowFoilAdded'}
    return proofs


def valid_rainbow_proof(proof):
    if not isinstance(proof, dict) or proof.get('method') != METHOD:
        return False
    original, target = proof.get('sourceIdentity') or {}, proof.get('targetIdentity') or {}
    rebuilt = build_rainbow_split_proofs([original, target], proof.get('source', ''), proof.get('sourceUpdatedAt', ''))
    return rebuilt.get(original.get('id')) == proof


def ck_rainbow_source_matches(card, proof):
    from build_hareruya_opportunities import number, name_key, card_name_keys, NON_ENGLISH
    from secret_lair_identity import official_variation_aliases
    if not valid_rainbow_proof(proof) or card.get('foil') is not True:
        return False
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    if (card.get('scryfallId') != old['id'] or card.get('scryfallSet') != old['set']
            or number(card.get('collectorNumber')) != number(old['collector_number'])
            or name_key(card.get('name')) not in card_name_keys(old)
            or (card.get('ckName') and name_key(card['ckName']) not in card_name_keys(old))
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))):
        return False
    parts = [part.strip() for part in re.split(r'\s+-\s+', str(card.get('variation') or ''))]
    if not parts or parts[-1].casefold() not in {'foil', 'rainbow foil', 'traditional foil'}:
        return False
    if len(parts) == 1:
        return True
    if (len(parts) not in (2, 3) or not re.fullmatch(r'\d+[★*]?', parts[0])
            or number(parts[0]) not in {number(old['collector_number']), number(target['collector_number'])}):
        return False
    return len(parts) == 2 or parts[1].casefold() in {n.casefold() for n in official_variation_aliases(old)}


def ck_rainbow_pair_matches(card, proof):
    """Also validate a CK product already carrying the correct target SID."""
    from build_hareruya_opportunities import number
    if not valid_rainbow_proof(proof):
        return False
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    if card.get('scryfallId') == old['id']:
        return ck_rainbow_source_matches(card, proof)
    if (card.get('scryfallId') != target['id'] or card.get('scryfallSet') != target['set']
            or number(card.get('collectorNumber')) != number(target['collector_number'])):
        return False
    return ck_rainbow_source_matches({**card, 'scryfallId': old['id'], 'scryfallSet': old['set'],
                                      'collectorNumber': old['collector_number']}, proof)


def rainbow_resolution_key(row):
    from build_hareruya_opportunities import number, name_key
    return '|'.join(('rainbowSplit', str(row.get('set') or '').lower(),
                     number(row.get('collectorNumber')), name_key(row.get('name'))))


def hareruya_rainbow_evidence(row, proof):
    from build_hareruya_opportunities import number, names_match_print, without_names
    from print_treatments import hareruya_treatment
    if (not valid_rainbow_proof(proof) or row.get('language') != 'EN' or row.get('foil') is not True
            or row.get('set') != 'SLD' or hareruya_treatment(row.get('variation')) != 'foil'):
        return None
    old, target = proof['sourceIdentity'], proof['targetIdentity']
    markers = without_names(str(row.get('variation') or ''))
    if (('■ボーダーレス■' in markers and target['border_color'] != 'borderless')
            or ('■ショーケース■' in markers and 'showcase' not in (target.get('frame_effects') or []))
            or ('■フルアート■' in markers and target['full_art'] is not True)):
        return None
    nums = re.findall(r'\((\d+[A-Za-z★*-]*)\)', markers)
    if (len(nums) != 1 or not re.fullmatch(r'\d+', nums[0])
            or not number(row.get('collectorNumber')) or number(nums[0]) != number(row.get('collectorNumber'))
            or number(nums[0]) != number(old['collector_number'])
            or re.findall(r'\[([^\]]+)\]', markers) != ['SLD']
            or not names_match_print(row, old) or not names_match_print(row, target)):
        return None
    # Unknown process words remain disqualifying even after the Foil tag.
    tail = re.sub(r'【(?:EN|Foil)】|\(\d+\)|\[SLD\]|■(?:ボーダーレス|ショーケース|フルアート)■', '', markers)
    if not re.fullmatch(r'[\s/白青黒赤緑金茶無土地CMRUL]*', tail):
        return None
    return {'method': 'explicitHareruyaRainbowFoilStarSplit',
            'sourceRow': {k: row.get(k) for k in SOURCE_FIELDS}, 'proof': proof,
            'scryfallId': target['id'], 'finish': 'foil'}


def resolve_hareruya_rainbow(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now, number
    entry = (resolutions or {}).get(rainbow_resolution_key(row))
    if entry is None:
        return None
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    proofs = build_rainbow_split_proofs(entry.get('cards') or [], entry.get('source', ''), entry.get('checkedAt', ''))
    candidates = [proof for proof in proofs.values() if hareruya_rainbow_evidence(row, proof)]
    if len(candidates) != 1:
        return None, 'ambiguousPrint' if candidates else 'identityMismatch'
    target = candidates[0]['targetIdentity']
    return (target['set'], number(target['collector_number']), 'foil'), ''


def revalidate_hareruya_rainbow_evidence(evidence, current_proof):
    """Current proof must come from the complete catalog, never the saved flag."""
    if not isinstance(evidence, dict):
        return False
    rebuilt = hareruya_rainbow_evidence(evidence.get('sourceRow') or {}, current_proof)
    if not rebuilt or not isinstance(evidence.get('proof'), dict):
        return False
    # Source provenance differs between a published URL and a cloud file hash;
    # every physical identity and original source field must still be exact.
    def identity_only(proof):
        return {k: v for k, v in proof.items() if k not in ('source', 'sourceUpdatedAt')}
    return ({k: v for k, v in rebuilt.items() if k != 'proof'}
            == {k: v for k, v in evidence.items() if k != 'proof'}
            and identity_only(rebuilt['proof']) == identity_only(evidence['proof']))
