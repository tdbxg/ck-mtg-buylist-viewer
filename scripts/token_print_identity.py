"""Read explicit token print evidence without normalizing ordinary card names."""
import re


def english_name_with_japanese_token_label(block):
    """Recognize only a whole ASCII English name plus the literal token label."""
    match = re.fullmatch(r'([\x20-\x7e]+)トークン', str(block or '').strip())
    if not match:
        return None
    name = match[1].strip()
    if not name or '/' in name or not re.search(r'[A-Za-z]', name):
        return None
    return name + ' Token'


def has_explicit_japanese_token_label(title):
    return any(english_name_with_japanese_token_label(block) is not None
               for block in re.findall(r'《([^《》]+)》', str(title or '')))


def is_exact_english_token(card):
    if not (card.get('id') and card.get('set') and card.get('collector_number') and card.get('lang') == 'en'):
        return False
    token_type = lambda value: bool(re.match(r'^Token(?:\s|$)', str(value or '')))
    if card.get('layout') == 'token':
        return token_type(card.get('type_line'))
    faces = card.get('card_faces') or []
    # Reversible art may print the same token twice. Both face records must
    # independently confirm token type and the same named rules identity.
    return bool(card.get('layout') == 'reversible_card' and len(faces) == 2
                and all(face.get('layout') == 'token' and token_type(face.get('type_line')) for face in faces)
                and faces[0].get('oracle_id') and faces[0]['oracle_id'] == faces[1].get('oracle_id')
                and faces[0].get('name') and faces[0]['name'] == faces[1].get('name')
                and card.get('name') == ' // '.join(face['name'] for face in faces))


def token_print_evidence(card):
    if not is_exact_english_token(card):
        return None
    result = {key: card.get(key) for key in ('id', 'set', 'collector_number', 'lang', 'layout', 'type_line')}
    if card.get('layout') == 'reversible_card':
        result['faces'] = [{key: face.get(key) for key in ('name', 'oracle_id', 'layout', 'type_line')}
                           for face in card['card_faces']]
    return result


def token_print_name_aliases(card):
    """A shop's terminal 'Token' label is safe only on a proven token print.

    This adds an alias to the official record; it never edits shop names or
    quotes. Set, collector number, Scryfall ID, language and finish checks stay
    with the existing exact-print validator. Different-faced objects remain
    excluded; identical reversible token art requires two matching proofs.
    """
    if not is_exact_english_token(card):
        return []
    name = card['card_faces'][0]['name'] if card.get('layout') == 'reversible_card' else card.get('name')
    if (not isinstance(name, str) or not name or '//' in name
            or re.search(r'\btoken$', name, flags=re.IGNORECASE)):
        return []
    labelled = name + ' Token'
    aliases = [labelled]
    for field in ('flavor_name', 'printed_name'):
        alternate = card.get(field)
        if isinstance(alternate, str) and alternate and alternate != name:
            aliases.extend([alternate + ' // ' + labelled, labelled + ' // ' + alternate])
    return list(dict.fromkeys(aliases))
