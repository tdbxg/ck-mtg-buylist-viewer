#!/usr/bin/env python3
"""Build a multi-store (Card Rush + Hareruya) buy price comparison table.

This is a UNION, not a Card-Rush-only intersection. Hareruya rows are resolved
to Scryfall printings in two passes:

1. Preferred: ``set(from the Hareruya tag, suffix stripped) + collector number
   + finish`` against the Scryfall bulk. This is precise and matches the way
   Card Rush rows are resolved.
2. Fallback: the existing ``name_key|set|finish`` resolutions cache, accepted
   only when it is complete and unique.

Where both stores price the same printing + foil + language, both prices sit
side by side.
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
CK_PATH = ROOT / "data.json.gz"
BULK_PATH = ROOT / ".cache" / "hareruya-scryfall" / "default.jsonl.gz"
OUTPUT_PATH = ROOT / "cardrush_hareruya_compare.json.gz"

SET_RE = re.compile(r"([A-Za-z0-9]{2,6})(?:-([A-Za-z]{1,3}))?")


def card_image(card: dict[str, Any]) -> str:
    images = card.get("image_uris") or {}
    if not images and card.get("card_faces"):
        faces = card["card_faces"]
        if faces:
            images = faces[0].get("image_uris") or {}
    return images.get("normal") or images.get("large") or images.get("small") or ""


def parse_hareruya_set(raw: str) -> tuple[str | None, str]:
    match = SET_RE.fullmatch((raw or "").strip())
    if not match:
        return None, ""
    base = SET_ALIASES.get(match.group(1), match.group(1).lower())
    return base, (match.group(2) or "")


def lang_of(raw: str) -> str:
    return "JP" if raw == "日本語" else ("EN" if raw == "英語" else raw)


def resolve_hareruya(
    items: list[dict[str, Any]],
    resolutions: dict[str, Any],
    bulk_by_setnum: dict[tuple[str, str], list[dict[str, Any]]],
) -> dict[tuple[str, bool, str], dict[str, Any]]:
    """(scryfallId, foil, language) -> Hareruya buy price + metadata."""
    out: dict[tuple[str, bool, str], dict[str, Any]] = {}
    for it in items:
        raw_name = it.get("name") or ""
        lowered = raw_name.casefold()
        if "token" in lowered or "emblem" in lowered or "トークン" in raw_name or "エンブレム" in raw_name:
            # Tokens/emblems are not tradeable singles; their collector numbers
            # collide with real cards, so never match them.
            continue
        base, treatment = parse_hareruya_set(it.get("set"))
        if not base:
            continue
        raw_foil = it.get("foil")  # True / False / None(unknown)
        num = number(it.get("collectorNumber"))
        sid: str | None = None
        foil_flag: bool | None = None
        if num:
            cards = bulk_by_setnum.get((base, num))
            if cards:
                if treatment == "BF":
                    cards = [c for c in cards if c.get("border_color") == "borderless"]
                if len(cards) == 1:
                    card = cards[0]
                    finishes = card.get("finishes") or []
                    if raw_foil is None:
                        # Finish unknown (mostly JP rows): prefer nonfoil, fall
                        # back to foil when the printing is foil-only.
                        if "nonfoil" in finishes:
                            sid, foil_flag = card.get("id"), False
                        elif "foil" in finishes:
                            sid, foil_flag = card.get("id"), True
                    else:
                        want = "foil" if raw_foil else "nonfoil"
                        if want in finishes:
                            sid, foil_flag = card.get("id"), bool(raw_foil)
        if not sid:
            # Fall back to the name-cache; for unknown finish try both.
            for want in (["nonfoil", "foil"] if raw_foil is None else [("foil" if raw_foil else "nonfoil")]):
                key = f"{name_key(it.get('name'))}|{base}|{want}"
                entry = resolutions.get(key)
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
                "buyUrl": str(it.get("buyUrl") or ""),
                "name": it.get("name") or "",
                "nameJa": it.get("nameJa") or "",
            }
    return out


def load_bulk() -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]]]:
    info: dict[str, dict[str, Any]] = {}
    by_setnum: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if not BULK_PATH.exists():
        return info, by_setnum
    for card in read_cards(BULK_PATH):
        sid = card.get("id")
        if not sid:
            continue
        info[sid] = {
            "name": card.get("name") or "",
            "set": card.get("set") or "",
            "number": str(card.get("collector_number") or ""),
            "rarity": card.get("rarity") or "",
            "releasedAt": card.get("released_at") or "",
            "image": card_image(card),
        }
        n = number(card.get("collector_number"))
        if card.get("set") and n:
            by_setnum.setdefault((card["set"], n), []).append({
                "id": sid,
                "finishes": card.get("finishes") or [],
                "border_color": card.get("border_color"),
            })
    return info, by_setnum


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

    info, by_setnum = load_bulk()

    cr_map: dict[tuple[str, bool, str], dict[str, Any]] = {}
    for row in cr.get("items", []):
        sid = row.get("scryfallId")
        lang = lang_of(row.get("language") or "")
        if not sid or lang not in ("EN", "JP"):
            continue
        cr_map[(sid, bool(row.get("foil")), lang)] = row

    hr_map = resolve_hareruya(hr.get("items", []), resolutions, by_setnum)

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
            "cardrushUrl": ("https://cardrush.media/mtg/buying_prices?name=" + quote_plus(str(name_en))) if crow else "",
            "hareruyaBuyJpy": hrow.get("price"),
            "hareruyaUrl": hrow.get("buyUrl") or "",
        })

    items.sort(key=lambda r: (r["name"], r["set"], r["collectorNumber"], r["foil"], r["language"]))
    payload = {
        "meta": {
            "source": "cardrush_buylist_matched UNION hareruya_prices_light",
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
