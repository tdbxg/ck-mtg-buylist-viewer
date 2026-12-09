"""Keep Secret Lair physical printings distinct while reading official names.

Aliases are derived from English Scryfall records, never card-name guesses.
SLP, SLD, SLZ and the other physical set codes remain separate throughout.
"""
import re
from collections import defaultdict

SETS = frozenset({'sld', 'slp', 'slz', 'slc', 'slu', 'slx'})
# These metadata flags describe a foil treatment on records which may also
# explicitly offer a nonfoil printing. They do not make that nonfoil special.
FOIL_ONLY_PROMOS = frozenset({'galaxyfoil', 'surgefoil', 'halofoil',
                              'confettifoil', 'fracturefoil', 'manafoil'})


def official_variation_aliases(card):
    """Literal alternate names printed on this exact English record only.

    Rules names and inferred cross-print aliases are deliberately excluded:
    these literals only stop an alternate name such as 'Galaxy Sword' from
    being mistaken for a treatment marker in a CK variation description.
    """
    if not card or card.get('lang') != 'en':
        return []
    names = [record.get(field) for record in [card, *(card.get('card_faces') or [])]
             for field in ('flavor_name', 'printed_name')]
    return sorted({name.strip() for name in names if isinstance(name, str) and name.strip()},
                  key=lambda value: (-len(value), value))


def strip_official_variation_names(variation, aliases):
    """Mask complete official alternate-name literals, retaining other text."""
    text = str(variation or '')
    names = sorted({name for name in aliases if isinstance(name, str) and name},
                   key=lambda value: (-len(value), value))
    if not names:
        return text
    pattern = r'(?<!\w)(?:' + '|'.join(re.escape(name) for name in names) + r')(?!\w)'
    return re.sub(pattern, ' ', text, flags=re.IGNORECASE)


def _printed_names(card):
    printed = card.get('printed_name')
    if isinstance(printed, str) and printed.strip():
        return printed, []
    faces = card.get('card_faces') or []
    if (len(faces) > 1 and all(isinstance(face.get('printed_name'), str)
                             and face['printed_name'].strip() for face in faces)
            and ' // '.join(str(face.get('name') or '') for face in faces) == card.get('name')):
        names = [face['printed_name'] for face in faces]
        return ' // '.join(names), names
    return None, []


def printed_name_aliases(card):
    """Exact English print names, plus explicitly proven paired reprint names."""
    if card.get('lang') != 'en':
        return []
    names = []
    family = card.get('set') in SETS
    printed, faces = _printed_names(card) if family else (None, [])
    if printed:
        names.extend([printed, *faces])
        if card.get('name') and printed != card['name']:
            names.extend([card['name'] + ' // ' + printed,
                          printed + ' // ' + card['name']])
    card_faces = (card.get('card_faces') or []) if family else []
    for face in card_faces:
        if face.get('name') and face.get('flavor_name'):
            names.extend([face['flavor_name'] + ' // ' + face['name'],
                          face['name'] + ' // ' + face['flavor_name']])
    if len(card_faces) > 1 and all(face.get('name') and face.get('flavor_name') for face in card_faces):
        canonical_faces = [face['name'] for face in card_faces]
        flavor_faces = [face['flavor_name'] for face in card_faces]
        canonical, flavors = ' // '.join(canonical_faces), ' // '.join(flavor_faces)
        names.extend([flavors, flavors + ' // ' + canonical, canonical + ' // ' + flavors])
        # Reversible art can repeat the same rules name on both sides. Only
        # that explicit equality allows the shop's one-name spelling; distinct
        # DFC faces never collapse into their first face.
        if len(set(canonical_faces)) == 1:
            unique_flavors = ' // '.join(dict.fromkeys(flavor_faces))
            names.extend([unique_flavors + ' // ' + canonical_faces[0],
                          canonical_faces[0] + ' // ' + unique_flavors])
    for evidence in card.get('secretLairAliasEvidence') or []:
        if (evidence.get('method') == 'sameOraclePrintedEnglishName'
                and evidence.get('oracleId') == card.get('oracle_id')
                and evidence.get('canonicalName') == card.get('name')
                and evidence.get('targetSet') == card.get('set')
                and evidence.get('targetScryfallId') == card.get('id')
                and evidence.get('sourceSet') == 'sld'
                and evidence.get('sourceScryfallId') and evidence.get('sourceCollectorNumber')
                and isinstance(evidence.get('printedName'), str) and evidence['printedName']):
            names.extend([card['name'] + ' // ' + evidence['printedName'],
                          evidence['printedName'] + ' // ' + card['name']])
    return list(dict.fromkeys(names))


def with_secret_lair_aliases(cards, alias_targets=()):
    """Buffer the Secret Lair family and explicitly requested reprint names.

    A title can include its physical name and the earlier Universes Beyond
    printed name. Only a matching English SLD oracle identity establishes that
    pairing; its set, number and finish never transfer. Unrelated cards stream
    through immediately, without buffering the full bulk catalogue.
    """
    targets = {(str(code).lower(), name) for code, name in alias_targets
               if isinstance(code, str) and isinstance(name, str) and code and name}
    secret = []
    aliases = defaultdict(dict)
    for card in cards:
        targeted = (card.get('set'), card.get('name')) in targets
        if card.get('set') not in SETS and not targeted:
            yield card
            continue
        secret.append(card)
        printed, faces = _printed_names(card)
        if (card.get('set') == 'sld' and card.get('lang') == 'en'
                and card.get('oracle_id') and card.get('name')
                and printed and printed != card['name']
                and card.get('id') and card.get('collector_number')):
            evidence = {'method': 'sameOraclePrintedEnglishName',
                        'oracleId': card['oracle_id'], 'canonicalName': card['name'],
                        'printedName': printed, 'sourceScryfallId': card['id'],
                        'sourceSet': card['set'], 'sourceCollectorNumber': card['collector_number'],
                        'sourceUrl': card.get('scryfall_uri'),
                        'printedNameSource': 'cardFaces' if faces else 'printed_name'}
            if faces: evidence['sourcePrintedFaces'] = faces
            aliases[(card['oracle_id'], card['name'])].setdefault(printed, evidence)
    for card in secret:
        evidence = aliases.get((card.get('oracle_id'), card.get('name')), {})
        targeted = (card.get('set'), card.get('name')) in targets
        if (card.get('set') == 'slx' or targeted) and card.get('lang') == 'en' and evidence:
            yield {**card, 'secretLairAliasEvidence': [
                {**item, 'targetSet': card['set'], 'targetScryfallId': card['id']}
                for item in evidence.values()]}
        else:
            yield card


def embedded_print(row):
    """Read an explicit original-set number in a Secret Lair reprint title.

    For example, the official category [SLD] can contain '(NCC-382)'. This is
    evidence for NCC #382, not SLD #382. The caller must still verify that
    physical printing, name, language and finish independently against Scryfall.
    """
    if str(row.get('set') or '').upper() != 'SLD':
        return None
    title = str(row.get('variation') or '')
    markers = re.sub(r'《[^》]*》', '', title)
    matches = re.findall(r'\(([A-Z0-9]{2,5})-(\d+[A-Za-z★*]?)\)', markers)
    if not matches:
        return None
    if len(matches) != 1 or re.findall(r'\[([^\]]+)\]', title) != ['SLD']:
        raise ValueError('Conflicting Secret Lair original-print markers')
    code, collector = matches[0]
    if code.lower() in SETS:
        # Do not turn a set alias into a guessed family-wide correspondence.
        raise ValueError('Secret Lair family marker needs explicit set review')
    canonical = lambda value: (str(value).lower().replace('★', '*').lstrip('0') or '0')
    ordinary_numbers = re.findall(r'\((\d+[A-Za-z★*]?)\)', markers)
    if any(canonical(value) != canonical(collector) for value in ordinary_numbers):
        raise ValueError('Conflicting explicit collector numbers in original-print title')
    stored = str(row.get('collectorNumber') or '')
    stored_number = stored.removeprefix(code + '-')
    if stored and canonical(stored_number) != canonical(collector):
        raise ValueError('Stored collector conflicts with original-print title')
    return code.lower(), collector


def incompatible_promo(card, finish, special_pattern):
    """Retain special-print rejection except explicitly nonfoil SL treatments."""
    allow_nonfoil = (card.get('set') in SETS and card.get('lang') == 'en'
                     and finish == 'nonfoil' and 'nonfoil' in (card.get('finishes') or []))
    return any(special_pattern.search(str(value)) and not (
        allow_nonfoil and str(value).lower() in FOIL_ONLY_PROMOS)
        for value in card.get('promo_types') or [])
