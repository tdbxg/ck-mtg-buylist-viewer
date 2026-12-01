#!/usr/bin/env python3
"""Collect Hareruya list prices (挂牌价) and stock (库存) for every product.

One product page (``/ja/products/detail/{id}``) exposes both the EN and JP
``priceTable`` tables, each carrying per-condition price and stock. This script
fetches one page per productId, extracts both languages' sale + stock, and
checkpoints progress so it can resume across runs.
"""

from __future__ import annotations

import gzip
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from hareruya_capture import detail_prices, detail_stocks

ROOT = Path(__file__).resolve().parents[1]
HARERUYA_PATH = ROOT / "hareruya_prices.json"
OUTPUT_PATH = ROOT / "hareruya_sales.json.gz"
CHECKPOINT_PATH = ROOT / "hareruya_sales.checkpoint.json"

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
BASE = "https://www.hareruyamtg.com/ja/products/detail/{pid}"
WORKERS = 6
BATCH = 250
ATTEMPTS = 2


def fetch_page(pid: str) -> dict | None:
    """Return {sale: {EN:..., JP:...}, stock: {EN:..., JP:...}} or None."""
    url = BASE.format(pid=pid)
    for attempt in range(ATTEMPTS):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        except Exception:
            time.sleep(1.0 + attempt)
            continue
        sale_en = detail_prices(html, "EN")
        sale_jp = detail_prices(html, "JP")
        if not sale_en and not sale_jp:
            # Page has no price table (removed / no listing); retry once.
            time.sleep(1.0 + attempt)
            continue
        return {
            "sale": {"EN": sale_en, "JP": sale_jp},
            "stock": {"EN": detail_stocks(html, "EN"), "JP": detail_stocks(html, "JP")},
        }
    return None


def write_output(done: dict[str, dict]) -> None:
    encoded = json.dumps(done, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = OUTPUT_PATH.with_suffix(".gz.tmp")
    tmp.write_bytes(gzip.compress(encoded, compresslevel=9, mtime=0))
    tmp.replace(OUTPUT_PATH)


def main(limit: int | None = None) -> int:
    payload = json.loads(HARERUYA_PATH.read_text(encoding="utf-8"))
    pids = sorted({str(it.get("productId") or "") for it in payload.get("items", []) if it.get("productId")})
    if limit is not None:
        pids = pids[:limit]

    done: dict[str, dict] = {}
    if CHECKPOINT_PATH.exists():
        done = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))

    pending = [p for p in pids if p not in done]
    print(f"targets={len(pids)} done={len(done)} pending={len(pending)}", flush=True)

    started = time.time()
    processed = 0
    soft = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(fetch_page, pid): pid for pid in pending}
        for fut in as_completed(futures):
            pid = futures[fut]
            try:
                res = fut.result()
            except Exception:
                res = None
            if res is not None:
                done[pid] = res
            else:
                soft += 1
            processed += 1
            if processed % BATCH == 0:
                CHECKPOINT_PATH.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
                write_output(done)
                rate = processed / max(time.time() - started, 1)
                eta = (len(pending) - processed) / max(rate, 0.01)
                print(f"  {processed}/{len(pending)}  {rate:.1f}/s  eta {eta/60:.1f}min  soft={soft}", flush=True)

    CHECKPOINT_PATH.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
    write_output(done)
    print(f"done: {len(done)} resolved (soft={soft}) -> {OUTPUT_PATH.name}", flush=True)
    return 0


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    raise SystemExit(main(limit))
