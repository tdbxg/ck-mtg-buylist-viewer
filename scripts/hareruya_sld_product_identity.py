"""Pinned physical SLD products; never infer printings from reused title numbers.

The existing numeric/star rules remain unchanged. Product pins are primary-source
evidence, not SKU overrides: complete current official groups and both current
shop records must independently agree before any price can be compared.
"""
import re
from collections import defaultdict
import hareruya_sld_exact_identity as ordinary
from hareruya_sld_product_pins import PRODUCT_PINS, OFFICIAL_ARCHIVE_SHA256

SOURCE_FIELDS = ordinary.SOURCE_FIELDS
CK_FIELDS = ordinary.CK_FIELDS
METHOD = 'officialPinnedSLDProduct'
PINNED_SOURCE_IDS = frozenset(pid for pin in PRODUCT_PINS.values() for pid in pin.get('bindings', {}))


def sld_product_evidence_required(row):
    """Absence of the current catalog cannot enable an ordinary-print fallback."""
    return (row.get('scryfallId') in PRODUCT_PINS
            or str(row.get('sourceProductId') or row.get('productId') or '') in PINNED_SOURCE_IDS)


def sld_product_number(value):
    from build_hareruya_opportunities import number
    match = re.fullmatch(r'IFIYW-0*(\d+)', str(value or ''), re.I)
    return 'IFIYW-' + str(int(match[1])) if match else number(value)


def _base(value):
    match = re.fullmatch(r'IFIYW-0*(\d+)([^\d].*)?', str(value or ''), re.I)
    return 'IFIYW-' + str(int(match[1])) if match else ordinary.sld_exact_base(value)


def _identity(card):
    # Image URLs independently bind the current Deadpool print to the visually
    # reviewed primary-source image. Other physical fields are never omitted.
    return {**ordinary.printing_identity(card), 'image_uris': card.get('image_uris')}


def build_sld_exact_proofs(cards, source='', source_at=''):
    cards = list(cards)
    proofs = ordinary.build_sld_exact_proofs(cards, source, source_at)
    groups, conflicts = defaultdict(dict), set()
    for card in cards:
        if card.get('set') != 'sld' or card.get('lang') != 'en':
            continue
        base, sid = _base(card.get('collector_number')), card.get('id')
        if not base:
            continue
        if not sid or (sid in groups[base] and _identity(groups[base][sid]) != _identity(card)):
            conflicts.add(base)
        groups[base][sid] = card
    for sid, pin in PRODUCT_PINS.items():
        base = _base(pin['targetIdentity']['collector_number'])
        found = groups.get(base, {})
        if base in conflicts or set(found) != {sid}:
            continue
        exact = found[sid]
        if not ordinary._physical(exact) or ordinary.printing_identity(exact) != pin['targetIdentity']:
            continue
        if pin['kind'] == 'deadpoolAlteredProduct':
            if any(b['officialImage']['url'] != (exact.get('image_uris') or {}).get('normal')
                   for b in pin['bindings'].values()):
                continue
            finishes = sorted({b['finish'] for b in pin['bindings'].values()})
        else:
            finishes = ['outofsightfoil']
        proofs[sid] = {'method': METHOD, 'kind': pin['kind'], 'baseNumber': base,
            'finish': finishes[0] if len(finishes) == 1 else None, 'finishes': finishes,
            'targetIdentity': _identity(exact), 'officialGroup': [_identity(exact)],
            'productEvidence': pin, 'pinOfficialArchiveSha256': OFFICIAL_ARCHIVE_SHA256,
            'source': source, 'sourceUpdatedAt': source_at}
    return proofs


def valid_sld_exact_proof(proof):
    if not isinstance(proof, dict):
        return False
    if proof.get('method') != METHOD:
        return ordinary.valid_sld_exact_proof(proof)
    target = proof.get('targetIdentity') or {}
    return build_sld_exact_proofs(proof.get('officialGroup') or [], proof.get('source', ''),
                                 proof.get('sourceUpdatedAt', '')).get(target.get('id')) == proof


def sld_exact_source_fields(evidence=None):
    proof = (evidence or {}).get('proof', evidence or {})
    return SOURCE_FIELDS + ('image',) if proof.get('kind') == 'deadpoolAlteredProduct' else SOURCE_FIELDS


def sld_exact_source_evidence(row, proof):
    from build_hareruya_opportunities import names_match_print, without_names
    if not isinstance(proof, dict) or proof.get('method') != METHOD:
        return ordinary.sld_exact_source_evidence(row, proof)
    if (not valid_sld_exact_proof(proof) or row.get('language') != 'EN' or row.get('set') != 'SLD'
            or not re.fullmatch(r'\d+', str(row.get('productId') or ''))):
        return None
    target = proof['targetIdentity']
    if not names_match_print(row, target):
        return None
    pin = proof['productEvidence']
    current = {k: row.get(k) for k in sld_exact_source_fields(proof)}
    if proof['kind'] == 'deadpoolAlteredProduct':
        binding = pin['bindings'].get(str(row.get('productId')))
        if not binding or current != binding['sourceRow']:
            return None
        finish = binding['finish']
    else:
        finish = 'outofsightfoil'
        title = without_names(str(row.get('variation') or ''))
        tag = 'Out of Sight・Foil'
        nums = re.findall(r'\(([^()]*)\)', title)
        styles = re.findall(r'■([^■]*)■', title)
        if (not row.get('productId') or row.get('foil') is not True
                or re.findall(r'【([^】]*)】', title) != ['EN', tag]
                or re.findall(r'\[([^\]]*)\]', title) != ['SLD'] or len(nums) != 1
                or sld_product_number(nums[0]) != proof['baseNumber']
                or sld_product_number(row.get('collectorNumber')) != proof['baseNumber']
                or len(styles) != len(set(styles))
                or not set(styles) <= {'ボーダーレス', 'ショーケース', 'フルアート'}):
            return None
        for style in styles:
            if not {'ボーダーレス': target['border_color'] == 'borderless',
                    'ショーケース': 'showcase' in target['frame_effects'],
                    'フルアート': target['full_art'] is True}[style]:
                return None
        tail = re.sub(r'【(?:EN|' + re.escape(tag) + r')】|\(\d+\)|\[SLD\]|■(?:ボーダーレス|ショーケース|フルアート)■', '', title)
        if not re.fullmatch(r'[\s/白青黒赤緑金茶無土地分CMRUL]*', tail):
            return None
    return {'method': METHOD, 'scryfallId': target['id'], 'finish': finish,
            'sourceRow': current, 'proof': proof, 'styleDifferences': []}


def sld_exact_finish(card, proof):
    from build_hareruya_opportunities import card_name_keys, name_key
    if not isinstance(proof, dict) or proof.get('method') != METHOD:
        return proof.get('finish') if isinstance(proof, dict) and ordinary.ck_sld_exact_matches(card, proof) else None
    if not valid_sld_exact_proof(proof):
        return None
    exact = proof['targetIdentity']
    if (not card.get('sku') or card.get('edition') != 'Secret Lair'
            or card.get('scryfallId') != exact['id'] or card.get('scryfallSet') != 'sld'
            or not card.get('ckName') or name_key(card.get('name')) not in card_name_keys(exact)
            or name_key(card['ckName']) not in card_name_keys(exact)
            or sld_product_number(card.get('collectorNumber')) != sld_product_number(exact['collector_number'])):
        return None
    variation = str(card.get('variation') or '')
    if proof['kind'] == 'deadpoolAlteredProduct':
        finish = {'Deadpool - Non-Foil': 'nonfoil', 'Deadpool - Foil': 'foil',
                  'Deadpool - Pool Party Foil': 'poolpartyfoil'}.get(variation)
    else:
        finish = 'outofsightfoil' if variation in {proof['baseNumber'] + ' - Foil',
                   proof['baseNumber'] + ' - Out of Sight Foil'} else None
    return finish if finish in proof['finishes'] and card.get('foil') is (finish != 'nonfoil') else None


def ck_sld_exact_matches(card, proof):
    return sld_exact_finish(card, proof) is not None


def sld_exact_pair_evidence(row, card, proof):
    evidence = sld_exact_source_evidence(row, proof)
    if not evidence or sld_exact_finish(card, proof) != evidence['finish']:
        return None
    return {**evidence, 'ckSource': {k: card.get(k) for k in CK_FIELDS}}


def sld_exact_ck_claims(card, proofs):
    old = {sid: p for sid, p in proofs.items() if p.get('method') != METHOD}
    claims = ordinary.sld_exact_ck_claims(card, old)
    for sid, proof in proofs.items():
        if proof.get('method') != METHOD:
            continue
        raw_claim = str(card.get('scryfallSet') or '').lower() == 'sld' and _base(card.get('collectorNumber')) == proof['baseNumber']
        if not raw_claim and card.get('scryfallId') != sid:
            continue
        if valid_sld_exact_proof(proof):
            claims.append((sid, 'target' if ck_sld_exact_matches(card, proof) else 'unknown'))
    return claims


def sld_exact_resolution_key(row):
    # Source PID is part of the reviewed Deadpool binding; the embedded original
    # set and number are deliberately retained and never globally stripped.
    if any(str(row.get('productId')) in p.get('bindings', {}) for p in PRODUCT_PINS.values()):
        return 'sldPinned|' + str(row.get('productId'))
    return ordinary.sld_exact_resolution_key(row)


def resolve_sld_exact(row, resolutions, at):
    from build_hareruya_opportunities import fresh, iso_now
    entry = (resolutions or {}).get(sld_exact_resolution_key(row))
    if entry is None:
        return None
    if entry.get('complete') is not True or not fresh(entry.get('checkedAt'), at or iso_now(), 168):
        return None, 'identityMissing'
    proofs = build_sld_exact_proofs(entry.get('cards') or [], entry.get('source', ''), entry.get('checkedAt', ''))
    matches = [(p, sld_exact_source_evidence(row, p)) for p in proofs.values()]
    matches = [(p, e) for p, e in matches if e]
    if len(matches) != 1:
        return None, 'ambiguousPrint' if matches else 'identityMismatch'
    proof, evidence = matches[0]
    return ('sld', sld_product_number(proof['targetIdentity']['collector_number']), evidence['finish']), ''


def revalidate_sld_exact_evidence(evidence, current_proof, row=None, card=None):
    if not isinstance(evidence, dict) or not valid_sld_exact_proof(current_proof):
        return False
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
