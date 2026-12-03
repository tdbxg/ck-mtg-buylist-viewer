#!/usr/bin/env python3
"""Build a multi-store (Card Rush + Hareruya) buy price comparison table.

This is a UNION, not a Card-Rush-only intersection. Hareruya rows are resolved
to Scryfall printings in several passes:

1. ``set(from the tag, suffix stripped) + collector number + finish`` against
   the Scryfall bulk (the precise path).
2. Special Hareruya tag names are mapped explicitly:
   - ``Pスタンプ_XX``  -> prerelease printing in ``p{xx}``
   - ``PWシンボル付き再版`` -> The List (``plst``)
   - ``大判カード``    -> the oversized printing of the card
3. Fallback: the ``name_key|set|finish`` resolutions cache, when complete and
   unique.

Unknown foil status (mostly JP rows) prefers the nonfoil printing, then a
foil-only printing. Tokens/emblems are excluded. Where both stores price the
same printing + foil + language, both prices sit side by side.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from build_hareruya_opportunities import SET_ALIASES, name_key
from hareruya_bulk_prints import read_cards
from match_cardrush_buylist import number

ROOT = Path(__file__).resolve().parents[1]
CARDRUSH_PATH = ROOT / "cardrush_buylist_matched.json.gz"
HARERUYA_PATH = ROOT / "hareruya_prices_light.json.gz"
RESOLUTIONS_PATH = ROOT / "hareruya_ck_resolutions.json.gz"
HARERUYA_SKUS_PATH = ROOT / "hareruya_skus.json.gz"
CK_PATH = ROOT / "data.json.gz"
BULK_PATH = ROOT / ".cache" / "hareruya-scryfall" / "default.jsonl.gz"
OUTPUT_PATH = ROOT / "cardrush_hareruya_compare.json.gz"

SET_RE = re.compile(r"([A-Za-z0-9]{2,6})(?:-([A-Za-z]{1,3}))?")
P_STAMP_RE = re.compile(r"Pスタンプ_([A-Z0-9]{2,4})")


def card_image(card: dict[str, Any]) -> str:
    images = card.get("image_uris") or {}
    if not images and card.get("card_faces"):
        faces = card["card_faces"]
        if faces:
            images = faces[0].get("image_uris") or {}
    return images.get("normal") or images.get("large") or images.get("small") or ""


def parse_hareruya_set(raw: str) -> tuple[str | None, str]:
    text = (raw or "").strip()
    if P_STAMP_RE.fullmatch(text):
        return "p" + P_STAMP_RE.fullmatch(text).group(1).lower(), "prerelease"
    if text == "PWシンボル付き再版":
        return "plst", ""
    if text == "大判カード":
        return None, "oversized"
    match = SET_RE.fullmatch(text)
    if not match:
        return None, ""
    base = SET_ALIASES.get(match.group(1), match.group(1).lower())
    return base, (match.group(2) or "")


SKU_SET_MAP = {
    "CMA17": "cma",
    "Summer": "sum",
}
PRE_SET_RE = re.compile(r"PRE([A-Z0-9]{2,4})")


def sku_set_code(raw: str) -> tuple[str, bool]:
    """Map a Hareruya SKU set code to (scryfall_set, is_prerelease)."""
    if raw in SKU_SET_MAP:
        return SKU_SET_MAP[raw], False
    m = PRE_SET_RE.fullmatch(raw)
    if m:
        return "p" + m.group(1).lower(), True
    return SET_ALIASES.get(raw, raw.lower()), False


def lang_of(raw: str) -> str:
    return "JP" if raw == "日本語" else ("EN" if raw == "英語" else raw)


def english_name(nm: str) -> str:
    """Extract the English card name from Hareruya's wrapped formats."""
    m = re.search(r"《([^》]+)》", nm)
    if m:
        inner = m.group(1)
        if "/" in inner:
            return inner.split("/", 1)[1]
        return inner
    return nm


def pick(candidates: list[dict[str, Any]], raw_foil: Any) -> tuple[str | None, bool | None]:
    """Choose a unique candidate and its foil flag, or (None, None)."""
    if raw_foil is not None:
        want = "foil" if raw_foil else "nonfoil"
        hits = [c for c in candidates if want in c["finishes"]]
        return (hits[0]["id"], bool(raw_foil)) if len(hits) == 1 else (None, None)
    # Unknown finish: prefer nonfoil, then foil-only.
    hits = [c for c in candidates if "nonfoil" in c["finishes"]]
    if len(hits) == 1:
        return hits[0]["id"], False
    hits = [c for c in candidates if "foil" in c["finishes"]]
    if len(hits) == 1:
        return hits[0]["id"], True
    return None, None


def resolve_hareruya(
    items: list[dict[str, Any]],
    resolutions: dict[str, Any],
    by_setnum: dict[tuple[str, str], list[dict[str, Any]]],
    by_name: dict[str, list[dict[str, Any]]],
    skus: dict[str, Any],
    info: dict[str, dict[str, Any]],
) -> dict[tuple[str, bool, str], dict[str, Any]]:
    """(scryfallId, foil, language) -> Hareruya buy price + metadata."""
    out: dict[tuple[str, bool, str], dict[str, Any]] = {}
    for it in items:
        raw_name = it.get("name") or ""
        lowered = raw_name.casefold()
        if "token" in lowered or "emblem" in lowered or "トークン" in raw_name or "エンブレム" in raw_name:
            continue
        raw_foil = it.get("foil")  # True / False / None(unknown)
        raw_set = (it.get("set") or "").strip()
        sid: str | None = None
        foil_flag: bool | None = None

        stamp = P_STAMP_RE.fullmatch(raw_set)
        if stamp:
            target = "p" + stamp.group(1).lower()
            cands = [c for c in by_name.get(name_key(raw_name), [])
                     if c["set"] == target and "prerelease" in c["promo_types"]]
            sid, foil_flag = pick(cands, raw_foil)
        elif raw_set == "PWシンボル付き再版":
            cands = [c for c in by_name.get(name_key(raw_name), []) if c["set"] == "plst"]
            sid, foil_flag = pick(cands, raw_foil)
        elif raw_set == "大判カード":
            cands = [c for c in by_name.get(name_key(raw_name), []) if c["oversized"]]
            sid, foil_flag = pick(cands, raw_foil)
        else:
            base, treatment = parse_hareruya_set(raw_set)
            num = number(it.get("collectorNumber"))
            sku = skus.get(str(it.get("productId")))
            if not num and sku and sku.get("number"):
                sku_set, pre = sku_set_code(sku.get("set", ""))
                if pre:
                    # Prerelease: match by name in the promo set.
                    cands = [c for c in by_name.get(name_key(raw_name), [])
                             if c["set"] == sku_set and "prerelease" in c["promo_types"]]
                    if cands:
                        sid, foil_flag = pick(cands, raw_foil if raw_foil is not None else sku.get("foil"))
                else:
                    sku_num = number(sku.get("number"))
                    cands = list(by_setnum.get((sku_set, sku_num)) or [])
                    if sku.get("foil"):
                        # Old-set foils carry a star suffix on the collector number.
                        cands += list(by_setnum.get((sku_set, sku_num + "★")) or [])
                    if cands:
                        sid, foil_flag = pick(cands, raw_foil if raw_foil is not None else sku.get("foil"))
                        # Old sets use a different numbering than Scryfall; reject
                        # a number that resolves to a different card name.
                        if sid:
                            matched = info.get(sid, {}).get("name", "")
                            if matched and name_key(matched) != name_key(english_name(raw_name)):
                                sid, foil_flag = None, None
            if not sid and base:
                if num:
                    cards = by_setnum.get((base, num))
                    if cards:
                        if treatment == "BF":
                            cards = [c for c in cards if c.get("border_color") == "borderless"]
                        sid, foil_flag = pick(cards, raw_foil)
                if not sid:
                    wants = ["nonfoil", "foil"] if raw_foil is None else [("foil" if raw_foil else "nonfoil")]
                    for want in wants:
                        entry = resolutions.get(f"{name_key(raw_name)}|{base}|{want}")
                        if entry and entry.get("complete") is True:
                            cards = entry.get("cards") or []
                            if len(cards) == 1 and want in (cards[0].get("finishes") or []):
                                sid, foil_flag = cards[0].get("id"), (want == "foil")
                                break
        if not sid or foil_flag is None:
            continue
        buy = it.get("buy") or {}
        for lang in ("EN", "JP"):
            price = buy.get(lang)
            if price is None:
                continue
            out[(sid, foil_flag, lang)] = {
                "price": int(price),
                "capturedAt": it.get("buyCapturedAt") or it.get("capturedAt"),
                "buyUrl": str(it.get("buyUrl") or ""),
                "name": it.get("name") or "",
                "nameJa": it.get("nameJa") or "",
            }
    return out


def load_bulk() -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    info: dict[str, dict[str, Any]] = {}
    by_setnum: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_name: dict[str, list[dict[str, Any]]] = {}
    if not BULK_PATH.exists():
        return info, by_setnum, by_name
    for card in read_cards(BULK_PATH):
        sid = card.get("id")
        if not sid:
            continue
        finishes = card.get("finishes") or []
        info[sid] = {
            "name": card.get("name") or "",
            "set": card.get("set") or "",
            "number": str(card.get("collector_number") or ""),
            "rarity": card.get("rarity") or "",
            "releasedAt": card.get("released_at") or "",
            "image": card_image(card),
        }
        rec = {
            "id": sid,
            "set": card.get("set"),
            "finishes": finishes,
            "promo_types": card.get("promo_types") or [],
            "oversized": bool(card.get("oversized")),
            "border_color": card.get("border_color"),
        }
        n = number(card.get("collector_number"))
        if card.get("set") and n:
            by_setnum.setdefault((card["set"], n), []).append(rec)
        k = name_key(card.get("name"))
        if k:
            by_name.setdefault(k, []).append(rec)
    return info, by_setnum, by_name


def unique_cardrush_quotes(rows):
    """Never let input order choose between conflicting quotes for one print."""
    selected, conflicts = {}, set()
    for row in rows:
        sid = row.get("scryfallId")
        lang = lang_of(row.get("language") or "")
        if not sid or lang not in ("EN", "JP"):
            continue
        key = (sid, bool(row.get("foil")), lang)
        if key in selected and selected[key].get("buyPriceJpy") != row.get("buyPriceJpy"):
            conflicts.add(key)
        else:
            selected[key] = row
    return {key: row for key, row in selected.items() if key not in conflicts}, len(conflicts)


def main() -> int:
    cr = json.loads(gzip.open(CARDRUSH_PATH, "rt", encoding="utf-8").read())
    hr = json.loads(gzip.open(HARERUYA_PATH, "rt", encoding="utf-8").read())
    resolutions = json.loads(gzip.open(RESOLUTIONS_PATH, "rt", encoding="utf-8").read())

    cn_by_scryfall: dict[str, str] = {}
    if CK_PATH.exists():
        ck = json.loads(gzip.open(CK_PATH, "rt", encoding="utf-8").read())
        for card in ck.get("cards", []):
            sid, cn = card.get("scryfallId"), card.get("cn")
            if sid and cn:
                cn_by_scryfall.setdefault(sid, cn)

    info, by_setnum, by_name = load_bulk()

    cr_map, conflicting_quotes = unique_cardrush_quotes(cr.get("items", []))

    skus: dict[str, Any] = {}
    if HARERUYA_SKUS_PATH.exists():
        skus = json.loads(gzip.open(HARERUYA_SKUS_PATH, "rt", encoding="utf-8").read())
    hr_map = resolve_hareruya(hr.get("items", []), resolutions, by_setnum, by_name, skus, info)

    keys = set(cr_map) | set(hr_map)
    items: list[dict[str, Any]] = []
    for key in keys:
        sid, foil, lang = key
        crow = cr_map.get(key, {})
        hrow = hr_map.get(key, {})
        binfo = info.get(sid, {})
        name_en = crow.get("scryfallName") or hrow.get("name") or binfo.get("name") or ""
        items.append({
            "scryfallId": sid,
            "name": name_en,
            "cn": cn_by_scryfall.get(sid, ""),
            "nameJa": crow.get("nameJa") or hrow.get("nameJa") or "",
            "set": binfo.get("set") or crow.get("set") or "",
            "collectorNumber": binfo.get("number") or crow.get("collectorNumber") or "",
            "foil": foil,
            "language": lang,
            "image": binfo.get("image") or crow.get("image") or "",
            "rarity": binfo.get("rarity") or crow.get("rarity") or "",
            "releasedAt": binfo.get("releasedAt") or crow.get("releasedAt") or "",
            "isHot": bool(crow.get("isHot")),
            "displayCategory": crow.get("displayCategory") or "",
            "cardrushBuyJpy": crow.get("buyPriceJpy"),
            "cardrushCapturedAt": cr.get("meta", {}).get("collectedAt") if crow else None,
            "cardrushUrl": ("https://cardrush.media/mtg/buying_prices?name=" + quote_plus(str(name_en))) if crow else "",
            "hareruyaBuyJpy": hrow.get("price"),
            "hareruyaCapturedAt": hrow.get("capturedAt"),
            "hareruyaUrl": hrow.get("buyUrl") or "",
        })

    items.sort(key=lambda r: (r["name"], r["set"], r["collectorNumber"], r["foil"], r["language"]))
    payload = {
        "meta": {
            "source": "cardrush_buylist_matched UNION hareruya_prices_light",
            "cardrushCollectedAt": cr.get("meta", {}).get("collectedAt"),
            "cardrushConflictingPrintsExcluded": conflicting_quotes,
            "cardrushMatchExclusions": cr.get("meta", {}).get("reasons", {}),
            "hareruyaDataAt": hr.get("meta", {}).get("lastSuccessfulAt") or hr.get("meta", {}).get("generatedAt"),
            "items": len(items),
            "withHareruya": sum(1 for r in items if r["hareruyaBuyJpy"] is not None),
            "withCardrush": sum(1 for r in items if r["cardrushBuyJpy"] is not None),
            "hareruyaTotal": len(hr.get("items", [])),
        },
        "items": items,
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = OUTPUT_PATH.with_suffix(".gz.tmp")
    tmp.write_bytes(gzip.compress(encoded, compresslevel=9, mtime=0))
    tmp.replace(OUTPUT_PATH)
    print(json.dumps(payload["meta"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
