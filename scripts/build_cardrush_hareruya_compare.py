#!/usr/bin/env python3
"""Build a multi-store (Card Rush + Hareruya) buy price comparison table.

This is a UNION, not a Card-Rush-only intersection: every Hareruya row that can
be uniquely resolved to a Scryfall printing is included, even when Card Rush
does not buy that card. Where both stores price the same printing + foil +
language, both prices sit side by side.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from build_hareruya_opportunities import SET_ALIASES, name_key
from hareruya_bulk_prints import read_cards

ROOT = Path(__file__).resolve().parents[1]
CARDRUSH_PATH = ROOT / "cardrush_buylist_matched.json.gz"
HARERUYA_PATH = ROOT / "hareruya_prices_light.json.gz"
RESOLUTIONS_PATH = ROOT / "hareruya_ck_resolutions.json.gz"
CK_PATH = ROOT / "data.json.gz"
BULK_PATH = ROOT / ".cache" / "hareruya-scryfall" / "default.jsonl.gz"
OUTPUT_PATH = ROOT / "cardrush_hareruya_compare.json.gz"


def hareruya_set_code(raw: str) -> str | None:
    match = __import__("re").fullmatch(r"([A-Za-z0-9]{2,6})", (raw or "").strip())
    if not match:
        return None
    code = match.group(1)
    return SET_ALIASES.get(code, code.lower())


def card_image(card: dict[str, Any]) -> str:
    images = card.get("image_uris") or {}
    if not images and card.get("card_faces"):
        faces = card["card_faces"]
        if faces:
            images = faces[0].get("image_uris") or {}
    return images.get("normal") or images.get("large") or images.get("small") or ""


def lang_of(raw: str) -> str:
    return "JP" if raw == "日本語" else ("EN" if raw == "英語" else raw)


def resolve_hareruya(items: list[dict[str, Any]], resolutions: dict[str, Any]) -> dict[tuple[str, bool, str], dict[str, Any]]:
    """(scryfallId, foil, language) -> Hareruya buy price + metadata."""
    out: dict[tuple[str, bool, str], dict[str, Any]] = {}
    for it in items:
        code = hareruya_set_code(it.get("set"))
        if not code:
            continue
        foil = bool(it.get("foil"))
        finish = "foil" if foil else "nonfoil"
        key = f"{name_key(it.get('name'))}|{code}|{finish}"
        entry = resolutions.get(key)
        if not entry or entry.get("complete") is not True:
            continue
        cards = entry.get("cards") or []
        if len(cards) != 1:
            continue
        card = cards[0]
        sid = card.get("id")
        if not sid:
            continue
        buy = it.get("buy") or {}
        for lang in ("EN", "JP"):
            price = buy.get(lang)
            if price is None:
                continue
            out[(sid, foil, lang)] = {
                "price": int(price),
                "buyUrl": str(it.get("buyUrl") or ""),
                "name": it.get("name") or "",
                "nameJa": it.get("nameJa") or "",
                "set": card.get("set") or code,
                "number": str(card.get("collector_number") or ""),
                "image": card_image(card),
            }
    return out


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

    cr_map: dict[tuple[str, bool, str], dict[str, Any]] = {}
    for row in cr.get("items", []):
        sid = row.get("scryfallId")
        lang = lang_of(row.get("language") or "")
        if not sid or lang not in ("EN", "JP"):
            continue
        cr_map[(sid, bool(row.get("foil")), lang)] = row

    hr_map = resolve_hareruya(hr.get("items", []), resolutions)

    keys = set(cr_map) | set(hr_map)
    wanted_ids = {k[0] for k in keys}
    bulk_info: dict[str, dict[str, Any]] = {}
    if BULK_PATH.exists():
        for card in read_cards(BULK_PATH):
            if card.get("id") in wanted_ids:
                bulk_info[card["id"]] = {
                    "name": card.get("name") or "",
                    "set": card.get("set") or "",
                    "number": str(card.get("collector_number") or ""),
                    "rarity": card.get("rarity") or "",
                    "releasedAt": card.get("released_at") or "",
                    "image": card_image(card),
                }

    items: list[dict[str, Any]] = []
    for key in keys:
        sid, foil, lang = key
        crow = cr_map.get(key, {})
        hrow = hr_map.get(key, {})
        info = bulk_info.get(sid, {})
        name_en = crow.get("scryfallName") or hrow.get("name") or info.get("name") or ""
        items.append({
            "scryfallId": sid,
            "name": name_en,
            "cn": cn_by_scryfall.get(sid, ""),
            "nameJa": crow.get("nameJa") or hrow.get("nameJa") or "",
            "set": info.get("set") or crow.get("set") or hrow.get("set") or "",
            "collectorNumber": info.get("number") or crow.get("collectorNumber") or hrow.get("number") or "",
            "foil": foil,
            "language": lang,
            "image": info.get("image") or crow.get("image") or hrow.get("image") or "",
            "rarity": info.get("rarity") or crow.get("rarity") or "",
            "releasedAt": info.get("releasedAt") or crow.get("releasedAt") or "",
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
