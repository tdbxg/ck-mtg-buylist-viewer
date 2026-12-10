#!/usr/bin/env python3
"""Resolve Chinese names (cn) for Hareruya rows into a compact productId -> cn map.

Kept separate from hareruya_prices.json because the snapshot already nears
GitHub's 100 MB limit; the map is gzip-compressed and small.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from hareruya_bulk_prints import read_cards  # noqa: E402
from match_cardrush_buylist import number  # noqa: E402
from build_hareruya_opportunities import SET_ALIASES, name_key  # noqa: E402
from build_cardrush_hareruya_compare import parse_hareruya_set, sku_set_code  # noqa: E402

PRICES_PATH = ROOT / "hareruya_prices.json"
SKUS_PATH = ROOT / "hareruya_skus.json.gz"
RESOLUTIONS_PATH = ROOT / "hareruya_ck_resolutions.json.gz"
CK_PATH = ROOT / "data.json.gz"
BULK_PATH = ROOT / ".cache" / "hareruya-scryfall" / "default.jsonl.gz"
OUTPUT_PATH = ROOT / "hareruya_cn.json.gz"


def main() -> int:
    from hareruya_storage import read_capture
    prices = read_capture(PRICES_PATH)

    cn_by_sid: dict[str, str] = {}
    if CK_PATH.exists():
        ck = json.loads(gzip.open(CK_PATH, "rt", encoding="utf-8").read())
        for card in ck.get("cards", []):
            sid, cn = card.get("scryfallId"), card.get("cn")
            if sid and cn:
                cn_by_sid.setdefault(sid, cn)

    by_setnum: dict[tuple[str, str], set[str]] = {}
    if BULK_PATH.exists():
        for card in read_cards(BULK_PATH):
            s, n = card.get("set"), number(card.get("collector_number"))
            if s and n:
                by_setnum.setdefault((s, n), set()).add(card.get("id"))

    resolutions: dict[str, dict] = {}
    if RESOLUTIONS_PATH.exists():
        resolutions = json.loads(gzip.open(RESOLUTIONS_PATH, "rt", encoding="utf-8").read())

    skus: dict[str, dict] = {}
    if SKUS_PATH.exists():
        skus = json.loads(gzip.open(SKUS_PATH, "rt", encoding="utf-8").read())

    def unique_sid(ids: set[str]) -> str | None:
        return next(iter(ids)) if ids and len(ids) == 1 else None

    out: dict[str, str] = {}
    for it in prices.get("items", []):
        pid = str(it.get("productId") or "")
        if not pid or pid in out:
            continue
        raw_set = it.get("set") or ""
        base, _treat = parse_hareruya_set(raw_set)
        num = number(it.get("collectorNumber"))
        sid = None
        if num and base:
            sid = unique_sid(by_setnum.get((base, num)))
        if not sid:
            sku = skus.get(pid)
            if sku and sku.get("number"):
                sku_set, _pre = sku_set_code(sku.get("set", ""))
                ids = by_setnum.get((sku_set, number(sku.get("number"))))
                if sku.get("foil"):
                    ids = (ids or set()) | by_setnum.get((sku_set, number(sku.get("number")) + "★"), set())
                sid = unique_sid(ids)
        if not sid and base:
            finish = "foil" if it.get("foil") else "nonfoil"
            entry = resolutions.get(f"{name_key(it.get('name'))}|{base}|{finish}")
            if entry and entry.get("complete") is True:
                cards = entry.get("cards") or []
                if len(cards) == 1:
                    sid = cards[0].get("id")
        if sid and sid in cn_by_sid:
            out[pid] = cn_by_sid[sid]

    encoded = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = OUTPUT_PATH.with_suffix(".gz.tmp")
    tmp.write_bytes(gzip.compress(encoded, compresslevel=9, mtime=0))
    tmp.replace(OUTPUT_PATH)
    print(json.dumps({"cnItems": len(out), "total": len(prices.get("items", []))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
