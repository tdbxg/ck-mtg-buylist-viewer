#!/usr/bin/env python3
"""Collect Hareruya product SKUs for rows whose collector number is missing.

The buy page (``/ja/purchase/detail/{pid}?lang=XX``) embeds an analytics blob
with ``content_id`` whose format is::

    {productId}_{SET}{F?}{NUMBER}{LANG}{COND}

e.g. ``3_10EDF00280JPNM`` -> set 10ED, foil, collector number 280.
Numbers can carry a letter suffix (``0045c``) or be split (``135a/135b``).

This script fetches one buy page per productId, extracts that SKU and stores
``productId -> {set, number, foil}``. It checkpoints progress and retries
throttled pages on a later run.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARERUYA_PATH = ROOT / "hareruya_prices_light.json.gz"
OUTPUT_PATH = ROOT / "hareruya_skus.json.gz"
CHECKPOINT_PATH = ROOT / "hareruya_skus.checkpoint.json"

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
BASE = "https://www.hareruyamtg.com/ja/purchase/detail/{pid}?lang={lang}"
CONTENT_ID_RE = re.compile(r'"content_id"\s*:\s*"([^"]+)"')
SKU_BODY_RE = re.compile(r"^(\d+)_(.+?)(JP|EN)([A-Z]{2})$")
SPLIT_RE = re.compile(r"^([A-Za-z0-9]{2,8}?)([0-9]+[a-z]/[0-9]+[a-z])$")
WORKERS = 6
BATCH = 250
ATTEMPTS = 2


def parse_sku(sku: str) -> dict | None:
    m = SKU_BODY_RE.match(sku)
    if not m:
        return None
    pid, rest, lang, _cond = m.groups()
    split = SPLIT_RE.match(rest)
    if split:
        set_part, num = split.groups()
    else:
        if len(rest) < 7:
            return None
        set_part, num = rest[:-5], rest[-5:]
    foil = False
    if set_part.endswith("F") and len(set_part) >= 3:
        set_part = set_part[:-1]
        foil = True
    first = num.split("/", 1)[0]
    digits = first.rstrip("abcdefghijklmnopqrstuvwxyz")
    clean = str(int(digits)) if digits.isdigit() else first
    return {
        "productId": pid,
        "set": set_part,
        "number": clean,
        "foil": foil,
        "language": lang,
    }


def fetch_sku(pid: str, lang: str):
    """dict on success, {"miss": True} for permanent misses, None when throttled."""
    url = BASE.format(pid=pid, lang=lang)
    for attempt in range(ATTEMPTS):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                return {"miss": True}
            time.sleep(1.0 + attempt)
            continue
        except Exception:
            time.sleep(1.0 + attempt)
            continue
        m = CONTENT_ID_RE.search(html)
        if not m:
            # Likely a throttled / shell page; retry on the next pass.
            time.sleep(1.0 + attempt)
            continue
        parsed = parse_sku(m.group(1))
        if parsed:
            parsed["sku"] = m.group(1)
            return parsed
        return {"miss": True, "sku": m.group(1)}
    return None


def write_output(done: dict[str, dict]) -> None:
    hits = {k: v for k, v in done.items() if v and not v.get("miss")}
    encoded = json.dumps(hits, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = OUTPUT_PATH.with_suffix(".gz.tmp")
    tmp.write_bytes(gzip.compress(encoded, compresslevel=9, mtime=0))
    tmp.replace(OUTPUT_PATH)


def main(limit: int | None = None) -> int:
    hr = json.loads(gzip.open(HARERUYA_PATH, "rt", encoding="utf-8").read())
    targets: dict[str, str] = {}
    for it in hr.get("items", []):
        if str(it.get("collectorNumber") or "").strip():
            continue
        pid = str(it.get("productId") or "")
        if pid:
            targets.setdefault(pid, "JP" if it.get("language") == "JP" else "EN")
    from build_cardrush_hareruya_compare import parse_hareruya_set
    from hareruya_bulk_prints import read_cards
    from build_hareruya_opportunities import SET_ALIASES

    valid_sets: set[str] = set()
    bulk_path = ROOT / ".cache" / "hareruya-scryfall" / "default.jsonl.gz"
    if bulk_path.exists():
        for card in read_cards(bulk_path):
            if card.get("set"):
                valid_sets.add(card["set"])

    set_by_pid: dict[str, str] = {}
    for it in hr.get("items", []):
        pid = str(it.get("productId") or "")
        if pid and pid not in set_by_pid:
            set_by_pid[pid] = it.get("set") or ""

    def normal_first(pid: str) -> tuple[int, str]:
        base, _ = parse_hareruya_set(set_by_pid.get(pid, ""))
        is_normal = base in valid_sets
        return (0 if is_normal else 1, pid)

    pids = sorted(targets, key=normal_first)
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
        futures = {pool.submit(fetch_sku, pid, targets[pid]): pid for pid in pending}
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
                hits = sum(1 for v in done.values() if v and not v.get("miss"))
                print(f"  {processed}/{len(pending)}  {rate:.1f}/s  eta {eta/60:.1f}min  hits={hits} soft={soft}", flush=True)

    CHECKPOINT_PATH.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
    write_output(done)
    hits = sum(1 for v in done.values() if v and not v.get("miss"))
    print(f"done: hits={hits} miss={len(done)-hits} soft={soft} -> {OUTPUT_PATH.name}", flush=True)
    return 0


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    raise SystemExit(main(limit))
