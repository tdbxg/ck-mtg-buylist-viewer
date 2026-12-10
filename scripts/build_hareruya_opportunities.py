from hareruya_event_identity import (EventCatalog, GOLD_DIRECTORIES, event_number,
    event_source_required, event_descriptor, event_resolution_key, resolve_event_product,
    event_official_required, event_pair_evidence, revalidate_event_evidence, ck_event_finish,
    event_ck_index, event_ck_claims, event_physical_index, event_conflicting_claims,
    source_identity as event_source_identity)
from hareruya_sld_product_identity import (build_sld_exact_proofs, sld_exact_source_evidence,
    ck_sld_exact_matches, sld_exact_pair_evidence, sld_exact_ck_claims,
    sld_exact_resolution_key, resolve_sld_exact, revalidate_sld_exact_evidence,
    SOURCE_FIELDS as SLD_EXACT_SOURCE_FIELDS, sld_product_number, sld_exact_finish, sld_exact_source_fields, sld_product_evidence_required)
"""Maintain exact-print EN/NM CK retail-to-Hareruya buy-price opportunities."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import gzip
import json
from pathlib import Path
import re
import time
from threading import Event
import unicodedata
from urllib.parse import urlencode, urljoin
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from hareruya_capture import timestamp
from hareruya_movements import SOURCES, epoch
from hareruya_titles import title_names, repair_stored_title_names
from secret_lair_identity import (printed_name_aliases, embedded_print, incompatible_promo,
                                  official_variation_aliases, strip_official_variation_names)
from token_print_identity import (token_print_name_aliases, is_exact_english_token,
                                  has_explicit_japanese_token_label)
from print_treatments import (hareruya_treatment, ck_treatment,
                              official_treatment_supported, scryfall_finish, ck_print_number_conflict,
                              dbl_product_evidence, STRICT_NAMED_TREATMENTS)
from hareruya_promo_identity import (hareruya_promo_descriptor, resolve_hareruya_promo,
                                     official_promo_type, ck_promo_evidence, promo_pair_evidence, CK_SET_SUFFIX_SETS)
from hareruya_rainbow_identity import (resolve_hareruya_rainbow, hareruya_rainbow_evidence,
                                       ck_rainbow_pair_matches)
from hareruya_category_identity import (category_descriptor, resolve_hareruya_category,
    category_pair_evidence, category_number as original_category_number, ck_category_key, category_name_row)
from hareruya_surge_identity import (resolve_hareruya_surge, hareruya_surge_evidence,
                                    ck_surge_pair_matches)
from hareruya_sld_star_identity import (resolve_hareruya_sld_star, hareruya_sld_star_evidence,
                                       ck_sld_star_pair_matches, sld_star_target)
from hareruya_catalog_category_identity import (catalog_category_required, resolve_catalog_category,
                                                catalog_category_pair_evidence)
from hareruya_30a_identity import (thirtieth_descriptor, thirtieth_name_row, resolve_thirtieth,
    thirtieth_official_required, thirtieth_pair_evidence, ck_thirtieth_matches)
from hareruya_named_product_identity import (TARGET_SETS as NAMED_PRODUCT_SETS, named_source_scope,
    named_descriptor, named_number, named_pair_evidence, resolve_named_product, ck_named_finish,
    proven_other_list_product, named_official_required, named_physical_index, named_conflicting_claims)

from hareruya_catalog_product_identity import (TARGET_SETS as CATALOG_PRODUCT_SETS,
    catalog_product_source_scope, catalog_product_descriptor, catalog_product_number,
    catalog_product_official_required, catalog_product_pair_evidence, resolve_catalog_product,
    ck_catalog_product_finish, catalog_product_physical_index, catalog_product_conflicting_claims,
    revalidate_catalog_product_evidence, source_identity as catalog_product_source_identity)

from hareruya_numbered_product_identity import (TARGET_SETS as NUMBERED_PRODUCT_SETS,
    numbered_product_source_scope, numbered_product_descriptor, numbered_product_official_required,
    numbered_product_pair_evidence, resolve_numbered_product, ck_numbered_product_finish,
    numbered_ck_claim_index, numbered_ck_conflicting_claims, revalidate_numbered_product_evidence,
    source_identity as numbered_product_source_identity)

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "hareruya_opportunities.json"
RETAIL = ROOT / "hareruya_ck_retail.json.gz"
IDENTITIES = ROOT / "hareruya_ck_identities.json.gz"
FX = ROOT / "hareruya_ck_fx.json"
CATALOG = ROOT / "hareruya_opportunity_catalog.json.gz"
HISTORY = ROOT / "hareruya_history.json.gz"
RESOLUTIONS = ROOT / "hareruya_ck_resolutions.json.gz"
TRANSPORT_DAYS = 30
CK_URL = "https://api.cardkingdom.com/api/v2/pricelist"
FX_URL = "https://open.er-api.com/v6/latest/USD"
COLLECTION_URL = "https://api.scryfall.com/cards/collection"
AGES = {"ck": 6, "hareruya": 24, "fx": 72}
SET_ALIASES = {"10ED": "10e", "MPS2": "mp2"}
SPECIAL = re.compile(
    r"serial|signed|signature|etched|surge|textured|galaxy|gilded|confetti|fracture|"
    r"double.?rainbow|step.and.compleat|neon|halo.?foil|mana foil|fractured foil|"
    r"シリアル|サイン|エッチング|サージ|テクスチャ|ギャラクシー|ダブルレインボウ|"
    r"金箔|箔押し|マナ・Foil|ドラフト・セットブースター|コレクター.*ブースター|"
    r"prerelease|promopack|stamp|プレリ|プロモ|記念|FNM|アリーナ|ジャッジ|ボックス|\bBOX\b|大判|エラーカード",
    re.IGNORECASE,
)
NON_ENGLISH = re.compile(r"japanese|\bJPN\b|chinese|korean|phyrexian|german|french|italian|spanish|portuguese|russian|foreign", re.I)
REASONS = {
    "threshold": "CK 售价已达到或超过晴屋收价",
    "nmUnavailable": "CK NM 缺货或未提供 NM 专属报价",
    "hareruyaUnavailable": "晴屋当前没有有效回收报价",
    "hareruyaStale": "晴屋核价过期或采集失败",
    "ckStale": "CK 核价过期或不可用",
    "fxStale": "汇率过期或不可用",
    "identityMissing": "具体印刷版本尚未核实",
    "identityMismatch": "版本、语言或闪别无法对应",
    "ambiguousCK": "CK 存在多个无法区分的版本",
    "ambiguousHareruya": "晴屋存在多个无法区分的版本",
    "notObserved": "未取得当前对应商品报价",
    "specialFinish": "特殊工艺、签名或序列号未能准确对应",
    "variantUnverified": "版别差异尚未核实",
    "numberMissing": "缺少可核对的收藏编号",
    "setUnknown": "系列代码或特殊版本尚未核实",
    "ambiguousPrint": "同系列同闪别存在多种印刷，不能仅按牌名对齐",
}


def iso_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def decimal(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else Decimal(0)
    except (ValueError, TypeError, InvalidOperation):
        return Decimal(0)


def fresh(value, at, hours):
    age = timestamp(at) - timestamp(value)
    return timedelta(0) <= age <= timedelta(hours=hours)


def normalized(value):
    value = str(value or "").casefold().replace("æ", "ae").replace("œ", "oe")
    return "".join(c for c in unicodedata.normalize("NFKD", value) if c.isalnum())


def name_key(value):
    # Hareruya spells split-card names as Wear+Tear while the official card
    # catalogue spells them Wear // Tear. Preserve every face and its order;
    # never concatenate names or discard an empty/trailing face. A literal
    # leading plus (for example +2 Mace) therefore remains distinct too.
    return "|".join(normalized(part) for part in re.split(r"\s*(?://|[+＋])\s*", str(value or "")))


def card_name_keys(card):
    names = [card.get("name"), card.get("flavor_name")]
    names.extend(printed_name_aliases(card))
    names.extend(token_print_name_aliases(card))
    for face in card.get("card_faces") or []:
        names.extend([face.get("name"), face.get("flavor_name")])
    if card.get("name") and card.get("flavor_name"):
        names.extend([f'{card["flavor_name"]} // {card["name"]}', f'{card["name"]} // {card["flavor_name"]}'])
    return {name_key(n) for n in names if n}


def number(value):
    value = str(value or "").strip().lower().replace("★", "*")
    return (value.lstrip("0") or "0") if re.fullmatch(r"\d+[a-z*-]*", value) else ""


def without_names(title):
    return re.sub(r"《[^》]*》", "", title)


def category_number(value, set_code=''):
    if str(set_code).lower() == 'sld' and str(value or '').upper().startswith('IFIYW-'):
        return sld_product_number(value)
    if str(set_code).upper() in GOLD_DIRECTORIES: return event_number(value)
    if str(set_code).lower() == 'puma': return catalog_product_number(value, set_code)
    # MED's GR/RA/WS subrelease prefix is part of its printing identity.
    return named_number(value, set_code) if str(set_code).lower() == 'med' else original_category_number(value, set_code)


def resolution_key(row, code, finish):
    return f"{normalized(row.get('name'))}|{code}|{finish}"


def hareruya_identity(row, resolutions=None, at=None):
    row = repair_stored_title_names(row)
    if event_source_required(row):
        return resolve_event_product(row, resolutions, at)
    if numbered_product_source_scope(row):
        return resolve_numbered_product(row, resolutions, at)
    if catalog_product_source_scope(row):
        return resolve_catalog_product(row, resolutions, at)
    if named_source_scope(row):
        return resolve_named_product(row, resolutions, at)
    if thirtieth_descriptor(row):
        return resolve_thirtieth(row, resolutions, at)
    if catalog_category_required(row):
        return resolve_catalog_category(row, resolutions, at)
    title = row.get("variation") or ""
    if not title or "【EN】" not in title:
        return None, "identityMissing"
    markers = without_names(title)
    languages = set(re.findall(r"【(EN|JP)】", title))
    try:
        parsed_names = title_names(title, "EN")
    except ValueError:
        return None, "identityMismatch"
    # Older rows retained the canonical name from a bilingual block while an
    # additional quoted English block carried its reskin name. Allow that
    # exact stored component here; both the full title and stored name must
    # still match one official physical printing in the proof checks below.
    full_title_key, stored_key = name_key(parsed_names['name']), name_key(row.get('name'))
    full_parts, stored_parts = full_title_key.split('|'), stored_key.split('|')
    # A canonical two-face name stays a complete ordered sequence inside a
    # four-name canonical/reskin title. The final exact-print check below
    # still verifies the entire title, including every additional face.
    stored_supported = stored_key == full_title_key or (all(stored_parts) and any(
        full_parts[start:start + len(stored_parts)] == stored_parts
        for start in range(len(full_parts) - len(stored_parts) + 1)))
    if languages != {"EN"} or not stored_supported:
        return None, "identityMismatch"
    if hareruya_promo_descriptor(row):
        return resolve_hareruya_promo(row, resolutions, at)
    if category_descriptor(row):
        return resolve_hareruya_category(row, resolutions, at)
    repaired_sld = resolve_sld_exact(row, resolutions, at)
    if repaired_sld is not None:
        return repaired_sld
    finish = hareruya_treatment(title)
    if finish is None:
        return None, "variantUnverified" if '【アルターネイト版】' in markers else "specialFinish"
    if row.get('foil') is not None and row.get('foil') is not (finish != 'nonfoil'):
        return None, 'identityMismatch'
    raw_set = row.get("set", "")
    match = re.fullmatch(r"([A-Z0-9]{2,5})(?:-(BF|BS|EX|SF|GF|MID|VOW))?", raw_set)
    if not match:
        return None, "setUnknown"
    if match[2] in ('SF', 'GF'):
        expected = {'40K-SF': 'surgefoil', 'UNF-GF': 'galaxyfoil'}.get(raw_set)
        if expected is None:
            return None, 'setUnknown'
        if finish != expected:
            return None, 'identityMismatch'
    code = SET_ALIASES.get(match[1], match[1].lower())
    if match[2] in ('MID', 'VOW') and (raw_set not in ('DBL-MID', 'DBL-VOW') or finish != 'silverfoil'):
        return None, 'setUnknown'
    if re.findall(r'\[([^\]]+)\]', title) != [raw_set]:
        return None, "identityMismatch"
    if len(re.findall(r'\((?:[A-Z0-9]{2,5}-)?\d+[A-Za-z★*\-]*\)', markers)) > 1:
        return None, 'identityMismatch'
    try:
        embedded = embedded_print(row)
    except ValueError:
        return None, 'identityMismatch'
    if embedded:
        return (embedded[0], number(embedded[1]), finish), ''
    collector = number(row.get("collectorNumber"))
    # The title must independently contain the identity; old parser leftovers are not proof.
    title_number = re.search(r"\((\d+[A-Za-z★*-]*)\)", markers)
    if not title_number:
        entry = (resolutions or {}).get(resolution_key(row, code, finish), {})
        prints = [c for c in entry.get("cards", []) if official_treatment_supported(c, finish)]
        if entry.get("complete") is True and len(prints) > 1:
            return None, "ambiguousPrint"
        if entry.get("complete") is True and len(prints) == 1 and fresh(entry.get("checkedAt"), at or iso_now(), 168):
            exact = prints[0]
            if number(exact.get("collector_number")) and exact.get("lang") == "en" and exact.get("set") == code and official_treatment_supported(exact, finish) and name_key(row.get("name")) in card_name_keys(exact) and name_key(parsed_names['name']) in card_name_keys(exact):
                return (code, number(exact.get("collector_number")), finish), ""
        return None, "numberMissing"
    if not collector:
        return None, "numberMissing"
    if not title_number or number(title_number[1]) != collector or f"[{raw_set}]" not in title:
        return None, "identityMismatch"
    if raw_set in ('DBL-MID', 'DBL-VOW'):
        if not collector.isdigit() or not (1 <= int(collector) <= 267 if raw_set == 'DBL-MID' else 268 <= int(collector) <= 534):
            return None, 'identityMismatch'
    if code == 'sld':
        repaired = resolve_hareruya_sld_star(row, resolutions, at)
        if repaired is not None:
            return repaired
    if code == 'sld' and finish == 'foil':
        repaired = resolve_hareruya_rainbow(row, resolutions, at)
        if repaired is not None:
            return repaired
    if raw_set == '40K-SF' and finish == 'surgefoil':
        repaired = resolve_hareruya_surge(row, resolutions, at)
        if repaired is not None:
            return repaired
    return (code, collector, finish), ""


def ck_key(row, exact=None):
    sld_exact = (exact or {}).get("sldExactProof")
    if sld_exact:
        return ("sld", sld_product_number(exact["collector_number"]), sld_exact_finish(row, sld_exact))
    if event_official_required(exact):
        return (exact['set'], event_number(exact.get('collector_number')), ck_event_finish(row, exact))
    if numbered_product_official_required(exact):
        return (exact['set'], number(exact.get('collector_number')), ck_numbered_product_finish(row, exact))
    if catalog_product_official_required(exact):
        return (exact['set'], catalog_product_number(exact.get('collector_number'), exact['set']), ck_catalog_product_finish(row, exact))
    if named_official_required(exact):
        return (exact['set'], named_number(exact.get('collector_number'), exact['set']), ck_named_finish(row, exact))
    if thirtieth_official_required(exact):
        return (exact['set'], number(row.get('collectorNumber')), 'nonfoil' if ck_thirtieth_matches(row, exact) else None)
    star = (exact or {}).get('hareruyaSLDStarSplitEvidence')
    if star:
        return ('sld', number(row.get('collectorNumber')), star['finish'] if ck_sld_star_pair_matches(row, star) else None)
    category = ck_category_key(row, exact)
    if category:
        return category
    promo = ck_promo_evidence(row, exact)
    finish = promo['finish'] if promo else ck_treatment(row, exact)
    code = str(row.get('scryfallSet', '')).lower()
    return (code, category_number(row.get('collectorNumber'), code), finish)


def ck_identity_index(cards, identities=None):
    """Separate proven treatments; unresolved rivals still prevent uniqueness."""
    from hareruya_bulk_prints import repair_ck_foil_split
    splits = {sid: exact['ckFoilSplitEvidence'] for sid, exact in (identities or {}).items()
              if exact.get('ckFoilSplitEvidence')}
    cards = list(cards)
    event_claim_index = event_ck_index(cards)
    event_physical = event_physical_index((identities or {}).values())
    for exact in (identities or {}).values():
        if event_official_required(exact): exact['hareruyaEventCKClaims'] = event_ck_claims(exact, event_claim_index)
    index, unknown = defaultdict(list), defaultdict(list)
    numbered_claims = numbered_ck_claim_index(cards, (identities or {}).values())
    catalog_claims = catalog_product_physical_index((identities or {}).values())
    named_claims = named_physical_index((identities or {}).values())
    sld_exact_proofs = {sid: exact['sldExactProof'] for sid, exact in (identities or {}).items()
                        if exact.get('sldExactProof')}
    for card in cards:
        card = repair_ck_foil_split(card, splits)
        exact = (identities or {}).get(card.get('scryfallId'))
        for sid, status in sld_exact_ck_claims(card, sld_exact_proofs):
            if status == 'unknown':
                unknown[('sld', sld_product_number(sld_exact_proofs[sid]['targetIdentity']['collector_number']))].append(card)
        other = (exact or {}).get('namedOtherProductCandidates') or {}
        if other.get('complete') is True and proven_other_list_product(card, exact, other.get('cards')):
            continue
        for target in event_conflicting_claims(card, event_physical):
            unknown[(target['set'], event_number(target['collector_number']))].append(card)
        for target in numbered_ck_conflicting_claims(card, numbered_claims):
            unknown[(target['set'], number(target['collector_number']))].append(card)
        for target in catalog_product_conflicting_claims(card, catalog_claims):
            unknown[(target['set'], catalog_product_number(target['collector_number'], target['set']))].append(card)
        for target in named_conflicting_claims(card, named_claims):
            unknown[(target['set'], named_number(target['collector_number'], target['set']))].append(card)
        if not (event_official_required(exact) or named_official_required(exact) or catalog_product_official_required(exact)) and ck_print_number_conflict(card, exact):
            continue
        identity = ck_key(card, exact)
        index[identity].append(card)
        if identity[2] is None:
            unknown[identity[:2]].append(card)
    for identity, candidates in index.items():
        if identity[2] is None:
            continue
        # Unknown can include a contradictory boolean/title. That boolean
        # cannot narrow its possible finish or prove another SKU unique.
        candidates.extend(unknown.get(identity[:2], []))
    return index


def compact_retail(raw, metadata, requested, at, identities=None):
    from hareruya_bulk_prints import repair_ck_foil_split
    splits = {sid: exact['ckFoilSplitEvidence'] for sid, exact in (identities or {}).items()
              if exact.get('ckFoilSplitEvidence')}
    requested_physical = {identity[:2] for identity in requested}
    sld_exact_proofs = {sid: exact['sldExactProof'] for sid, exact in (identities or {}).items()
                        if exact.get('sldExactProof')}
    by_sku = {r["sku"]: r for r in metadata["cards"]}
    cards = []
    unmapped = 0
    for item in raw["data"]:
        known = by_sku.get(item.get("sku"))
        if not known or known.get("scryfallId") != item.get("scryfall_id"):
            unmapped += 1
            continue
        foil = item.get("is_foil") is True or str(item.get("is_foil")).lower() == "true"
        card = {k: known.get(k) for k in ("sku", "scryfallId", "scryfallSet", "collectorNumber", "name", "cn", "flavorName")}
        card.update({"foil": foil, "conditions": item.get("condition_values") or {},
                     "cashUsd": float(decimal(item.get("price_buy"))), "qtyBuying": int(decimal(item.get("qty_buying"))),
                     "edition": item.get("edition", ""), "variation": item.get("variation", ""),
                     "ckName": item.get("name", ""), "ckUrl": urljoin(raw["meta"]["base_url"], item["url"])})
        card = repair_ck_foil_split(card, splits)
        # Keep all source finishes for the requested physical printing. The
        # exact official record is available later for alias-aware grouping;
        # selecting a finish here would lose literal alternate-name evidence.
        exact = (identities or {}).get(card.get('scryfallId'))
        if (ck_key(card, exact if event_official_required(exact) or named_official_required(exact) or catalog_product_official_required(exact) or (exact or {}).get('sldExactProof') else None)[:2] in requested_physical
                # Retain contradictory current CK claims anchored to this SID,
                # even when their original set/number is wrong. Later source and
                # market checks must see and reject the competing claim.
                or (exact and (numbered_product_official_required(exact) or exact.get('set') in CK_SET_SUFFIX_SETS)
                    and (exact['set'], number(exact.get('collector_number'))) in requested_physical)
                or any(('sld', sld_product_number(sld_exact_proofs[sid]['targetIdentity']['collector_number'])) in requested_physical
                       for sid, _ in sld_exact_ck_claims(card, sld_exact_proofs))):
            cards.append(card)
    return {"meta": {"capturedAt": at, "sourceCreatedAtRaw": raw["meta"].get("created_at"),
                     "source": CK_URL, "rawProducts": len(raw["data"]), "unmappedProducts": unmapped}, "cards": cards}


def ck_variation_markers(card, exact=None):
    # Only the record identified by this CK SKU can supply printed aliases.
    aliases = official_variation_aliases(exact) if exact and exact.get('id') == card.get('scryfallId') else []
    return strip_official_variation_names(card.get('variation', ''), aliases)


def preliminaries(hareruya, retail, fx, at, resolutions=None, identities=None):
    index = ck_identity_index(retail.get('cards', []), identities)
    observed_physical = {key[:2] for key in index}
    candidates, reasons, counts = [], {}, Counter()
    rate = decimal(fx.get("rates", {}).get("JPY"))
    ck_fresh = fresh(retail.get("meta", {}).get("capturedAt"), at, AGES["ck"])
    fx_fresh = rate > 0 and fx.get("base_code") == "USD" and fresh(fx.get("sourceAt"), at, AGES["fx"])
    for row in hareruya.get("items", []):
        if row.get("language") != "EN":
            continue
        counts["englishRows"] += 1
        key = f"{row['productId']}|EN"
        identity, reason = hareruya_identity(row, resolutions, at)
        if row.get("captureError") or not fresh(row.get("buyCapturedAt"), at, AGES["hareruya"]):
            reason = "hareruyaStale"
        elif decimal(row.get("buy", {}).get("EN")) <= 0 or row.get("buyStatus") == "unavailable":
            reason = "hareruyaUnavailable"
        if not reason and not ck_fresh:
            reason = "ckStale"
        if not reason and not fx_fresh:
            reason = "fxStale"
        matches = index.get(identity, [])
        if not reason and len(matches) != 1:
            reason = "ambiguousCK" if matches else "identityMismatch" if identity[:2] in observed_physical else "notObserved"
        if not reason:
            card = matches[0]
            cond = card.get("conditions", {})
            price = decimal(cond.get("nm_price"))
            stock = decimal(cond.get("nm_qty"))
            if price <= 0 or stock <= 0:
                reason = "nmUnavailable"
            elif ck_key(card, (identities or {}).get(card.get('scryfallId')))[2] != identity[2] or NON_ENGLISH.search(card.get("edition", "") + " " + card.get("variation", "")):
                reason = "identityMismatch"
            elif price * rate >= decimal(row["buy"]["EN"]):
                reason = "threshold"
        if reason:
            reasons[key] = reason
            counts[reason] += 1
        else:
            candidates.append((row, matches[0], identity))
    return candidates, reasons, counts


def names_match_print(row, exact):
    """Both the retained name and complete title need one official proof."""
    row = repair_stored_title_names(row)
    if has_explicit_japanese_token_label(row.get('variation')) and not is_exact_english_token(exact):
        return False
    try:
        full_title_name = title_names(row.get('variation'), 'EN')['name']
    except ValueError:
        return False
    official_names = card_name_keys(exact)
    return name_key(row.get("name")) in official_names and name_key(full_title_name) in official_names


def count_candidate_identities(parsed, index, identities):
    """Keep uncertain duplicates; exclude a proven wrong-name candidate.

    A category title may explicitly cite another printing's number while
    naming a different card. Its failed exact-name proof must not poison that
    real printing. Price, availability and quote age never select a winner.
    """
    counts = Counter()
    for row, identity, _ in parsed:
        if not identity:
            continue
        matches = index.get(identity, [])
        if len(matches) == 1:
            candidate = matches[0]
            exact = identities.get(candidate.get('scryfallId'))
            anchored = (exact and exact.get('name') and exact.get('id') == candidate.get('scryfallId')
                        and exact.get('lang') == 'en'
                        and (exact.get('set'), category_number(exact.get('collector_number'), exact.get('set'))) == identity[:2]
                        and (official_treatment_supported(exact, identity[2]) or official_promo_type(exact, identity[2])))
            name_row = thirtieth_name_row(row) if thirtieth_descriptor(row) else category_name_row(row) if category_descriptor(row) else row
            if anchored and not names_match_print(name_row, exact):
                continue
        counts[identity] += 1
    return counts


def valid_print(row, card, identity, exact):
    row = repair_stored_title_names(row)
    if not exact or exact.get("id") != card["scryfallId"]:
        return False
    if exact.get("lang") != "en" or exact.get("oversized"):
        return False
    if (exact.get("set"), category_number(exact.get("collector_number"), exact.get('set'))) != identity[:2]:
        return False
    if event_source_required(row) or event_official_required(exact):
        return bool(event_pair_evidence(row, card, exact, exact.get('hareruyaEventCandidates'), exact.get('hareruyaEventCKClaims')))
    if numbered_product_source_scope(row) or numbered_product_official_required(exact):
        group = exact.get('hareruyaNumberedProductCandidates') or {}
        return bool(group.get('complete') is True and numbered_product_pair_evidence(row, card, exact, group.get('cards')))
    if catalog_product_source_scope(row) or catalog_product_official_required(exact):
        group = exact.get('hareruyaCatalogProductCandidates') or {}
        return bool(group.get('complete') is True and catalog_product_pair_evidence(row, card, exact, group.get('cards')))
    if exact.get('sldExactProof'):
        proof = sld_exact_pair_evidence(row, card, exact['sldExactProof'])
        return bool(proof and proof['finish'] == identity[2])
    if named_source_scope(row) or named_official_required(exact):
        group = exact.get('hareruyaNamedProductCandidates') or {}
        return bool(group.get('complete') is True and named_pair_evidence(row, card, exact, group.get('cards')))
    if thirtieth_official_required(exact) or thirtieth_descriptor(row):
        group = exact.get('hareruya30ACandidates') or {}
        return bool(group.get('complete') is True and thirtieth_pair_evidence(row, card, exact, group.get('cards')))
    if catalog_category_required(row):
        group = exact.get('hareruyaCatalogCategoryCandidates') or {}
        return bool(group.get('complete') is True and
                    catalog_category_pair_evidence(row, card, exact, group.get('cards')))
    if category_descriptor(row):
        group = exact.get('hareruyaCategoryCandidates') or {}
        return bool(group.get('complete') is True and
                    category_pair_evidence(row, card, exact, group.get('cards')))
    rainbow = exact.get('hareruyaRainbowSplitEvidence')
    if rainbow and not ck_rainbow_pair_matches(card, rainbow):
        return False
    if rainbow and number(row.get('collectorNumber')) != number(exact.get('collector_number')):
        evidence = hareruya_rainbow_evidence(row, rainbow)
        if not evidence or evidence['scryfallId'] != card['scryfallId']:
            return False
    surge = exact.get('hareruyaSurgeSplitEvidence')
    if surge and not ck_surge_pair_matches(card, surge):
        return False
    if surge and number(row.get('collectorNumber')) != number(exact.get('collector_number')):
        evidence = hareruya_surge_evidence(row, surge)
        if not evidence or evidence['scryfallId'] != card['scryfallId']:
            return False
    star = exact.get('hareruyaSLDStarSplitEvidence')
    if sld_star_target(exact) and not star:
        return False
    if star:
        evidence = hareruya_sld_star_evidence(row, star)
        return bool(evidence and evidence['scryfallId'] == card['scryfallId']
                    and evidence['finish'] == identity[2] and ck_sld_star_pair_matches(card, star))
    if hareruya_promo_descriptor(row):
        proof = promo_pair_evidence(row, card, exact)
        return bool(proof and proof['finish'] == identity[2])
    if identity[2] in STRICT_NAMED_TREATMENTS:
        group = exact.get('namedTreatmentUnique') or {}
        if (group.get('complete') is not True or group.get('treatment') != identity[2]
                or group.get('matchingIds') != [exact['id']]):
            return False
    if not official_treatment_supported(exact, identity[2]) or ck_treatment(card, exact) != identity[2]:
        return False
    return names_match_print(row, exact)


def treatment_evidence(row, card, identity, exact):
    evidence = {'treatment': identity[2], 'hareruyaTitle': row['variation'],
            'ckSku': card['sku'], 'ckVariation': card.get('variation', ''),
            'scryfallId': exact['id'], 'officialFinish': scryfall_finish(identity[2]),
            'evidenceBasis': 'explicitBothSourcesAndOfficialPhysicalPrint',
            'officialPromoTypes': exact.get('promo_types') or []}
    if identity[2] in STRICT_NAMED_TREATMENTS:
        evidence['officialIdentityGroup'] = exact.get('namedTreatmentUnique')
        evidence['ckSourceFields'] = {k: card.get(k) for k in
            ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'edition', 'foil', 'variation')}
        if identity[2] == 'silverfoil' and exact.get('set') == 'dbl':
            evidence['officialProductEvidence'] = dbl_product_evidence(exact)
    return evidence


def proven_directory_quote_conflicts(parsed, index, identities):
    """Keep proven physical identities without selecting a duplicate quote.

    This narrow path applies only to a newly directory-bound group, every
    member must independently pass the full source/CK/official check, and
    prices must actually disagree. Same-price or uncertain duplicates retain
    the existing ambiguity rule. Feed eligibility still rejects duplicates.
    """
    groups = defaultdict(list)
    for row, identity, reason in parsed:
        if identity and not reason:
            groups[identity].append(row)
    result = {}
    for identity, group in groups.items():
        if len(group) < 2 or len({str(r['productId']) for r in group}) != len(group): continue
        candidates = index.get(identity, [])
        if len(candidates) != 1: continue
        candidate = candidates[0]; exact = identities.get(candidate.get('scryfallId'))
        if not exact or not all(valid_print(r, candidate, identity, exact) for r in group): continue
        if not any(catalog_category_pair_evidence(r, candidate, exact,
                   (exact.get('hareruyaCatalogCategoryCandidates') or {}).get('cards')) for r in group): continue
        prices = []
        try:
            for row in group:
                raw = (row.get('buy') or {}).get('EN')
                if type(raw) is bool: raise ValueError('boolean price')
                price = Decimal(str(raw))
                if not price.is_finite() or price < 0: raise ValueError('invalid price')
                prices.append(price)
        except (InvalidOperation, TypeError, ValueError):
            continue
        if len(set(prices)) < 2: continue
        result[identity] = {'reason': 'differentOfficialBuyPricesForSamePhysicalPrint',
            'scryfallId': exact['id'], 'finish': identity[2], 'language': 'EN',
            'sourceProducts': sorted([{'productId': str(r['productId']), 'buyJpy': float(p),
                'capturedAt': r.get('buyCapturedAt'), 'sourceUrl': r.get('buyUrl')}
                for r, p in zip(group, prices)], key=lambda r: r['productId'])}
    return result


def observation_summary(row, history, at, cost):
    now = epoch(at)
    start = now - TRANSPORT_DAYS * 86400
    key = f"{row['productId']}|EN"
    points = {int(t): int(p) for t, p in history.get("records", {}).get(key, {}).get("buy", [])
              if start <= t <= now and p >= 0}
    captured = epoch(row.get("buyCapturedAt"))
    value = row.get("buy", {}).get("EN")
    if row.get("source") in SOURCES and not row.get("captureError") and value is not None and start <= captured <= now and decimal(value) >= 0:
        points[captured] = int(value)
    ordered = sorted(points.items())
    days = len({(now - t) // 86400 for t in points if t > start})
    boundaries = [start, *(t for t, _ in ordered), now]
    gap = max((b - a for a, b in zip(boundaries, boundaries[1:])), default=now-start)
    minimum = min(points.values(), default=None)
    return {"periodDays": TRANSPORT_DAYS, "samples": len(points), "observedDays": days,
            "coverageComplete": days >= TRANSPORT_DAYS and gap <= 2 * 86400 and bool(ordered) and ordered[-1][0] >= now - 86400,
            "maxGapHours": round(gap / 3600, 1), "minimumJpy": minimum,
            "stopObserved": any(p == 0 for p in points.values()),
            "floorSpreadJpy": float(decimal(minimum) - cost) if minimum is not None and cost is not None else None}


def build_catalog(hareruya, retail, fx, identities, history, at, resolutions=None):
    index = ck_identity_index(retail.get('cards', []), identities)
    observed_physical = {key[:2] for key in index}
    english = [repair_stored_title_names(row) for row in hareruya.get("items", []) if row.get("language") == "EN"]
    parsed = [(row, *hareruya_identity(row, resolutions, at)) for row in english]
    duplicates = count_candidate_identities(parsed, index, identities)
    quote_conflicts = proven_directory_quote_conflicts(parsed, index, identities)
    rate = decimal(fx.get("rates", {}).get("JPY"))
    ck_at = retail.get("meta", {}).get("capturedAt")
    ck_current = fresh(ck_at, at, AGES["ck"])
    fx_current = rate > 0 and fx.get("base_code") == "USD" and fresh(fx.get("sourceAt"), at, AGES["fx"])
    rows, counts, identity_reasons = [], Counter(), Counter()
    for row, identity, reason in parsed:
        captured = row.get("buyCapturedAt")
        quote_status = "failed" if row.get("captureError") else "current" if fresh(captured, at, AGES["hareruya"]) else "historical" if epoch(captured) else "unknown"
        matches = index.get(identity, [])
        card, exact = None, None
        if not reason and len(matches) != 1:
            reason = "ambiguousCK" if matches else "identityMismatch" if identity[:2] in observed_physical else "notObserved"
        if not reason:
            candidate = matches[0]
            exact = identities.get(candidate.get("scryfallId"))
            if not exact:
                reason = "identityMissing"
            elif not valid_print(row, candidate, identity, exact) or NON_ENGLISH.search(candidate.get("edition", "") + " " + candidate.get("variation", "")):
                reason = "identityMismatch"
            elif duplicates[identity] > 1 and identity not in quote_conflicts:
                reason = "ambiguousHareruya"
            else:
                card = candidate
        status = reason or "verified"
        identity_reasons[status] += 1
        price = decimal(card.get("conditions", {}).get("nm_price")) if card else Decimal(0)
        stock = int(decimal(card.get("conditions", {}).get("nm_qty"))) if card else None
        cost = price * rate if price > 0 and rate > 0 else None
        raw_buy = row.get("buy", {}).get("EN")
        buy = decimal(raw_buy) if raw_buy is not None else None
        spread = buy - cost if buy is not None and buy > 0 and cost is not None else None
        available = buy is not None and buy > 0 and row.get("buyStatus") != "unavailable"
        current = bool(card and price > 0 and stock > 0 and available and quote_status == "current" and ck_current and fx_current)
        markers = without_names(row.get("variation") or "")
        finish = identity[2] if identity else hareruya_treatment(row.get('variation')) or (
            'special' if 'foil' in markers.lower() or SPECIAL.search(markers) else 'unknown')
        images = (exact.get("image_uris") or (exact.get("card_faces") or [{}])[0].get("image_uris") or {}) if card else {}
        observation = observation_summary(row, history, at, cost)
        sale = decimal(row.get("sale", {}).get("EN", {}).get("NM"))
        sale_qty = row.get("saleStock", {}).get("EN", {}).get("NM")
        cash = decimal(card.get("cashUsd")) if card else Decimal(0)
        buying_qty = int(decimal(card.get("qtyBuying"))) if card else 0
        cash_jpy = cash * rate if cash > 0 and rate > 0 else None
        reverse_current = bool(card and cash > 0 and buying_qty > 0 and sale > 0 and sale_qty is not None and sale_qty > 0
                               and row.get("retailVerified") is True and not row.get("saleCaptureError")
                               and fresh(row.get("saleCapturedAt"), at, AGES["hareruya"]) and ck_current and fx_current)
        rows.append({"key": f"{row['productId']}|EN", "productId": row["productId"],
                     "name": row.get("name", ""), "nameJa": row.get("nameJa", ""), "cn": card.get("cn", "") if card else "",
                     "set": exact["set"].upper() if card else row.get("set", ""),
                     "collectorNumber": exact["collector_number"] if card else row.get("collectorNumber", ""),
                     "hareruyaVariation": row.get("variation", ""), "finish": finish, "language": "EN", "condition": "NM",
                     "matchStatus": status, "quoteStatus": quote_status, "currentComparison": current, "buyAvailable": bool(available),
                     "ckSku": card["sku"] if card else "", "ckUrl": card["ckUrl"] if card else "",
                     "scryfallId":card["scryfallId"] if card else "", "scryfallUrl":exact.get("scryfall_uri", "") if card else "",
                     "identitySource":row.get("identityEvidence", {}).get("url", ""),
                     "ckRetailUsd": float(price) if price > 0 else None, "ckRetailJpy": float(cost) if cost is not None else None,
                     "ckNmQty": stock, "ckCapturedAt": ck_at if card else None,
                     "identityMethod": "explicitCollector" if re.search(r"\(\d+[A-Za-z★*-]*\)", markers) else "uniqueScryfallPrint" if card else "unverified",
                     "hareruyaSaleJpy": float(sale) if sale > 0 else None, "hareruyaNmQty": sale_qty,
                     "saleCapturedAt": row.get("saleCapturedAt"), "saleCaptureError": bool(row.get("saleCaptureError")),
                     "retailVerified": row.get("retailVerified") is True,
                     "ckCashUsd": float(cash) if cash > 0 else None, "ckCashJpy": float(cash_jpy) if cash_jpy is not None else None,
                     "ckBuyingQty": buying_qty, "reverseCurrent": reverse_current,
                     "reverseEligible": bool(reverse_current and sale < cash_jpy * Decimal("0.7")),
                     "reverseSpreadJpy": float(cash_jpy - sale) if cash_jpy is not None and sale > 0 else None,
                     "reverseBufferJpy": float(cash_jpy * Decimal("0.7") - sale) if cash_jpy is not None and sale > 0 else None,
                     "hareruyaSaleUrl": f"https://www.hareruyamtg.com/ja/products/detail/{row['productId']}?lang=EN",
                     "hareruyaBuyJpy": int(buy) if buy is not None else None, "hareruyaCapturedAt": captured,
                     "spreadJpy": float(spread) if spread is not None else None,
                     "spreadPct": round(float(spread / cost * 100), 2) if spread is not None else None,
                     "image": images.get("normal") or row.get("image", ""),
                     "hareruyaUrl": f"https://www.hareruyamtg.com/ja/purchase/detail/{row['productId']}?lang=EN",
                     "observation": observation})
        if row.get('nameRepairEvidence'):
            rows[-1]['sourceName'] = row.get('sourceName')
            rows[-1]['nameRepairEvidence'] = row['nameRepairEvidence']
        if card and identity in quote_conflicts:
            rows[-1]['quoteConflict'] = quote_conflicts[identity]
            rows[-1]['opportunityExcludedReason'] = 'conflictingQuotes'
            rows[-1].update(currentComparison=False, reverseCurrent=False, reverseEligible=False)
        if card:
            rows[-1]['treatmentEvidence'] = treatment_evidence(row, card, identity, exact)
            sld_exact = sld_exact_pair_evidence(row, card, exact.get('sldExactProof'))
            if sld_exact:
                rows[-1]['sldExactEvidence'] = sld_exact
                rows[-1]['identityMethod'] = 'explicitSLDExactPhysicalProduct'
            event = event_pair_evidence(row, card, exact, exact.get('hareruyaEventCandidates'), exact.get('hareruyaEventCKClaims'))
            if event:
                rows[-1]['eventEvidence'] = event
                rows[-1]['identityMethod'] = 'explicitEventProductCompleteOfficialAndCKGroups'
            numbered = numbered_product_pair_evidence(row, card, exact, (exact.get('hareruyaNumberedProductCandidates') or {}).get('cards'))
            if numbered:
                rows[-1]['numberedProductEvidence'] = numbered
                rows[-1]['identityMethod'] = 'explicitNumberedBorderlessBoxTopper'
            product = catalog_product_pair_evidence(row, card, exact, (exact.get('hareruyaCatalogProductCandidates') or {}).get('cards'))
            if product:
                rows[-1]['catalogProductEvidence'] = product
                rows[-1]['identityMethod'] = 'explicitCatalogProductCompletePhysicalGroup'
            named = named_pair_evidence(row, card, exact, (exact.get('hareruyaNamedProductCandidates') or {}).get('cards'))
            if named:
                rows[-1]['namedProductEvidence'] = named
                rows[-1]['identityMethod'] = 'explicitNamedProductCompletePhysicalGroup'
            anniversary = thirtieth_pair_evidence(row, card, exact, (exact.get('hareruya30ACandidates') or {}).get('cards'))
            if anniversary:
                rows[-1]['anniversaryEvidence'] = anniversary
            directory = catalog_category_pair_evidence(row, card, exact,
                (exact.get('hareruyaCatalogCategoryCandidates') or {}).get('cards'))
            if directory:
                rows[-1]['catalogCategoryEvidence'] = directory
                rows[-1]['identityMethod'] = 'pinnedShopDirectoryPhysicalPrint'
            category = category_pair_evidence(row, card, exact,
                (exact.get('hareruyaCategoryCandidates') or {}).get('cards'))
            if category:
                rows[-1]['categoryEvidence'] = category
                rows[-1]['identityMethod'] = 'explicitSourceCategoryPhysicalPrint'
            rainbow = hareruya_rainbow_evidence(row, exact.get('hareruyaRainbowSplitEvidence'))
            surge = hareruya_surge_evidence(row, exact.get('hareruyaSurgeSplitEvidence'))
            star = hareruya_sld_star_evidence(row, exact.get('hareruyaSLDStarSplitEvidence'))
            if star:
                rows[-1]['hareruyaIdentityRepairEvidence'] = star
                rows[-1]['identityMethod'] = 'explicitSLDTreatmentStarSplit'
            if surge:
                rows[-1]['hareruyaIdentityRepairEvidence'] = surge
                rows[-1]['identityMethod'] = 'explicit40KSurgeFoilStarSplit'
            if rainbow:
                rows[-1]['hareruyaIdentityRepairEvidence'] = rainbow
                rows[-1]['identityMethod'] = 'explicitSLDRainbowFoilStarSplit'
            promo = promo_pair_evidence(row, card, exact)
            if promo:
                rows[-1]['promoEvidence'] = promo
                rows[-1]['promoType'] = promo['promoType']
                rows[-1]['identityMethod'] = 'explicitPromotionalPhysicalPrint'
            if card.get('ckIdentityRepairEvidence'):
                rows[-1]['ckIdentityRepairEvidence'] = card['ckIdentityRepairEvidence']
                rows[-1]['ckSourceIdentity'] = {'scryfallId': card['sourceScryfallId'],
                    'collectorNumber': card['sourceCollectorNumber'], 'set': card['sourceScryfallSet']}
            physical = None if rows[-1].get("sldExactEvidence") else embedded_print(row)
            if physical:
                rows[-1]['identityMethod'] = 'explicitOriginalSetCollector'
                rows[-1]['embeddedPrintEvidence'] = {
                    'sourceCategory': row['set'], 'sourceTitle': row['variation'],
                    'targetSet': physical[0], 'targetCollectorNumber': number(physical[1])}
        counts[quote_status] += 1
        counts["matched" if card else "unmatched"] += 1
        counts["observed30Days"] += int(observation["coverageComplete"])
    rows.sort(key=lambda r: (r["spreadJpy"] is None, -(r["spreadJpy"] or 0), r["name"], r["key"]))
    summary = {"path": CATALOG.name, "items": len(rows), "transportDays": TRANSPORT_DAYS,
               "identityReasons": dict(identity_reasons), **dict(counts)}
    summary["pending"] = sum(counts[k] for k in ("historical", "failed", "unknown"))
    return {"meta": {"generatedAt": at, **summary}, "items": rows}


def build_feed(hareruya, retail, fx, identities, previous, at, failures=(), history=None, resolutions=None):
    hareruya = {**hareruya, 'items': [repair_stored_title_names(row) for row in hareruya.get('items', [])]}
    candidates, reasons, counts = preliminaries(hareruya, retail, fx, at, resolutions, identities)
    valid = []
    for row, card, identity in candidates:
        exact = identities.get(card["scryfallId"])
        reason = "identityMissing" if not exact else "identityMismatch"
        if not valid_print(row, card, identity, exact):
            reasons[f"{row['productId']}|EN"] = reason
            counts[reason] += 1
            continue
        valid.append((row, card, identity, exact))
    by_print = Counter((card["scryfallId"], identity[2]) for row, card, identity, exact in valid)
    identity_index = ck_identity_index(retail.get('cards', []), identities)
    parsed = [(row, *hareruya_identity(row, resolutions, at)) for row in hareruya.get('items', [])
              if row.get('language') == 'EN']
    by_identity = count_candidate_identities(parsed, identity_index, identities)
    items = []
    rate = decimal(fx.get("rates", {}).get("JPY"))
    for row, card, identity, exact in valid:
        if by_print[(card["scryfallId"], identity[2])] > 1 or by_identity[identity] > 1:
            reasons[f"{row['productId']}|EN"] = "ambiguousHareruya"
            counts["ambiguousHareruya"] += 1
            continue
        usd = decimal(card["conditions"]["nm_price"])
        cost = usd * rate
        buy = decimal(row["buy"]["EN"])
        spread = buy - cost
        images = exact.get("image_uris") or (exact.get("card_faces") or [{}])[0].get("image_uris") or {}
        items.append({"key": f"{row['productId']}|EN|{card['sku']}", "productId": row["productId"],
                      "name": exact.get("name", row["name"]), "cn": card.get("cn", ""), "nameJa": row.get("nameJa", ""),
                      "set": exact["set"].upper(), "collectorNumber": exact["collector_number"],
                      "hareruyaSet": row["set"], "hareruyaVariation": row["variation"], "finish": identity[2],
                      "language": "EN", "condition": "NM", "ckSku": card["sku"], "scryfallId": card["scryfallId"],
                      "ckRetailUsd": float(usd), "ckRetailJpy": float(cost), "ckNmQty": int(card["conditions"]["nm_qty"]),
                      "hareruyaBuyJpy": int(buy), "spreadJpy": float(spread), "spreadPct": round(float(spread / cost * 100), 2),
                      "ckCapturedAt": retail["meta"]["capturedAt"], "hareruyaCapturedAt": row["buyCapturedAt"],
                      "image": images.get("normal", ""), "ckUrl": card["ckUrl"],
                      "hareruyaUrl": f"https://www.hareruyamtg.com/ja/purchase/detail/{row['productId']}?lang=EN",
                      "treatmentEvidence": treatment_evidence(row, card, identity, exact),
                      "scryfallUrl": exact.get("scryfall_uri", "")})
        sld_exact = sld_exact_pair_evidence(row, card, exact.get('sldExactProof'))
        if sld_exact:
            items[-1]['sldExactEvidence'] = sld_exact
        rainbow = hareruya_rainbow_evidence(row, exact.get('hareruyaRainbowSplitEvidence'))
        event = event_pair_evidence(row, card, exact, exact.get('hareruyaEventCandidates'), exact.get('hareruyaEventCKClaims'))
        if event: items[-1]['eventEvidence'] = event
        numbered = numbered_product_pair_evidence(row, card, exact, (exact.get('hareruyaNumberedProductCandidates') or {}).get('cards'))
        if numbered:
            items[-1]['numberedProductEvidence'] = numbered
        product = catalog_product_pair_evidence(row, card, exact, (exact.get('hareruyaCatalogProductCandidates') or {}).get('cards'))
        if product:
            items[-1]['catalogProductEvidence'] = product
        named = named_pair_evidence(row, card, exact, (exact.get('hareruyaNamedProductCandidates') or {}).get('cards'))
        if named:
            items[-1]['namedProductEvidence'] = named
        anniversary = thirtieth_pair_evidence(row, card, exact, (exact.get('hareruya30ACandidates') or {}).get('cards'))
        if anniversary:
            items[-1]['anniversaryEvidence'] = anniversary
        directory = catalog_category_pair_evidence(row, card, exact,
            (exact.get('hareruyaCatalogCategoryCandidates') or {}).get('cards'))
        if directory:
            items[-1]['catalogCategoryEvidence'] = directory
        surge = hareruya_surge_evidence(row, exact.get('hareruyaSurgeSplitEvidence'))
        star = hareruya_sld_star_evidence(row, exact.get('hareruyaSLDStarSplitEvidence'))
        if star:
            items[-1]['hareruyaIdentityRepairEvidence'] = star
        if surge:
            items[-1]['hareruyaIdentityRepairEvidence'] = surge
        if rainbow:
            items[-1]['hareruyaIdentityRepairEvidence'] = rainbow
        promo = promo_pair_evidence(row, card, exact)
        if promo:
            items[-1]['promoEvidence'] = promo
            items[-1]['promoType'] = promo['promoType']
        category = category_pair_evidence(row, card, exact,
            (exact.get('hareruyaCategoryCandidates') or {}).get('cards'))
        if category:
            items[-1]['categoryEvidence'] = category
        if card.get('ckIdentityRepairEvidence'):
            items[-1]['ckIdentityRepairEvidence'] = card['ckIdentityRepairEvidence']
            items[-1]['ckSourceIdentity'] = {'scryfallId': card['sourceScryfallId'],
                'collectorNumber': card['sourceCollectorNumber'], 'set': card['sourceScryfallSet']}
    items.sort(key=lambda r: (-r["spreadJpy"], r["key"]))
    now_by_key = {r["key"]: r for r in items}
    old_by_key = {r["key"]: r for r in previous.get("items", [])}
    events = list(previous.get("events", []))
    added, removed = 0, 0
    if previous:
        for key in now_by_key.keys() - old_by_key.keys():
            card = now_by_key[key]
            events.append({"at": at, "type": "added", "key": key, "name": card["name"],
                           "version": f"{card['set']} #{card['collectorNumber']} {card['finish']}", "reason": "CK 售价低于晴屋收价"})
            added += 1
        for key in old_by_key.keys() - now_by_key.keys():
            card = old_by_key[key]
            reason = reasons.get(f"{card['productId']}|EN", "notObserved")
            events.append({"at": at, "type": "removed", "key": key, "name": card["name"],
                           "version": f"{card['set']} #{card['collectorNumber']} {card['finish']}", "reason": REASONS[reason]})
            removed += 1
    cutoff = timestamp(at) - timedelta(days=7)
    events = sorted((e for e in events if timestamp(e["at"]) >= cutoff), key=lambda e: (e["at"], e["key"]), reverse=True)[:500]
    catalog = build_catalog(hareruya, retail, fx, identities, history or {}, at, resolutions)
    reverse = sorted((r for r in catalog["items"] if r["reverseEligible"]), key=lambda r: -r["reverseBufferJpy"])
    rotation = hareruya.get("meta", {}).get("catalogRotation", {})
    partitions = rotation.get("partitions", [])
    next_part = partitions[rotation.get("cursor", 0) % len(partitions)] if partitions else {}
    capture = hareruya.get("meta", {}).get("catalogCapture", {})
    rotation_summary = {"series":len(partitions), "completedSeries":sum(bool(p.get("completedPasses")) for p in partitions),
                        "lastRunPages":capture.get("pagesCompleted", 0), "lastRunRows":capture.get("rows", 0),
                        "nextSeries":next_part.get("name", ""), "nextPage":next_part.get("nextPage", 1),
                        "blockedUntil":rotation.get("blockedUntil")}
    return {"meta": {"generatedAt": at, "hareruyaDataAt": hareruya.get("meta", {}).get("generatedAt"),
                     "ckCapturedAt": retail.get("meta", {}).get("capturedAt"), "ckSourceCreatedAtRaw": retail.get("meta", {}).get("sourceCreatedAtRaw"),
                     "fxAt": fx.get("sourceAt"), "usdJpy": float(rate), "usdCny": float(decimal(fx.get("rates", {}).get("CNY"))),
                     "fxSource": FX_URL, "ckSource": CK_URL, "hareruyaSource": "https://www.hareruyamtg.com/ja/purchase/",
                     "status": "partial" if failures else "ok", "failures": list(failures), "maxAgeHours": AGES,
                     "rule": "CK EN NM in-stock retail USD * USDJPY < Hareruya EN NM buy JPY",
                     "automatic": True, "items": len(items), "reverseItems": len(reverse), "catalog": catalog["meta"], "screenedEnglish": counts.pop("englishRows", 0),
                     "catalogRotation":rotation_summary,
                     "excluded": dict(counts), "refreshIntervalMinutes": 30,
                     "initialBaseline": not bool(previous), "lastRunAdded": added, "lastRunRemoved": removed},
            "items": items, "reverseItems": reverse, "events": events, "catalog": catalog}


def read_json(path, zipped=False, default=None):
    if path.name in {"hareruya_prices.json", "hareruya_prices.json.gz"}:
        from hareruya_storage import read_capture
        return read_capture(path)
    if not path.exists():
        return default if default is not None else {}
    with (gzip.open(path, "rt", encoding="utf-8") if zipped else path.open(encoding="utf-8")) as handle:
        return json.load(handle)


def write_json(path, payload, zipped=False):
    temp = path.with_suffix(".tmp")
    with (gzip.open(temp, "wt", encoding="utf-8") if zipped else temp.open("w", encoding="utf-8")) as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        handle.write("\n")
    temp.replace(path)


def fetch_json(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": "ck-mtg-buylist-viewer/1.0", "Accept": "application/json"}
    if data:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers)
    with build_opener(ProxyHandler({})).open(request, timeout=120) as response:
        return json.load(response)


def refresh_resolutions(hareruya, metadata, resolutions, identities, at, limit, failures):
    known = {(normalized(c.get("name")), str(c.get("scryfallSet", "")).lower()) for c in metadata.get("cards", [])}
    pending = {}
    for row in hareruya.get("items", []):
        if row.get("language") != "EN" or hareruya_identity(row)[1] != "numberMissing":
            continue
        title = row.get("variation", "")
        match = re.fullmatch(r"([A-Z0-9]{2,5})(?:-(BF|BS|EX))?", row.get("set", ""))
        if not match:
            continue
        code = SET_ALIASES.get(match[1], match[1].lower())
        if (normalized(row.get("name")), code) not in known:
            continue
        finish = hareruya_treatment(title)
        key = resolution_key(row, code, finish)
        if key in resolutions and fresh(resolutions[key].get("checkedAt"), at, 168):
            continue
        pending[key] = (row, code)
    ordered = sorted(pending.items(), key=lambda p: -decimal(p[1][0].get("buy", {}).get("EN")))[:limit]
    stopped = Event()
    def lookup(item):
        key, (row, code) = item
        if stopped.is_set():
            return key, None, None
        query = f'!{json.dumps(row["name"],ensure_ascii=False)} set:{code} lang:en'
        url = "https://api.scryfall.com/cards/search?" + urlencode({"q": query, "unique": "prints", "include_extras": "true", "include_variations": "true"})
        try:
            time.sleep(0.35)
            response = fetch_json(url)
            if response.get("object") != "list" or not isinstance(response.get("data"), list):
                raise ValueError("invalid exact-print search response")
            cards = []
            for card in response["data"]:
                exact = {k: card.get(k) for k in ("id", "name", "flavor_name", "printed_name", "oracle_id", "lang", "set", "collector_number", "layout", "type_line", "attraction_lights", "finishes", "promo_types", "oversized", "digital", "card_faces", "image_uris", "scryfall_uri")}
                exact["promo_types"] = card.get("promo_types") or []
                cards.append(exact)
            return key, {"query": query, "source": url, "checkedAt": iso_now(), "complete": response.get("has_more") is False, "cards": cards}, None
        except HTTPError as error:
            if error.code == 404:
                return key, {"query": query, "source": url, "checkedAt": iso_now(), "complete": True, "cards": []}, None
            else:
                stopped.set()
                return key, None, f"Scryfall print resolution: HTTP {error.code}; previous proofs retained"
        except Exception as error:
            stopped.set()
            return key, None, f"Scryfall print resolution: {type(error).__name__}; previous proofs retained"
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(lookup, item) for item in ordered]
        completed = 0
        for future in as_completed(futures):
            key, entry, error = future.result()
            if error and error not in failures:
                failures.append(error)
            if entry:
                resolutions[key] = entry
                identities.update({c["id"]:c for c in entry["cards"]})
                write_json(RESOLUTIONS, resolutions, zipped=True)
                write_json(IDENTITIES, identities, zipped=True)
                completed += 1
                if completed % 20 == 0:
                    print(json.dumps({"printProofsCompleted":completed,"requested":len(ordered)}), flush=True)


def refresh(ck_path=None, fx_path=None, no_network=False, resolution_limit=120, bulk_manifest=None, bulk_path=None):
    at = iso_now()
    hareruya = read_json(ROOT / "hareruya_prices.json")
    hareruya['items'] = [repair_stored_title_names(row) for row in hareruya.get('items', [])]
    metadata = read_json(ROOT / "data.json.gz", zipped=True) if not no_network else {}
    failures = []
    if hareruya.get("meta", {}).get("status") == "partial":
        failures.append("Hareruya: partial capture; invalid rows excluded")
    retail = read_json(RETAIL, zipped=True)
    fx = read_json(FX)
    identities = read_json(IDENTITIES, zipped=True)
    resolutions = read_json(RESOLUTIONS, zipped=True)
    if not no_network:
        from hareruya_bulk_prints import acquire, read_cards, build_proofs
        try:
            if bulk_manifest and bulk_path:
                record = next(r for r in read_json(bulk_manifest)["data"] if r.get("type") == "default_cards")
                bulk_meta = {"source":record.get("jsonl_download_uri") or record.get("download_uri"), "updated_at":record["updated_at"]}
                if not fresh(bulk_meta["updated_at"], iso_now(), 30):
                    raise ValueError("supplied bulk manifest is stale")
                path = bulk_path
            else:
                path, bulk_meta = acquire(ROOT / ".cache/hareruya-scryfall", iso_now())
            total = [0]
            def checked_cards():
                for card in read_cards(path):
                    total[0] += 1
                    yield card
                if total[0] < 10000:
                    raise ValueError("default-card bulk unexpectedly small")
            proofs, exacts = build_proofs(checked_cards(), hareruya, iso_now(), bulk_meta["source"], bulk_meta["updated_at"])
            if not bulk_path:
                bulk_meta.update(validated=True, records=total[0])
                write_json(ROOT / ".cache/hareruya-scryfall/default-meta.json", bulk_meta)
            for key, proof in proofs.items():
                if timestamp(resolutions.get(key, {}).get("checkedAt")) <= timestamp(proof["checkedAt"]):
                    resolutions[key] = proof
            identities.update(exacts)
            for entry in resolutions.values():
                if timestamp(entry.get("checkedAt")) > timestamp(bulk_meta["updated_at"]):
                    identities.update({card["id"]:card for card in entry.get("cards", [])})
            write_json(IDENTITIES, identities, zipped=True)
            print(json.dumps({"bulkRecords":total[0], "completePrintGroups":len(proofs), "exactPrints":len(exacts)}), flush=True)
        except Exception as error:
            failures.append(f"Scryfall bulk: {type(error).__name__}; retained proofs and bounded API fallback used")
            refresh_resolutions(hareruya, metadata, resolutions, identities, iso_now(), resolution_limit, failures)
    write_json(RESOLUTIONS, resolutions, zipped=True)
    requested = {identity for row in hareruya.get("items", []) if row.get("language") == "EN" for identity, _ in [hareruya_identity(row, resolutions, iso_now())] if identity}
    if not no_network:
        try:
            raw = read_json(ck_path) if ck_path else fetch_json(CK_URL)
            if len(raw.get("data", [])) < 1000:
                raise ValueError("CK snapshot unexpectedly small")
            captured = datetime.fromtimestamp(ck_path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds") if ck_path else iso_now()
            retail = compact_retail(raw, metadata, requested, captured, identities=identities)
            write_json(RETAIL, retail, zipped=True)
        except Exception as error:
            failures.append(f"CK: {type(error).__name__}; previous capture retained")
        try:
            current = read_json(fx_path) if fx_path else fetch_json(FX_URL)
            if current.get("result") != "success" or current.get("base_code") != "USD" or decimal(current.get("rates", {}).get("JPY")) <= 0:
                raise ValueError("USD/JPY quote missing")
            fx = {"base_code": "USD", "rates": {k: current["rates"][k] for k in ("JPY", "CNY")},
                  "sourceAt": datetime.fromtimestamp(current["time_last_update_unix"], timezone.utc).isoformat(timespec="seconds"), "acquiredAt": iso_now()}
            write_json(FX, fx)
        except Exception as error:
            failures.append(f"FX: {type(error).__name__}; previous rate retained")
    # Acquisition may take minutes; evaluate freshness at the completed capture time.
    at = iso_now()
    # Identity verification covers historical quotes too; freshness only gates the live board.
    missing = sorted({c["scryfallId"] for c in retail.get("cards", [])
                      if c.get("scryfallId") and c["scryfallId"] not in identities})
    if not no_network:
        for offset in range(0, len(missing), 75):
            batch = missing[offset:offset + 75]
            try:
                response = fetch_json(COLLECTION_URL, {"identifiers": [{"id": sid} for sid in batch]})
                for card in response.get("data", []):
                    if card.get("id") in batch:
                        identities[card["id"]] = {k: card.get(k) for k in ("id", "name", "flavor_name", "printed_name", "oracle_id", "lang", "set", "collector_number", "layout", "type_line", "attraction_lights", "finishes", "promo_types", "oversized", "digital", "card_faces", "image_uris", "scryfall_uri")}
                        identities[card["id"]]["promo_types"] = card.get("promo_types") or []
                write_json(IDENTITIES, identities, zipped=True)
                time.sleep(0.12)
            except Exception as error:
                failures.append(f"Scryfall: {type(error).__name__}; unverified identities excluded")
    feed = build_feed(hareruya, retail, fx, identities, read_json(FEED), iso_now(), failures, read_json(HISTORY, zipped=True), resolutions)
    write_json(CATALOG, feed.pop("catalog"), zipped=True)
    write_json(FEED, feed)
    print(json.dumps(feed["meta"], ensure_ascii=False))
    return feed


def validate_outputs():
    feed = read_json(FEED)
    hareruya = read_json(ROOT / "hareruya_prices.json")
    retail = read_json(RETAIL, zipped=True)
    fx = read_json(FX)
    identities = read_json(IDENTITIES, zipped=True)
    history = read_json(HISTORY, zipped=True)
    catalog = read_json(CATALOG, zipped=True)
    resolutions = read_json(RESOLUTIONS, zipped=True)
    assert feed["meta"]["hareruyaDataAt"] == hareruya["meta"]["generatedAt"]
    rebuilt = build_feed(hareruya, retail, fx, identities, {}, feed["meta"]["generatedAt"], history=history, resolutions=resolutions)
    assert feed["items"] == rebuilt["items"], "published rows differ from verified same-print quotes"
    assert len({r["key"] for r in feed["items"]}) == len(feed["items"])
    assert all(r["spreadJpy"] > 0 and r["ckNmQty"] > 0 and r["language"] == "EN" and r["condition"] == "NM" for r in feed["items"])
    assert feed["meta"]["items"] == len(feed["items"])
    assert feed["reverseItems"] == rebuilt["reverseItems"]
    assert all(r["reverseEligible"] and r["hareruyaNmQty"] > 0 and r["ckBuyingQty"] > 0 and decimal(r["hareruyaSaleJpy"]) < decimal(r["ckCashUsd"]) * decimal(feed["meta"]["usdJpy"]) * Decimal("0.7") for r in feed["reverseItems"])
    assert catalog == rebuilt["catalog"], "full English search catalogue differs from retained source quotes"
    assert feed["meta"]["catalog"] == catalog["meta"]
    catalog_by_product = {r["productId"]:r for r in catalog["items"]}
    assert all(catalog_by_product[r["productId"]]["matchStatus"] == "verified" and catalog_by_product[r["productId"]]["ckSku"] == r["ckSku"] for r in feed["items"])
    expected = {f"{r['productId']}|EN" for r in hareruya["items"] if r.get("language") == "EN"}
    assert {r["key"] for r in catalog["items"]} == expected and len(catalog["items"]) == len(expected)
    print(f"Validated {len(feed['items'])} live opportunities and all {len(expected)} English search records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ck-json", type=Path)
    parser.add_argument("--fx-json", type=Path)
    parser.add_argument("--no-network", action="store_true")
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--resolution-limit", type=int, default=120)
    parser.add_argument("--scryfall-bulk", type=Path)
    parser.add_argument("--bulk-manifest", type=Path)
    args = parser.parse_args()
    if args.validate:
        validate_outputs()
    else:
        if not 0 <= args.resolution_limit <= 500:
            parser.error("resolution limit must be between 0 and 500")
        if bool(args.scryfall_bulk) != bool(args.bulk_manifest):
            parser.error("supplied bulk file and official manifest must be used together")
        refresh(args.ck_json, args.fx_json, args.no_network, args.resolution_limit, args.bulk_manifest, args.scryfall_bulk)
