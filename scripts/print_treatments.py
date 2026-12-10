"""Explicit physical treatments; a shared Scryfall ID does not merge finishes."""
import re

from secret_lair_identity import (official_variation_aliases, strip_official_variation_names,
                                  FOIL_ONLY_PROMOS)

EXPLICIT_NAMED_TREATMENTS = frozenset({
    'firstplacefoil', 'fracturefoil', 'manafoil', 'chocobotrackfoil', 'oilslick',
    'emblemfoil', 'facetfoil', 'dragonscalefoil', 'cosmicfoil', 'singularityfoil',
})
PRODUCT_PROVEN_TREATMENTS = frozenset({'doublerainbowfoil', 'outofsightfoil'})
# Builders must independently establish complete current official-number and
# current CK competitor groups before publishing these physical treatments.
STRICT_NAMED_TREATMENTS = EXPLICIT_NAMED_TREATMENTS | {'silverfoil', 'ripplefoil'}

SUPPORTED_TREATMENTS = frozenset({
    'nonfoil', 'foil', 'etched', 'halofoil', 'surgefoil', 'galaxyfoil',
    'confettifoil', 'raisedfoil', 'texturedfoil', 'neonink', 'gilded',
    'stepandcompleat', 'poolpartyfoil', 'gleaminggold', 'ripplefoil', 'silverfoil',
}) | EXPLICIT_NAMED_TREATMENTS | PRODUCT_PROVEN_TREATMENTS
supported_treatments = SUPPORTED_TREATMENTS
HARERUYA_TAGS = {
    'foil': 'foil', 'エッチング・foil': 'etched', 'ハロー・foil': 'halofoil',
    'サージ・foil': 'surgefoil', 'ギャラクシー・foil': 'galaxyfoil',
    'コンフェッティ・foil': 'confettifoil', 'レイズド・foil': 'raisedfoil',
    'テクスチャー・foil': 'texturedfoil', 'ネオンインク・foil': 'neonink',
    '箔押し・foil': 'gilded', 's&c・foil': 'stepandcompleat',
    'pool party・foil': 'poolpartyfoil',
    'リップル・foil': 'ripplefoil', '銀幕・foil': 'silverfoil',
    'ファーストプレイス・foil': 'firstplacefoil', 'フラクチャー・foil': 'fracturefoil',
    'マナ・foil': 'manafoil', 'チョコボトラック・foil': 'chocobotrackfoil',
    'オイルスリック・foil': 'oilslick', 'ロゴ入り版・foil': 'emblemfoil',
    'ファセット・foil': 'facetfoil', 'ドラゴンスケイル・foil': 'dragonscalefoil',
    'コズミック・foil': 'cosmicfoil', 'シンギュラリティ・foil': 'singularityfoil',
    'ダブルレインボウ・foil': 'doublerainbowfoil',
    'out of sight・foil': 'outofsightfoil',
}
CK_PATTERNS = {
    'etched': r'\b(?:foil[\s-]+etched|etched(?:[\s-]+foil)?)\b',
    'halofoil': r'\bhalo[\s-]+foil\b',
    'surgefoil': r'\bsurge[\s-]+foil\b',
    'galaxyfoil': r'\bgalaxy[\s-]+foil\b',
    'confettifoil': r'\bconfetti[\s-]+foil\b',
    'raisedfoil': r'\braised[\s-]+foil\b',
    'texturedfoil': r'\btextured[\s-]+foil\b',
    'neonink': r'\bneon[\s-]+ink[\s-]+foil\b',
    'gilded': r'\bgilded[\s-]+foil\b',
    'stepandcompleat': r'\bstep[\s-]+(?:and|&)[\s-]+compleat[\s-]+foil\b',
    'poolpartyfoil': r'\bpool[\s-]+party[\s-]+foil\b',
    'gleaminggold': r'\bgleaming[\s-]+gold[\s-]+foil\b',
    'ripplefoil': r'\bripple[\s-]+foil\b',
    'silverfoil': r'\bsilver(?:[\s-]+screen)?[\s-]+foil\b',
    'firstplacefoil': r'\bfirst[\s-]+place[\s-]+foil\b',
    'fracturefoil': r'\bfracture[\s-]+foil\b',
    'manafoil': r'\bmana[\s-]+foil\b',
    'chocobotrackfoil': r'\bchocobo[\s-]+track[\s-]+foil\b',
    'oilslick': r'\boil[\s-]+slick\b',
    'emblemfoil': r'\bemblem[\s-]+foil\b',
    'facetfoil': r'\bfacet[\s-]+foil\b',
    'dragonscalefoil': r'\bdragonscale[\s-]+foil\b',
    'cosmicfoil': r'\bcosmic[\s-]+foil\b',
    'singularityfoil': r'\bsingularity[\s-]+foil\b',
}
# Any remaining treatment, signing, numbering or source-specific variant must
# stay unaligned. A recognized finish never excuses another unknown marker.
UNSUPPORTED = re.compile(
    r'serial|signed|signature|etched|surge|textured|galaxy|gilded|confetti|fracture|'
    r'double.?rainbow|step.and.compleat|neon|halo|mana.?foil|ripple|silver.?foil|silver.?screen|リップル|銀幕|'
    r'raised|pool.party|out.of.sight|dazzle|oil.?slick|first.?place|chocobo.?track|emblem.?foil|facet.?foil|'
    r'dragonscale|cosmic|singularity|ファーストプレイス|フラクチャー|マナ・|チョコボトラック|オイルスリック|'
    r'ロゴ入り|ファセット|ドラゴンスケイル|コズミック|シンギュラリティ|'
    r'gleaming.?gold|headliner|きらめく黄金|ヘッドライナー|\b\d+\s*/\s*\d+\b|シリアル|サイン|エッチング|サージ|'
    r'テクスチャ|ギャラクシー|ダブルレインボウ|金箔|箔押し|ハロー|レイズド|'
    r'ドラフト・セットブースター|コレクター.*ブースター|prerelease|promopack|stamp|'
    r'プレリ|プロモ|記念|FNM|アリーナ|ジャッジ|ボックス|\bBOX\b|大判|エラーカード', re.I)
PROMO_TREATMENTS = {**{name: name for name in SUPPORTED_TREATMENTS - {'foil', 'nonfoil', 'etched', 'poolpartyfoil'}},
                    'textured': 'texturedfoil', 'dazzlefoil': 'poolpartyfoil'}

_NAMED_PROMOS = {
    'firstplacefoil': ({'firstplacefoil'}, {'boxtopper', 'boosterfun'}),
    'fracturefoil': ({'fracturefoil'}, {'japanshowcase', 'boosterfun', 'universesbeyond'}),
    'manafoil': ({'manafoil'}, {'boosterfun'}),
    'chocobotrackfoil': ({'chocobotrackfoil'}, {'universesbeyond', 'ffiv', 'ffv', 'ffvi', 'ffvii',
                        'ffviii', 'ffix', 'ffx', 'ffxi', 'ffxii', 'ffxiii', 'ffxiv', 'ffxv', 'ffxvi'}),
    'oilslick': ({'oilslick', 'raisedfoil'}, set()),
    'emblemfoil': ({'embossed'}, {'universesbeyond', 'boosterfun'}),
    'facetfoil': ({'facetfoil'}, set()),
    'dragonscalefoil': ({'dragonscalefoil'}, {'boosterfun'}),
    'cosmicfoil': ({'cosmicfoil'}, {'headliner', 'universesbeyond', 'boosterfun'}),
    'singularityfoil': ({'singularityfoil'}, {'headliner', 'poster', 'boosterfun'}),
}


def _strict_source_markers(markers):
    """New tags never excuse unknown styles, stamping or extra conditions."""
    if markers.count('【EN】') != 1:
        return False
    rest = markers.replace('【EN】', '')
    for style in ('ボーダーレス', 'ショーケース', 'フルアート', 'テキストレス'):
        token = f'■{style}■'
        if rest.count(token) > 1:
            return False
        rest = rest.replace(token, '')
    rest = re.sub(r'^\s*\(\d+[A-Za-z★*]*\)', '', rest)
    rest = re.sub(r'^\s*(?:/\s*)?\[[A-Z0-9]{2,5}(?:-BF)?\]', '', rest)
    return bool(re.fullmatch(r'\s*(?:(?:[白青黒赤緑金茶無]|土地)[CURM]?)?\s*', rest))


def _named_ck_markers_match(card, exact, treatment, markers):
    if (not exact or exact.get('id') != card.get('scryfallId')
            or not official_treatment_supported(exact, treatment)
            or not named_ck_names_match(card, exact)):
        return False
    if re.search(r'japanese|\bJPN\b|chinese|korean|phyrexian|german|french|italian|spanish|portuguese|russian|foreign',
                 str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''), re.I):
        return False
    canonical = lambda n: (str(n or '').lower().replace('★', '*').lstrip('0') or '0')
    if (str(card.get('scryfallSet') or '').lower() != exact.get('set')
            or not card.get('collectorNumber')
            or canonical(card['collectorNumber']) != canonical(exact.get('collector_number'))):
        return False
    prefix = re.match(r'^\s*(\d+[A-Za-z★*]?)\s*-\s*', markers)
    if prefix:
        if canonical(prefix[1]) != canonical(exact.get('collector_number')):
            return False
        markers = markers[prefix.end():]
    styles = (
        (r'\bjapan\s+showcase\b', 'japanshowcase' in (exact.get('promo_types') or [])
         and 'showcase' in (exact.get('frame_effects') or [])),
        (r'\bborderless\b', exact.get('border_color') == 'borderless'),
        (r'\bfull\s+art\b', exact.get('full_art') is True),
        (r'\btextless\b', exact.get('textless') is True),
    )
    for pattern, supported in styles:
        occurrences = re.findall(pattern, markers, re.I)
        if len(occurrences) > 1 or occurrences and not supported:
            return False
        markers = re.sub(pattern, '', markers, flags=re.I)
    return bool(re.fullmatch(r'[\s-]*', markers))


def scryfall_finish(treatment):
    if treatment not in SUPPORTED_TREATMENTS:
        return None
    return treatment if treatment in ('foil', 'nonfoil', 'etched') else 'foil'


def dbl_silver_print(exact):
    """DBL booster cards have one named foil process, corroborated by Wizards.

    https://magic.wizards.com/en/news/feature/innistrad-double-feature-product-overview-2021-11-15
    This product rule does not classify any other set's generic foil.
    """
    return bool(exact and exact.get('set') == 'dbl' and exact.get('lang') == 'en'
                and not exact.get('oversized') and not exact.get('promo_types')
                and re.fullmatch(r'\d+', str(exact.get('collector_number') or ''))
                and 1 <= int(exact['collector_number']) <= 534
                and set(exact.get('finishes') or []) == {'foil', 'nonfoil'})


def dbl_product_evidence(exact):
    if not dbl_silver_print(exact):
        return None
    return {'method': 'officialDBLBoosterSilverScreenFoil', 'officialSet': 'dbl',
            'collectorNumber': exact['collector_number'], 'treatment': 'silverfoil',
            'source': 'https://magic.wizards.com/en/news/feature/innistrad-double-feature-product-overview-2021-11-15',
            'scope': 'DBL booster cards 1-534; the product foil slot is Silver screen foil'}


def named_ck_names_match(card, exact):
    from build_hareruya_opportunities import card_name_keys, name_key
    names = card_name_keys(exact)
    return bool(card.get('name') and card.get('ckName')
                and name_key(card['name']) in names and name_key(card['ckName']) in names)


def hareruya_treatment(title):
    """Read one explicit EN finish, ignoring only quoted card-name blocks."""
    markers = re.sub(r'《[^》]*》', '', str(title or ''))
    if set(re.findall(r'【(EN|JP)】', markers)) != {'EN'}:
        return None
    tags = re.findall(r'【([^】]+)】', markers)
    finish_tags = [tag for tag in tags if tag != 'EN']
    if len(finish_tags) > 1:
        return None
    if finish_tags:
        treatment = HARERUYA_TAGS.get(finish_tags[0].lower())
        if treatment is None:
            return None
        markers = markers.replace('【' + finish_tags[0] + '】', '')
    else:
        treatment = 'nonfoil'
    if '■きらめく黄金■' in markers:
        if treatment != 'foil' or markers.count('■きらめく黄金■') != 1:
            return None
        treatment = 'gleaminggold'
        markers = markers.replace('■きらめく黄金■', '').replace('(ヘッドライナー)', '')
    if UNSUPPORTED.search(markers) or re.search(r'\bfoil\b', markers, re.I):
        return None
    if treatment in EXPLICIT_NAMED_TREATMENTS | PRODUCT_PROVEN_TREATMENTS and not _strict_source_markers(markers):
        return None
    return treatment


def ck_treatment(card, exact=None):
    """Require one CK treatment; exact official name aliases are not markers."""
    aliases = official_variation_aliases(exact) if exact and exact.get('id') == card.get('scryfallId') else []
    markers = strip_official_variation_names(card.get('variation', ''), aliases)
    # Wizards renamed Rainbow Foil to Traditional Foil without changing the
    # treatment. This never normalizes Double Rainbow, which is distinct.
    # https://secretlair-support.wizards.com/hc/en-us/articles/45369886769300-About-Secret-Lair-FAQ
    if re.search(r'\bdouble[\s-]*rainbow\b', markers, re.I):
        return None
    markers = re.sub(r'\brainbow[\s-]+foil\b', 'Foil', markers, flags=re.I)
    anchored = bool(exact and exact.get('id') == card.get('scryfallId') and exact.get('lang') == 'en')
    if anchored and card.get('foil') is True and dbl_silver_print(exact):
        canonical = lambda n: str(n or '').lstrip('0') or '0'
        if (named_ck_names_match(card, exact)
                and card.get('scryfallSet') == 'dbl' and card.get('edition') == 'Innistrad: Double Feature'
                and canonical(card.get('collectorNumber')) == canonical(exact['collector_number'])
                and (not markers or (re.fullmatch(r'\d+', markers)
                    and canonical(markers) == canonical(exact['collector_number'])))):
            return 'silverfoil'
    # Product/event descriptors are not new foil processes. Every descriptor
    # below is corroborated by this exact official physical print's metadata.
    if anchored:
        promos = set(exact.get('promo_types') or [])
        descriptors = (
            (r'\bstore[\s-]+championship[\s-]+foil\b', exact.get('set') == 'sch' or 'storechampionship' in promos),
            (r'\b(?:BFZ|OGW)[\s-]+expeditions[\s-]+foil\b', exact.get('set') == 'exp' and exact.get('finishes') == ['foil']),
            (r'\bstarter[\s-]+kit[\s-]+foil\b', 'starterdeck' in promos or exact.get('finishes') == ['foil']),
            (r'\bgen[\s-]+con[\s-]+foil\b', 'convention' in promos),
            (r'\bduskmourn[\s-]+nightmare[\s-]+bundle[\s-]+promo[\s-]+foil\b',
             exact.get('set') in ('dsk', 'dsc') and 'bundle' in promos),
        )
        for pattern, supported in descriptors:
            if supported:
                markers = re.sub(pattern, 'Foil', markers, flags=re.I)
        # Attraction lights such as 2/4/6 are a printing property, not a
        # serialized fraction. Only the full official light sequence masks it.
        lights = exact.get('attraction_lights')
        fractions = list(re.finditer(r'(?<!\w)\d+(?:/\d+)+(?!\w)', markers))
        if ('Attraction' in str(exact.get('type_line') or '') and isinstance(lights, list)
                and lights and all(type(x) is int and 1 <= x <= 6 for x in lights)
                and len(fractions) == 1
                and [int(n) for n in fractions[0][0].split('/')] == lights):
            start, end = fractions[0].span()
            markers = markers[:start] + ' ' + markers[end:]
    # These are explicit descriptions of ordinary foil, not additional foil
    # processes. Product-specific deck wording requires the exact official
    # printing's corresponding metadata; no SKU whitelist is involved.
    markers = re.sub(r'\btraditional[\s-]+foil\b', 'Foil', markers, flags=re.I)
    deck_pattern = r'\bplaneswalker[\s-]+deck[\s-]+foil\b'
    if re.search(deck_pattern, markers, re.I):
        if (not exact or exact.get('id') != card.get('scryfallId') or exact.get('lang') != 'en'
                or 'planeswalkerdeck' not in (exact.get('promo_types') or [])):
            return None
        markers = re.sub(deck_pattern, 'Foil', markers, flags=re.I)
    found = []
    for treatment, pattern in CK_PATTERNS.items():
        occurrences = re.findall(pattern, markers, re.I)
        if len(occurrences) > 1:
            return None
        if occurrences:
            found.append(treatment)
            markers = re.sub(pattern, '', markers, flags=re.I)
    if (found == ['gleaminggold'] and anchored
            and 'gleaminggold' in (exact.get('promo_types') or [])
            and 'headliner' in (exact.get('promo_types') or [])):
        markers = re.sub(r'\bheadliner\b', '', markers, flags=re.I)
    if len(found) > 1 or UNSUPPORTED.search(markers):
        return None
    ordinary = re.findall(r'\b(?:non[\s-]?foil|foil)\b', markers, re.I)
    if found:
        etched_legacy_boolean = (found == ['etched'] and card.get('foil') is False and anchored
                                 and 'etched' in (exact.get('finishes') or []))
        if ordinary or not (card.get('foil') is True or etched_legacy_boolean):
            return None
        if found[0] in EXPLICIT_NAMED_TREATMENTS:
            return found[0] if _named_ck_markers_match(card, exact, found[0], markers) else None
        if found[0] in ('ripplefoil', 'silverfoil'):
            if anchored and not named_ck_names_match(card, exact):
                return None
            # These new processes accept only explicit, corroborated frame
            # descriptors. "Unknown Silver Foil" is still an unknown rival.
            rest = re.sub(r'^\s*\d+[A-Za-z★*]?\s*-?\s*', '', markers)
            styles = [(r'\bscroll\s+showcase\b', bool(exact and 'showcase' in (exact.get('frame_effects') or []))),
                      (r'\bborderless\b', bool(exact and exact.get('border_color') == 'borderless')),
                      (r'\bextended\s+art\b', bool(exact and 'extendedart' in (exact.get('frame_effects') or [])))]
            for pattern, supported in styles:
                if supported:
                    rest = re.sub(pattern, '', rest, flags=re.I)
            if not re.fullmatch(r'[\s-]*', rest):
                return None
        return found[0]
    if len(ordinary) > 1:
        return None
    if ordinary:
        # Unknown modifiers such as "Quantum Foil" are not ordinary foil.
        # CK's ordinary finish is a standalone marker after punctuation.
        if re.search(r'\b(?!non\b)[a-z]+\s+foil\b', markers, re.I):
            return None
        stated = 'nonfoil' if ordinary[0].lower().startswith('non') else 'foil'
        if card.get('foil') is not (stated == 'foil'):
            return None
        return stated
    return 'foil' if card.get('foil') is True else 'nonfoil' if card.get('foil') is False else None


def ck_print_number_conflict(card, exact):
    """Prove a CK numeric variation names a different physical printing.

    Only an explicit leading collector followed by ' - ' can contradict the
    same linked official SID. Unknown labels, light patterns and SKU numbers
    are never used to discard an ambiguous candidate.
    """
    if not exact or exact.get('id') != card.get('scryfallId') or exact.get('lang') != 'en':
        return False
    prefix = re.match(r'^\s*(\d+[a-zA-Z★*]?)\s+-\s+', str(card.get('variation') or ''))
    canonical = lambda x: (str(x or '').lower().replace('★', '*').lstrip('0') or '0')
    official = str(exact.get('collector_number') or '')
    if not prefix or not re.fullmatch(r'\d+[a-zA-Z★*]?', official):
        return False
    stored = card.get('collectorNumber')
    if stored is not None and canonical(stored) != canonical(official):
        return False
    if card.get('scryfallSet') and card['scryfallSet'].lower() != exact.get('set'):
        return False
    # CK descriptions can omit a star/letter suffix. Suffix-only differences
    # therefore cannot prove a separate printing; keep those rivals uncertain.
    # A different numeric body, e.g. 477 versus 26, is an explicit conflict.
    return int(re.match(r'\d+', prefix[1])[0]) != int(re.match(r'\d+', official)[0])


def official_treatment_supported(exact, treatment):
    """Official print must support the finish and contradict no explicit type."""
    finish = scryfall_finish(treatment)
    if (not exact or not finish or exact.get('lang') != 'en' or exact.get('oversized')
            or finish not in (exact.get('finishes') or [])):
        return False
    # A generic foil / rainbowfoil record cannot establish the product's
    # Double Rainbow process. Only the separately validated product proof can.
    if treatment in PRODUCT_PROVEN_TREATMENTS:
        return False
    if treatment in EXPLICIT_NAMED_TREATMENTS:
        required, extra = _NAMED_PROMOS[treatment]
        promos = set(exact.get('promo_types') or [])
        return bool(exact.get('digital') is False and exact.get('oversized') is False
                    and set(exact.get('finishes') or []) == {'foil'}
                    and required <= promos <= required | extra
                    and (treatment != 'emblemfoil' or exact.get('set') == 'rex'))
    if treatment == 'foil' and exact.get('set') == 'rex' and 'embossed' in (exact.get('promo_types') or []):
        return False
    if treatment == 'gleaminggold' and 'gleaminggold' not in (exact.get('promo_types') or []):
        return False
    if treatment == 'ripplefoil' and 'ripplefoil' not in (exact.get('promo_types') or []):
        return False
    if treatment == 'silverfoil' and 'silverfoil' not in (exact.get('promo_types') or []) and not dbl_silver_print(exact):
        return False
    if treatment == 'foil' and dbl_silver_print(exact):
        return False
    for raw in exact.get('promo_types') or []:
        promo = str(raw).lower()
        if promo == 'headliner' and treatment == 'gleaminggold':
            continue
        # Foil-only metadata on a record that explicitly also offers nonfoil
        # does not change the nonfoil printing. Ordinary rainbowfoil is not
        # a double-rainbow treatment and retains its prior ordinary behavior.
        if treatment == 'nonfoil' and promo in FOIL_ONLY_PROMOS | set(PROMO_TREATMENTS) | {'rainbowfoil'}:
            continue
        typed = PROMO_TREATMENTS.get(promo)
        if typed:
            if treatment != 'nonfoil' and typed != treatment:
                return False
        elif UNSUPPORTED.search(promo):
            return False
    return True
