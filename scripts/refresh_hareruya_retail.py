#!/usr/bin/env python3
"""Rotate retail pages independently of buy prices and CK matching.

One official product page can verify both language tables. Missing quotes are
prioritized; failed pages back off for a day, and access restrictions stop the
batch. Buy prices and their timestamps are never refreshed by this collector.
"""
import argparse
import copy
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timedelta, timezone
from threading import Event
from urllib.error import HTTPError

import update_hareruya_prices as legacy
from hareruya_capture import annotate, detail_metadata, detail_prices, detail_stocks, timestamp
from hareruya_movements import record_refresh


def cooldown(meta, at):
    access = meta.get('versionValidation', {})
    values = [access.get('sourceBlockedUntil'), access.get('retailBlockedUntil'),
              meta.get('retailCapture', {}).get('blockedUntil')]
    active = [value for value in values if timestamp(value) > timestamp(at)]
    return max(active, key=timestamp) if active else None


def select_products(rows, at, limit):
    grouped = {}
    now = timestamp(at)
    for row in rows:
        pid, lang = str(row.get('productId', '')), row.get('language')
        if pid.isdigit() and pid != '70578' and lang in ('EN', 'JP'):
            grouped.setdefault(pid, []).append(row)
    due = []
    for pid, group in grouped.items():
        eligible = [r for r in group
                    if now - timestamp(r.get('lastRetailAttemptAt')) >= timedelta(hours=24)
                    and (not r.get('sale', {}).get(r['language'])
                         or now - timestamp(r.get('saleCapturedAt')) >= timedelta(hours=24))]
        if eligible:
            missing = any(not r.get('sale', {}).get(r['language']) for r in eligible)
            oldest = min(timestamp(r.get('lastRetailAttemptAt') or r.get('saleCapturedAt')) for r in eligible)
            due.append((not missing, oldest, int(pid), pid, group))
    return [(pid, group) for _, _, _, pid, group in sorted(due)[:limit]]


def apply_page(rows, page, at, url):
    result = []
    digest = hashlib.sha256(page.encode('utf-8')).hexdigest()
    for old in rows:
        row = copy.deepcopy(old)
        lang = row['language']
        row['lastRetailAttemptAt'] = at
        try:
            identity = detail_metadata(page, lang)
            for field in ('name', 'set', 'collectorNumber'):
                if old.get(field) and str(old[field]).casefold() != str(identity.get(field, '')).casefold():
                    raise ValueError(f'retail {field} differs from known print')
            if 'foil' in old and bool(old['foil']) != identity['foil']:
                raise ValueError('retail finish differs from known print')
            if old.get('variation') and old['variation'] != identity['variation']:
                raise ValueError('retail variation differs from known print')
            prices = detail_prices(page, lang)
            if not prices:
                raise ValueError('target language retail prices missing')
            sale_url = url.split('?', 1)[0] + '?lang=' + lang
            row.update(sale={lang: prices}, saleStock={lang: detail_stocks(page, lang)},
                       saleCapturedAt=at, saleUrl=sale_url, retailVerified=True,
                       saleCaptureError='', saleIdentityEvidence={**identity['identityEvidence'],
                           'url': sale_url, 'capturedAt': at, 'pageSha256': digest})
        except ValueError as error:
            row['saleCaptureError'] = str(error)
            if 'differs' in str(error):
                row['retailVerified'] = False
        result.append(row)
    return result


def refresh(limit=240, workers=2, max_seconds=240):
    at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    previous = legacy.load_previous()
    until = cooldown(previous.get('meta', {}), at)
    if until:
        print(json.dumps({'status': 'cooldown', 'blockedUntil': until}))
        return 0
    pending = iter(select_products(previous['items'], at, limit))
    items = {(str(r['productId']), r['language']): r for r in previous['items']}
    report = {'at': at, 'productsAttempted': 0, 'rowsVerified': 0, 'rowsFailed': 0,
              'budgetSeconds': max_seconds, 'failures': []}
    blocked = Event()
    started = time.monotonic()

    def capture(task):
        pid, rows = task
        if blocked.is_set():
            return None
        time.sleep(0.7)
        url = f'{legacy.BASE}/products/detail/{pid}'
        checked_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            return apply_page(rows, legacy.fetch(url), checked_at, url)
        except Exception as error:
            if isinstance(error, HTTPError) and error.code in (403, 429):
                blocked.set()
            return [{**r, 'lastRetailAttemptAt': checked_at,
                     'saleCaptureError': f'{type(error).__name__}: {error}'} for r in rows]

    def save(final=False):
        if blocked.is_set():
            report['blockedUntil'] = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat(timespec='seconds')
        report['missingRows'] = sum(not r.get('sale', {}).get(r['language']) for r in items.values())
        report['status'] = 'blocked' if blocked.is_set() else 'partial' if report['rowsFailed'] else 'ok'
        payload = annotate({'meta': {**previous.get('meta', {}), 'retailCapture': dict(report)},
                            'items': list(items.values())}, at)
        if report.get('blockedUntil'):
            payload['meta']['versionValidation'] = {
                **payload['meta'].get('versionValidation', {}),
                'retailBlockedUntil': report['blockedUntil'],
            }
        # Retail updates do not advance the buy snapshot's generatedAt or
        # lastSuccessfulAt. Movement history uses each quote's own timestamp.
        if final:
            record_refresh(previous, payload, at)
        temp = legacy.OUTPUT.with_suffix('.tmp')
        temp.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
        temp.replace(legacy.OUTPUT)
        print(json.dumps(report, ensure_ascii=False), flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        active = {}
        def submit():
            if blocked.is_set() or time.monotonic() - started >= max_seconds:
                return
            task = next(pending, None)
            if task:
                active[pool.submit(capture, task)] = task
        for _ in range(workers):
            submit()
        while active:
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                pid, _ = active.pop(future)
                updated = future.result()
                if updated is not None:
                    report['productsAttempted'] += 1
                    for row in updated:
                        items[(str(row['productId']), row['language'])] = row
                        if row.get('saleCaptureError'):
                            report['rowsFailed'] += 1
                            if len(report['failures']) < 20:
                                report['failures'].append(f"{pid}|{row['language']}: {row['saleCaptureError']}")
                        else:
                            report['rowsVerified'] += 1
                    if report['productsAttempted'] % 50 == 0:
                        save()
                submit()
    save(final=True)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=240)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--max-seconds', type=int, default=240)
    args = parser.parse_args()
    if not 1 <= args.limit <= 2000 or not 1 <= args.workers <= 3 or not 1 <= args.max_seconds <= 1800:
        parser.error('invalid bounded batch')
    raise SystemExit(refresh(args.limit, args.workers, args.max_seconds))
