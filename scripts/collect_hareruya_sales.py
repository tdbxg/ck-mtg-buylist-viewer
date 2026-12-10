#!/usr/bin/env python3
"""Collect Hareruya list prices (挂牌价) and stock (库存) for every product.

The /products/detail/ pages are bot-protected: a plain urllib TLS fingerprint
returns 403. We use curl_cffi's Chrome impersonation, an optional proxy pool
(proxies.txt, one http(s)://user:pass@host:port per line), and a configurable
request pace. One product page carries both the EN and JP price tables.
"""

from __future__ import annotations

import gzip
import itertools
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from curl_cffi import requests as cr

from hareruya_capture import detail_prices, detail_stocks

ROOT = Path(__file__).resolve().parents[1]
HARERUYA_PATH = ROOT / "hareruya_prices.json"
OUTPUT_PATH = ROOT / "hareruya_sales.json.gz"
CHECKPOINT_PATH = ROOT / "hareruya_sales.checkpoint.json"
PROXIES_PATH = ROOT / "proxies.txt"

BASE = "https://www.hareruyamtg.com/ja/products/detail/{pid}"
WORKERS = 4
BATCH = 250
ATTEMPTS = 3
DELAY_SECONDS = float(os.environ.get("HARERUYA_DELAY", "0.4"))


def load_proxies() -> list[str]:
    proxies = []
    env = os.environ.get("HARERUYA_PROXIES")
    if env:
        proxies += [p.strip() for p in env.split(",") if p.strip()]
    if PROXIES_PATH.exists():
        proxies += [p.strip() for p in PROXIES_PATH.read_text(encoding="utf-8").splitlines() if p.strip()]
    return proxies


def fetch_page(pid: str, proxies: list[str], proxy_cycle: itertools.cycle) -> dict | None:
    time.sleep(DELAY_SECONDS)
    url = BASE.format(pid=pid)
    proxy = next(proxy_cycle) if proxies else None
    for attempt in range(ATTEMPTS):
        kw = {"impersonate": "chrome", "timeout": 30}
        if proxy:
            kw["proxies"] = {"http": proxy, "https": proxy}
        try:
            html = cr.get(url, **kw).text
        except Exception:
            time.sleep(1.0 + attempt)
            continue
        sale_en = detail_prices(html, "EN")
        sale_jp = detail_prices(html, "JP")
        if not sale_en and not sale_jp:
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
    from hareruya_storage import read_capture
    payload = read_capture(HARERUYA_PATH)
    pids = sorted({str(it.get("productId") or "") for it in payload.get("items", []) if it.get("productId")})
    if limit is not None:
        pids = pids[:limit]

    done: dict[str, dict] = {}
    if CHECKPOINT_PATH.exists():
        done = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))

    proxies = load_proxies()
    proxy_cycle = itertools.cycle(proxies) if proxies else itertools.repeat(None)
    pending = [p for p in pids if p not in done]
    print(f"targets={len(pids)} done={len(done)} pending={len(pending)} proxies={len(proxies)}", flush=True)

    started = time.time()
    processed = 0
    soft = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(fetch_page, pid, proxies, proxy_cycle): pid for pid in pending}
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
