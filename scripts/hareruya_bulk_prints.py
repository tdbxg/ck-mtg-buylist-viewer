from hareruya_event_identity import (EventCatalog, GOLD_DIRECTORIES, event_number,
    event_source_required, event_descriptor, event_resolution_key, resolve_event_product,
    event_official_required, event_pair_evidence, revalidate_event_evidence, ck_event_finish,
    event_ck_index, event_ck_claims, event_physical_index, event_conflicting_claims,
    source_identity as event_source_identity)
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
from print_treatments import official_treatment_supported, STRICT_NAMED_TREATMENTS
from hareruya_sld_product_identity import (build_sld_exact_proofs, sld_exact_source_evidence,
    ck_sld_exact_matches, sld_exact_pair_evidence, sld_exact_ck_claims,
    sld_exact_resolution_key, resolve_sld_exact, revalidate_sld_exact_evidence,
    SOURCE_FIELDS as SLD_EXACT_SOURCE_FIELDS, sld_product_number, sld_exact_finish, sld_exact_source_fields, sld_product_evidence_required)

FIELDS = ("id", "name", "flavor_name", "printed_name", "oracle_id", "illustration_id", "frame", "secretLairAliasEvidence", "lang", "set", "collector_number", "layout", "type_line", "attraction_lights", "finishes", "promo_types", "oversized", "card_faces", "image_uris", "scryfall_uri")
FIELDS += ('border_color', 'frame_effects', 'full_art', 'textless')
FIELDS += ('digital', 'categoryOriginalSetName')
FIELDS += ('set_name', 'watermark')


def build_ck_foil_split_proofs(cards, source='', source_at=''):
    """Prove catalog splits of an ordinary print N into its foil-only N★.

    Exhaust the complete input before returning any proofs. Other suffixes,
    artwork variants, promo finishes and ambiguous records are not aliases.
    """
    from build_hareruya_opportunities import name_key
    from hareruya_rainbow_identity import build_rainbow_split_proofs, PRINT_FIELDS
    from hareruya_surge_identity import build_surge_split_proofs
    from hareruya_sld_star_identity import build_sld_star_proofs
    originals, foils = defaultdict(dict), defaultdict(dict)
    rainbow_records = []
    surge_records = []
    fields = ('id', 'name', 'oracle_id', 'illustration_id', 'frame', 'lang', 'set',
              'collector_number', 'finishes', 'promo_types', 'oversized')
    for card in cards:
        if card.get('set') == 'sld':
            rainbow_records.append({k: card.get(k) for k in (*PRINT_FIELDS, 'digital')})
        if card.get('set') == '40k':
            surge_records.append({k: card.get(k) for k in (*PRINT_FIELDS, 'digital')})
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
    result.update(build_surge_split_proofs(surge_records, source, source_at))
    result.update(build_sld_star_proofs(rainbow_records, source, source_at))
    return result


def repair_ck_foil_split(card, proofs):
    """Use a proven finish split without altering a CK quote or source ID."""
    from build_hareruya_opportunities import name_key, number, NON_ENGLISH
    from hareruya_rainbow_identity import METHOD as RAINBOW_METHOD, ck_rainbow_source_matches
    from hareruya_surge_identity import METHOD as SURGE_METHOD, ck_surge_source_matches
    from hareruya_sld_star_identity import METHOD as SLD_STAR_METHOD, ck_sld_star_source_matches
    proof = proofs.get(card.get('scryfallId'))
    if not proof or card.get('foil') is not True:
        return card
    original, target = proof.get('sourceIdentity', {}), proof.get('targetIdentity', {})
    # Revalidate the saved proof itself, rather than trusting a persisted flag.
    rebuilt = build_ck_foil_split_proofs(iter([original, target]), proof.get('source', ''), proof.get('sourceUpdatedAt', ''))
    if rebuilt.get(original.get('id')) != proof:
        return card
    if proof.get('method') in (SURGE_METHOD, SLD_STAR_METHOD):
        matches = ck_sld_star_source_matches if proof['method'] == SLD_STAR_METHOD else ck_surge_source_matches
        if not matches(card, proof):
            return card
        return {**card, 'sourceScryfallId': original['id'],
                'sourceCollectorNumber': card['collectorNumber'], 'sourceScryfallSet': card['scryfallSet'],
                'scryfallId': target['id'], 'collectorNumber': target['collector_number'], 'scryfallSet': target['set'],
                'ckIdentityRepairEvidence': proof}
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
    from hareruya_category_identity import (category_descriptor, category_resolution_key,
                                            build_category_set_names, with_category_set_name)
    from hareruya_surge_identity import (METHOD as SURGE_METHOD, hareruya_surge_evidence,
                                        surge_resolution_key)
    from hareruya_sld_star_identity import (METHOD as SLD_STAR_METHOD, hareruya_sld_star_evidence,
                                            sld_star_resolution_key)
    from hareruya_catalog_category_identity import (catalog_category_descriptor, catalog_category_required,
                                                    catalog_category_resolution_key)
    from hareruya_30a_identity import thirtieth_descriptor, thirtieth_resolution_key
    from hareruya_named_product_identity import (named_descriptor, named_resolution_key, named_source_scope,
                                                TARGET_SETS as NAMED_PRODUCT_SETS, ampersand_number_group)
    from hareruya_catalog_product_identity import (catalog_product_source_scope, catalog_product_descriptor,
        catalog_product_resolution_key, TARGET_SETS as CATALOG_PRODUCT_SETS)
    from hareruya_numbered_product_identity import (numbered_product_source_scope, numbered_product_descriptor,
        numbered_product_resolution_key, TARGET_SETS as NUMBERED_PRODUCT_SETS)
    from hareruya_promo_identity import CK_SET_SUFFIX_SETS
    import re
    wanted, targets, alias_targets, promo_targets = set(), [], set(), []
    category_targets = []
    directory_targets = []
    thirtieth_targets = []
    event_targets = []
    event_catalog = EventCatalog()
    numbered_product_targets = []
    catalog_product_targets = []
    named_targets = []
    for original_row in hareruya.get("items", []):
        row = repair_stored_title_names(original_row)
        if event_source_required(row):
            if event_descriptor(row): event_targets.append(row)
            continue
        if numbered_product_source_scope(row):
            desc = numbered_product_descriptor(row)
            if desc:
                wanted.add((desc['nameKey'], desc['set']))
                numbered_product_targets.append((row, desc))
            continue
        if catalog_product_source_scope(row):
            desc = catalog_product_descriptor(row)
            if desc:
                wanted.add((desc['nameKey'], desc['set']))
                catalog_product_targets.append((row, desc))
            continue
        if named_source_scope(row):
            desc = named_descriptor(row)
            if desc:
                wanted.add((desc['nameKey'], desc['set']))
                named_targets.append((row, desc))
            continue
        anniversary = thirtieth_descriptor(row)
        if anniversary:
            wanted.add((anniversary['nameKey'], anniversary['set']))
            thirtieth_targets.append((row, anniversary))
            continue
        if catalog_category_required(row):
            desc = catalog_category_descriptor(row)
            if desc:
                wanted.add((desc['nameKey'], desc['set']))
                directory_targets.append((row, desc))
            continue
        category = category_descriptor(row)
        if category:
            wanted.add((category['nameKey'], category['set']))
            category_targets.append((row, category))
            continue
        promo = hareruya_promo_descriptor(row)
        if promo:
            wanted.add((name_key(row.get('name')), promo['set']))
            promo_targets.append((row, promo['set']))
            continue
        match = re.fullmatch(r"([A-Z0-9]{2,5})(?:-(BF|BS|EX|SF|GF|MID|VOW))?", row.get("set", ""))
        if row.get("language") != "EN" or not match:
            continue
        if match[2] in ('SF', 'GF'):
            expected = {'40K-SF': 'surgefoil', 'UNF-GF': 'galaxyfoil'}.get(row['set'])
            if expected is None or hareruya_treatment(row.get('variation')) != expected:
                continue
        if match[2] in ('MID', 'VOW') and (row['set'] not in ('DBL-MID', 'DBL-VOW')
                or hareruya_treatment(row.get('variation')) != 'silverfoil'):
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
    numbered_product_groups = defaultdict(list)
    promo_number_groups = defaultdict(list)
    catalog_product_groups = defaultdict(list)
    named_list_groups = defaultdict(dict)
    ampersand_groups = defaultdict(dict)
    need_surge_catalog = any(code == '40k' for _, code in wanted)
    need_sld_catalog = any(code == 'sld' for _, code in wanted) or any(r.get('language') == 'EN' and r.get('set') == 'SLD' for r in hareruya.get('items', []))
    official_set_names = set()
    named_treatment_groups = defaultdict(set)
    for card in with_secret_lair_aliases(cards, alias_targets):
        event_catalog.add(card)
        if card.get('set') and card.get('set_name'):
            official_set_names.add((card['set'], card['set_name']))
        for treatment in STRICT_NAMED_TREATMENTS:
            if official_treatment_supported(card, treatment):
                named_treatment_groups[(card['set'], number(card.get('collector_number')), treatment)].add(card['id'])
        if not isinstance(card.get("finishes"), list) or not card.get("lang") or not card.get("set") or not card.get("collector_number"):
            raise ValueError("incomplete bulk print record; uniqueness cannot be established")
        if card.get("lang") != "en":
            continue
        if card.get('set') in NUMBERED_PRODUCT_SETS:
            numbered_product_groups[card['set']].append({k: card.get(k) for k in FIELDS})
        if card.get('set') in CK_SET_SUFFIX_SETS:
            promo_number_groups[(card['set'], number(card['collector_number']))].append({k: card.get(k) for k in FIELDS})
        if card.get('set') in CATALOG_PRODUCT_SETS:
            catalog_product_groups[card['set']].append({k: card.get(k) for k in FIELDS})
        if card.get('set') == 'plst' and str(card.get('collector_number', '')).split('-', 1)[0].lower() in NAMED_PRODUCT_SETS:
            named_list_groups[card['collector_number']][card['id']] = {k: card.get(k) for k in FIELDS}
        if card.get('set')=='pafr':
            ampersand_groups[ampersand_number_group(card.get('collector_number'))][card['id']] = {k: card.get(k) for k in FIELDS}
        keys = {(key, card.get("set")) for key in card_name_keys(card)} & wanted
        if not keys and not event_official_required(card) and not (need_surge_catalog and card.get('set') == '40k') and not (need_sld_catalog and card.get('set') == 'sld'):
            continue
        exact = {k:card.get(k) for k in FIELDS}
        exact["promo_types"] = card.get("promo_types") or []
        identities[card["id"]] = exact
        for key in keys:
            groups[key][card["id"]] = exact
    set_names = build_category_set_names({'set': code, 'set_name': name} for code, name in official_set_names)
    for exact in identities.values():
        updated = with_category_set_name(exact, set_names)
        exact.clear()
        exact.update(updated)
        for treatment in STRICT_NAMED_TREATMENTS:
            if official_treatment_supported(exact, treatment):
                exact['namedTreatmentUnique'] = {'complete': True, 'treatment': treatment,
                    'method': 'completeOfficialNumberTreatmentGroup',
                    'matchingIds': sorted(named_treatment_groups[(exact['set'], number(exact['collector_number']), treatment)])}
    event_catalog.finish()
    resolutions = {}
    for row in event_targets:
        group = event_catalog.group(row, source_at)
        resolutions[event_resolution_key(row)] = {**group, 'source': source,
            'sourceUpdatedAt': source_at, 'acquiredAt': at, 'method': 'completeOfficialEventProductGroup'}
        if len(group['cards']) == 1:
            exact = identities.get(group['cards'][0]['id'])
            if exact is not None: exact['hareruyaEventCandidates'] = group
    sld_exact_proofs = build_sld_exact_proofs(identities.values(), source, source_at)
    for sid, proof in sld_exact_proofs.items():
        identities[sid]['sldExactProof'] = proof
    for original_row in hareruya.get('items', []):
        if original_row.get('language') != 'EN' or original_row.get('set') != 'SLD':
            continue
        row = repair_stored_title_names(original_row)
        matches = [p for p in sld_exact_proofs.values() if sld_exact_source_evidence(row, p)]
        if len(matches) == 1:
            resolutions[sld_exact_resolution_key(row)] = {
                'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
                'checkedAt': source_at, 'complete': True, 'method': 'completeSLDExactNumberGroup',
                'cards': matches[0]['officialGroup']}
    split_proofs = build_ck_foil_split_proofs(iter(identities.values()), source, source_at)
    rainbow_by_number = defaultdict(list)
    surge_by_number = defaultdict(list)
    sld_star_by_number = defaultdict(list)
    for source_id, proof in split_proofs.items():
        identities[source_id]['ckFoilSplitEvidence'] = proof
        if proof['method'] == RAINBOW_METHOD:
            rainbow_by_number[number(proof['sourceIdentity']['collector_number'])].append(proof)
            identities[proof['targetIdentity']['id']]['hareruyaRainbowSplitEvidence'] = proof
        elif proof['method'] == SURGE_METHOD:
            surge_by_number[number(proof['sourceIdentity']['collector_number'])].append(proof)
            identities[proof['targetIdentity']['id']]['hareruyaSurgeSplitEvidence'] = proof
        elif proof['method'] == SLD_STAR_METHOD:
            sld_star_by_number[number(proof['sourceIdentity']['collector_number'])].append(proof)
            identities[proof['targetIdentity']['id']]['hareruyaSLDStarSplitEvidence'] = proof
    for row, code, finish in targets:
        key = resolution_key(row, code, finish)
        resolutions[key] = {"source":source, "sourceUpdatedAt":source_at, "acquiredAt":at,
                            "checkedAt":source_at, "complete":True, "method":"officialDefaultCardsBulk",
                            "cards":list(groups[(name_key(row.get("name")), code)].values())}
        if code == 'sld' and any(hareruya_sld_star_evidence(row, proof)
                for proof in sld_star_by_number.get(number(row.get('collectorNumber')), [])):
            resolutions[sld_star_resolution_key(row)] = {
                'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
                'checkedAt': source_at, 'complete': True, 'method': 'completeSLDNumberStarGroup',
                'cards': [c for c in identities.values() if c['set'] == 'sld'
                          and number(c['collector_number']) in
                          (number(row['collectorNumber']), number(row['collectorNumber']) + '*')]}
        if code == 'sld' and finish == 'foil' and any(
                hareruya_rainbow_evidence(row, proof)
                for proof in rainbow_by_number.get(number(row.get('collectorNumber')), [])):
            resolutions[rainbow_resolution_key(row)] = {
                'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
                'checkedAt': source_at, 'complete': True, 'method': 'completeSLDRainbowSplitGroup',
                'cards': list(groups[(name_key(row.get('name')), code)].values())}
        if code == '40k' and finish == 'surgefoil' and any(
                hareruya_surge_evidence(row, proof)
                for proof in surge_by_number.get(number(row.get('collectorNumber')), [])):
            # The complete 40K catalog, not a same-name projection, also
            # excludes rivals with the same collector but another name.
            resolutions[surge_resolution_key(row)] = {
                'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
                'checkedAt': source_at, 'complete': True, 'method': 'complete40KSurgeSplitGroup',
                'cards': [c for c in identities.values() if c['set'] == '40k'
                          and number(c['collector_number']) in
                          (number(row['collectorNumber']), number(row['collectorNumber']) + '*')]}
    for row, code in promo_targets:
        group = list(groups[(name_key(row.get('name')), code)].values())
        resolutions[promo_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'officialDefaultCardsPromoPrints',
            'cards': group}
        for exact in group:
            if exact['set'] in CK_SET_SUFFIX_SETS:
                exact['hareruyaPromoNumberCandidates'] = {'complete': True,
                    'cards': promo_number_groups[(exact['set'], number(exact['collector_number']))]}
        # A numberless PRE title cannot use one saved card as its own proof.
        # Keep the complete official name/event group, without recursive fields.
        if not hareruya_promo_descriptor(row)['collectorNumber']:
            projection = [{k: c.get(k) for k in FIELDS} for c in group]
            for exact in group:
                exact['hareruyaPromoCandidates'] = {'complete': True, 'cards': projection}
    for row, desc in category_targets:
        group = list(groups[(desc['nameKey'], desc['set'])].values())
        resolutions[category_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'completeOfficialCategoryNameGroup',
            'cards': group}
        projection = [{k: c.get(k) for k in FIELDS} for c in group]
        for exact in group:
            existing = {c['id']: c for c in exact.get('hareruyaCategoryCandidates', {}).get('cards', [])}
            existing.update({c['id']: c for c in projection})
            exact['hareruyaCategoryCandidates'] = {'complete': True, 'cards': list(existing.values())}
    for row, desc in directory_targets:
        group = list(groups[(desc['nameKey'], desc['set'])].values())
        resolutions[catalog_category_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'completeOfficialPinnedDirectoryNameGroup',
            'cards': group}
        projection = [{k: c.get(k) for k in FIELDS} for c in group]
        for exact in group:
            exact['hareruyaCatalogCategoryCandidates'] = {'complete': True, 'cards': projection}
    for row, desc in thirtieth_targets:
        group = list(groups[(desc['nameKey'], desc['set'])].values())
        resolutions[thirtieth_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'completeOfficial30ANameGroup', 'cards': group}
        projection = [{k: c.get(k) for k in FIELDS} for c in group]
        for exact in group:
            exact['hareruya30ACandidates'] = {'complete': True, 'cards': projection}
    for row, desc in numbered_product_targets:
        group = list(numbered_product_groups[desc['set']])
        resolutions[numbered_product_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at, 'checkedAt': source_at,
            'complete': True, 'method': 'completeOfficialNumberedProductSet', 'cards': group}
        for candidate in group:
            exact = identities.get(candidate['id'])
            if exact is not None: exact['hareruyaNumberedProductCandidates'] = {'complete': True, 'cards': group}
    for row, desc in catalog_product_targets:
        group = list(catalog_product_groups[desc['set']])
        resolutions[catalog_product_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'completeOfficialCatalogProductGroup', 'cards': group}
        for candidate in group:
            exact = identities.get(candidate['id'])
            if exact is not None: exact['hareruyaCatalogProductCandidates'] = {'complete': True, 'cards': group}
    for row, desc in named_targets:
        group = list((ampersand_groups[ampersand_number_group(desc['collectorNumber'])] if desc['set']=='pafr' else groups[(desc['nameKey'], desc['set'])]).values())
        resolutions[named_resolution_key(row)] = {
            'source': source, 'sourceUpdatedAt': source_at, 'acquiredAt': at,
            'checkedAt': source_at, 'complete': True, 'method': 'completeOfficialNamedProductGroup', 'cards': group}
        projection = [{k: c.get(k) for k in FIELDS} for c in group]
        for candidate in group:
            exact = identities.get(candidate['id'])
            if exact is None:continue
            exact['hareruyaNamedProductCandidates'] = {'complete': True, 'cards': projection}
            collector = exact['set'].upper() + '-' + exact['collector_number']
            exact['namedOtherProductCandidates'] = {'complete': True, 'cards': list(named_list_groups[collector].values())}
    return resolutions, identities
