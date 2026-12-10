"""Read the official default-card bulk file, preserving exact print evidence."""

import gzip
import json
import re
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from hareruya_capture import timestamp
from hareruya_titles import repair_stored_title_names, title_names
from secret_lair_identity import embedded_print, with_secret_lair_aliases
from print_treatments import hareruya_treatment, ck_treatment, ck_print_number_conflict

FIELDS = ("id", "name", "flavor_name", "printed_name", "oracle_id", "illustration_id", "frame", "secretLairAliasEvidence", "lang", "set", "collector_number", "layout", "type_line", "attraction_lights", "finishes", "promo_types", "oversized", "card_faces", "image_uris", "scryfall_uri")
FIELDS += ('border_color', 'frame_effects', 'full_art', 'textless')


def build_ck_foil_split_proofs(cards, source='', source_at=''):
    """Prove catalog splits of an ordinary print N into its foil-only N★.

    Exhaust the complete input before returning any proofs. Other suffixes,
    artwork variants, promo finishes and ambiguous records are not aliases.
    """
    from build_hareruya_opportunities import name_key
    from hareruya_rainbow_identity import build_rainbow_split_proofs, PRINT_FIELDS
    originals, foils = defaultdict(dict), defaultdict(dict)
    rainbow_records = []
    fields = ('id', 'name', 'oracle_id', 'illustration_id', 'frame', 'lang', 'set',
              'collector_number', 'finishes', 'promo_types', 'oversized')
    for card in cards:
        if card.get('set') == 'sld':
            rainbow_records.append({k: card.get(k) for k in PRINT_FIELDS})
        if (card.get('lang') != 'en' or card.get('oversized') or card.get('promo_types')
                or not all(card.get(k) for k in ('id', 'name', 'oracle_id', 'illustration_id', 'frame', 'set'))):
            continue
        collector = str(card.get('collector_number') or '')
        finishes = card.get('finishes')
        star = re.fullmatch(r'(\d+)★', collector)
        if finishes == ['foil'] and star:
            base = star[1]
            destination = foils
        elif finishes == ['nonfoil'] and re.fullmatch(r'\d+', collector):
            base = collector
            destination = originals
        else:
            continue
        key = (card['set'], base, name_key(card['name']), card['oracle_id'], card['illustration_id'], card['frame'])
        destination[key][card['id']] = {k: card.get(k) for k in fields}
    result = {}
    for key, targets in foils.items():
        candidates = originals.get(key, {})
        if len(targets) != 1 or len(candidates) != 1:
            continue
        original, target = next(iter(candidates.values())), next(iter(targets.values()))
        if original['id'] == target['id']:
            continue
        result[original['id']] = {'method': 'officialOrdinaryFoilStarSplit',
            'sourceIdentity': original, 'targetIdentity': target,
            'source': source, 'sourceUpdatedAt': source_at,
            'relation': 'sameSetNameOracleArtworkFrameAndUniqueFoilOnlyStarCollector'}
    result.update(build_rainbow_split_proofs(rainbow_records, source, source_at))
    return result


def repair_ck_foil_split(card, proofs):
    """Use a proven finish split without altering a CK quote or source ID."""
    from build_hareruya_opportunities import name_key, number, NON_ENGLISH
    from hareruya_rainbow_identity import METHOD as RAINBOW_METHOD, ck_rainbow_source_matches
    proof = proofs.get(card.get('scryfallId'))
    if not proof or card.get('foil') is not True:
        return card
    original, target = proof.get('sourceIdentity', {}), proof.get('targetIdentity', {})
    # Revalidate the saved proof itself, rather than trusting a persisted flag.
    rebuilt = build_ck_foil_split_proofs(iter([original, target]), proof.get('source', ''), proof.get('sourceUpdatedAt', ''))
    if rebuilt.get(original.get('id')) != proof:
        return card
    rainbow = proof.get('method') == RAINBOW_METHOD
    if rainbow and not ck_rainbow_source_matches(card, proof):
        return card
    # The general CK conflict check tolerates legacy suffix omissions. This
    # proof covers only N -> N★, so an explicit N a/b/etc. cannot use it.
    explicit = re.match(r'^\s*(\d+[^\s]*)\s+-\s+', str(card.get('variation') or ''))
    if explicit and number(explicit[1]) not in {
            number(original['collector_number']), number(target['collector_number'])}:
        return card
    if (card.get('scryfallId') != original['id']
            or str(card.get('scryfallSet') or '').lower() != original['set']
            or number(card.get('collectorNumber')) != number(original['collector_number'])
            or (not rainbow and name_key(card.get('name')) != name_key(original['name']))
            or (not rainbow and card.get('ckName') and name_key(card['ckName']) != name_key(original['name']))
            or ck_treatment(card, original) != 'foil' or ck_print_number_conflict(card, original)
            or NON_ENGLISH.search(str(card.get('edition') or '') + ' ' + str(card.get('variation') or ''))):
        return card
    return {**card, 'sourceScryfallId': original['id'],
            'sourceCollectorNumber': card['collectorNumber'], 'sourceScryfallSet': card['scryfallSet'],
            'scryfallId': target['id'], 'collectorNumber': target['collector_number'], 'scryfallSet': target['set'],
            'ckIdentityRepairEvidence': proof}


def read_cards(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as handle:
        if ".jsonl" in str(path):
            for line in handle:
                if line.strip():
                    value = json.loads(line)
                    if not isinstance(value, dict) or not value.get("id"):
                        raise ValueError("invalid bulk card record")
                    yield value
        else:
            data = json.load(handle)
            if not isinstance(data, list):
                raise ValueError("invalid bulk card array")
            yield from data


def acquire(cache_dir, at):
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_path = cache_dir / "default-meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        path = cache_dir / meta.get("file", "missing")
        age = timestamp(at) - timestamp(meta.get("updated_at"))
        if meta.get("validated") is True and timedelta(0) <= age <= timedelta(hours=30) and path.is_file() and path.stat().st_size == meta.get("bytes"):
            return path, meta
    opener = build_opener(ProxyHandler({}))
    headers = {"User-Agent":"ck-mtg-buylist-viewer/1.0", "Accept":"application/json"}
    with opener.open(Request("https://api.scryfall.com/bulk-data", headers=headers), timeout=120) as response:
        catalog = json.load(response)
    record = next(r for r in catalog["data"] if r.get("type") == "default_cards")
    url = record.get("jsonl_download_uri") or record.get("download_uri")
    parsed = urlsplit(url or "")
    if parsed.scheme != "https" or parsed.hostname not in {"data.scryfall.io", "data.scryfall.com"}:
        raise ValueError("untrusted default-card download URL")
    age = timestamp(at) - timestamp(record.get("updated_at"))
    if not timedelta(0) <= age <= timedelta(hours=30):
        raise ValueError("default-card bulk metadata is stale")
    path = cache_dir / ("default.jsonl.gz" if record.get("jsonl_download_uri") else "default.json")
    temp = path.with_suffix(".download")
    try:
        with opener.open(Request(url, headers=headers), timeout=120) as response, temp.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    meta = {"file":path.name, "source":url, "updated_at":record["updated_at"], "acquiredAt":at, "bytes":path.stat().st_size, "validated":False}
    meta_path.write_text(json.dumps(meta) + "\n")
    return path, meta


def build_proofs(cards, hareruya, at, source, source_at):
    from build_hareruya_opportunities import SET_ALIASES, name_key, card_name_keys, resolution_key, without_names, number
    from hareruya_promo_identity import hareruya_promo_descriptor, promo_resolution_key
    from hareruya_rainbow_identity import (METHOD as RAINBOW_METHOD,
        hareruya_rainbow_evidence, rainbow_resolution_key)
    import re
    wanted, targets, alias_targets, promo_targets = set(), [], set(), []
    for original_row in hareruya.get("items", []):
        row = repair_stored_title_names(original_row)
        promo = hareruya_promo_descriptor(row)
        if promo:
            wanted.add((name_key(row.get('name')), promo['set']))
            promo_targets.append((row, promo['set']))
            continue
        match = re.fullmatch(r"([A-Z0-9]{2,5})(?:-(BF|BS|EX|SF|GF))?", row.get("set", ""))
        if row.get("language") != "EN" or not match:
            continue
        if match[2] in ('SF', 'GF'):
            expected = {'40K-SF': 'surgefoil', 'UNF-GF': 'galaxyfoil'}.get(row['set'])
            if expected is None or hareruya_treatment(row.get('variation')) != expected:
                continue
        code = SET_ALIASES.get(match[1], match[1].lower())
        try:
            embedded = embedded_print(row)
        except ValueError:
            continue
        if embedded:
            code = embedded[0]
        wanted.add((name_key(row.get("name")), code))
        if "【EN】" in row.get("variation", ""):
            try:
                full_name = title_names(row["variation"], "EN")["name"]
            except ValueError:
                full_name = ""
            if "//" in full_name:
                # These names only select records to buffer. An alias still
                # requires the official same-oracle SLD proof and a final
                # complete-title match on this exact physical printing.
                alias_targets.update((code, name) for name in
                                     [row.get("name"), *re.split(r"\s*//\s*", full_name)] if name)
            finish = hareruya_treatment(row["variation"])
            if finish:
                targets.append((row, code, finish))
    groups, identities = defaultdict(dict), {}
    for card in with_secret_lair_aliases(cards, alias_targets):
        if not isinstance(card.get("finishes"), list) or not card.get("lang") or not card.get("set") or not card.get("collector_number"):
            raise ValueError("incomplete bulk print record; uniqueness cannot be established")
        if card.get("lang") != "en":
            continue
        keys = {(key, card.get("set")) for key in card_name_keys(card)} & wanted
        if not keys:
            continue
        exact = {k:card.get(k) for k in FIELDS}
        exact["promo_types"] = card.get("promo_types") or []
        identities[card["id"]] = exact
        for key in keys:
            groups[key][card["id"]] = exact
    resolutions = {}
    split_proofs = build_ck_foil_split_proofs(iter(identities.values()), source, source_at)
    rainbow_by_number = defaultdict(list)
    for source_id, proof in split_proofs.items():
        identities[source_id]['ckFoilSplitEvidence'] = proof
        if proof['method'] == RAINBOW_METHOD:
            rainbow_by_number[number(proof['sourceIdentity']['collector_number'])].append(proof)
            identities[proof['targetIdentity']['id']]['hareruyaRainbowSplitEvidence'] = proof
    for row, code, finish in targets:
        key = resolution_key(row, code, finish)
        resolutions[key] = {"source":source, "sourceUpdatedAt":source_at, "acquiredAt":at,
                            "checkedAt":source_at, "complete":True, "method":"officialDefaultCardsBulk",
                            "cards":list(groups[(name_key(row.get("name")), code)].values())}
        if code == 'sld' and finish == 'foil' and any(
                hareruya_rainbow_evidence(row, proof)
                for proof in rainbow_by_number.get(number(row.get('collectorNumber')), [])):
            resolutions[rainbow_resolution_key(row)] = {
                'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
                'checkedAt': source_at, 'complete': True, 'method': 'completeSLDRainbowSplitGroup',
                'cards': list(groups[(name_key(row.get('name')), code)].values())}
    for row, code in promo_targets:
        resolutions[promo_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'officialDefaultCardsPromoPrints',
            'cards': list(groups[(name_key(row.get('name')), code)].values())}
    return resolutions, identities
