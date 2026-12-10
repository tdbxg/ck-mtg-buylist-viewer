#!/usr/bin/env python3
"""Merge collected Hareruya list-price + stock data into hareruya_prices.json."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SALES_PATH = ROOT / "hareruya_sales.json.gz"
PRICES_PATH = ROOT / "hareruya_prices.json"


def main() -> int:
    sales = json.loads(gzip.open(SALES_PATH, "rt", encoding="utf-8").read())
    from hareruya_storage import read_capture
    payload = read_capture(PRICES_PATH)
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    merged = 0
    for item in payload.get("items", []):
        pid = str(item.get("productId") or "")
        entry = sales.get(pid)
        if not entry:
            continue
        item["sale"] = entry.get("sale", {})
        item["stock"] = entry.get("stock", {})
        item["saleCapturedAt"] = now
        item["retailVerified"] = True
        item["saleCaptureError"] = ""
        merged += 1
    meta = payload.setdefault("meta", {})
    meta["verifiedRetailItems"] = sum(bool(i.get("retailVerified")) for i in payload.get("items", []))
    meta["stockItems"] = sum(bool(i.get("stock")) for i in payload.get("items", []))
    meta["salesCapturedAt"] = now
    PRICES_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"merged": merged, "verifiedRetailItems": meta["verifiedRetailItems"],
                      "stockItems": meta["stockItems"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
