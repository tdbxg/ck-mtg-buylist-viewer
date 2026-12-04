"""Validate independent public retail snapshots before joining exact printings."""
from collections import Counter
from datetime import datetime
import gzip
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from stream_snapshot import snapshot_header, snapshot_parts

RETAIL_HOSTS = {
    'cardrush': {'www.cardrush-mtg.jp', 'cardrush-mtg.jp'},
    'bigweb_online': {'www.bigweb.co.jp', 'bigweb.co.jp'},
    'toretoku': {'www.toretoku.jp', 'toretoku.jp'},
}


def valid_time(value):
    try:
        return isinstance(value, str) and datetime.fromisoformat(value.replace('Z', '+00:00')).tzinfo is not None
    except ValueError:
        return False


def stock_state(offer):
    quantity = offer.get('quantity')
    if isinstance(quantity, int) and not isinstance(quantity, bool) and quantity >= 0:
        return 'in_stock' if quantity else 'out_of_stock'
    # Explicit source availability can be known without a published count.
    if quantity is None and offer.get('stockEvidence') and offer.get('stockStatus') in ('in_stock', 'out_of_stock'):
        return offer['stockStatus']
    return 'unknown'


def load_snapshots(paths):
    rows, stores, seen = [], {}, set()
    grade_objects = {}
    for path in paths or []:
        data = snapshot_header(path)
        meta = data.get('meta', {})
        if (meta.get('kind') != 'retail' or meta.get('rowsValidated') is not True
                or not valid_time(meta.get('generatedAt')) or 'items_count' not in data
                or not isinstance(data.get('stores'), list)):
            raise ValueError('Retail snapshot requires validated rows and source metadata')
        registered = set()
        for source in data['stores']:
            sid = source.get('id')
            if sid not in RETAIL_HOSTS or sid in stores or sid in registered:
                raise ValueError('Unknown or duplicate retail shop')
            registered.add(sid)
            stores[sid] = {**source, 'snapshotMeta': meta}
        for part, item in snapshot_parts(path):
            if part != 'item':
                continue
            row = dict(item); sid = row.get('store'); identifier = str(row.get('sourceProductId') or '')
            price = row.get('saleJpy'); quantity = row.get('quantity')
            url = urlsplit(row.get('sourceUrl') or '')
            identity = (sid, identifier, row.get('language'), row.get('condition'), row.get('finish'))
            if (sid not in registered or not identifier or identity in seen
                    or not isinstance(price, (int, float)) or isinstance(price, bool) or not math.isfinite(price) or price <= 0
                    or not valid_time(row.get('capturedAt')) or not re.fullmatch('[a-f0-9]{64}', row.get('sourceSha256', ''))
                    or url.scheme != 'https' or url.hostname not in RETAIL_HOSTS[sid] or url.username or url.password
                    or quantity is not None and (not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0)):
                raise ValueError('Invalid, duplicated or unproven retail quote')
            explicit = row.get('stockStatus', 'unknown')
            if not row.get('condition'):
                raise ValueError('Retail quote requires an explicit condition')
            if row['condition'] in ('NM', 'NM_RANGE') and (not row.get('conditionRaw') or not row.get('conditionBasis')):
                raise ValueError('Retail NM grade requires explicit source evidence')
            if row.get('quantityMeaning') not in (None, 'saleStock'):
                raise ValueError('Retail quantity cannot be a buying quota or cart limit')
            finish = row.get('finish')
            if finish in ('foil', 'nonfoil') and row.get('foil') is not (finish == 'foil'):
                raise ValueError('Conflicting retail finish evidence')
            if explicit not in ('in_stock', 'out_of_stock', 'unknown'):
                raise ValueError('Invalid retail availability')
            if quantity is not None and explicit not in ('unknown', stock_state(row)):
                raise ValueError('Contradictory retail availability')
            if row.get('condition') == 'NM_RANGE' and (sid != 'cardrush' or row.get('conditionRaw') != 'NM～NM-' or not row.get('conditionBasis')):
                raise ValueError('Retail grade range requires explicit source evidence')
            row['stockStatus'] = stock_state(row)
            row['failed'] = bool(row.get('failed') or stores[sid].get('status') in ('retained', 'unavailable', 'blocked', 'error'))
            row['retailSource'] = True
            row['identityResolved'] = False
            row.pop('scryfallId', None)
            # Evidence lives in the pinned private snapshot. Keep only fields
            # consumed by exact matching, public offers, and coverage statistics;
            # repeated page metadata must not scale to several GiB in the builder.
            keep = {'store', 'sourceProductId', 'productType', 'unit', 'name', 'nameJa', 'rawName', 'rawSet', 'set',
                    'collectorNumber', 'language', 'finish', 'foil', 'condition', 'conditionRaw', 'conditionBasis',
                    'saleJpy', 'quantity', 'quantityMeaning', 'stockStatus', 'stockEvidence', 'taxIncluded', 'priceEvidence',
                    'capturedAt', 'sourceUpdatedAt', 'sourceUrl', 'sourceSha256', 'image', 'comment', 'description',
                    'variant', 'finishEvidence', 'cardRushName', 'failed', 'retailSource', 'identityResolved', 'matchStatus'}
            row = {k: v for k, v in row.items() if k in keep}
            for field in ('capturedAt', 'sourceSha256', 'conditionBasis', 'stockEvidence', 'priceEvidence', 'finishEvidence', 'rawSet'):
                if isinstance(row.get(field), str): row[field] = sys.intern(row[field])
            if isinstance(row.get('conditionRaw'), dict):
                key = json.dumps(row['conditionRaw'], sort_keys=True, ensure_ascii=False)
                row['conditionRaw'] = grade_objects.setdefault(key, row['conditionRaw'])
            seen.add(identity); rows.append(row)
    return rows, stores


def resolve_cardrush(rows, catalog_path):
    from match_cardrush_buylist import build_index, match_rows
    from build_hareruya_opportunities import SPECIAL, name_key
    if not rows:
        return []
    index = build_index(catalog_path) if Path(catalog_path).exists() else {}
    result = []
    for row in rows:
        if row.get('productType') != 'card' or row.get('language') not in ('EN', 'JP') or row.get('finish') not in ('foil', 'nonfoil'):
            result.append({**row, 'matchStatus': 'unsupportedRetailIdentity'}); continue
        title = row.get('cardRushName') or ''
        if not title or SPECIAL.search(title):
            result.append({**row, 'matchStatus': 'specialOrMissingIdentity'}); continue
        matched, reasons = match_rows([{'name': title, 'pack_code': row.get('rawSet'),
                                       'mtg_ocha_product_id': row['sourceProductId'], 'language': row['language']}], index)
        if len(matched) != 1 or matched[0]['foil'] != (row['finish'] == 'foil'):
            result.append({**row, 'matchStatus': next(iter(reasons), 'finishMismatch')}); continue
        proof = matched[0]
        identity_langs = {c.get('lang') for c in index.get(name_key(proof['name']), []) if c.get('id') == proof['scryfallId']}
        if not identity_langs or not identity_langs <= ({'en', 'ja'} if row['language'] == 'JP' else {'en'}):
            result.append({**row, 'matchStatus': 'languageUnverified'}); continue
        result.append({**row, 'scryfallId': proof['scryfallId'], 'name': proof['scryfallName'],
                       'set': proof['set'], 'collectorNumber': proof['collectorNumber'],
                       'sourceImage': row.get('image'), 'image': proof['image'] or row.get('image'),
                       'identityResolved': True, 'matchStatus': 'verified',
                       'matchEvidence': 'Official catalog; unique set/name/number/treatment/finish from the retail title'})
    return result


def retail_summary(source, rows):
    meta = source.get('snapshotMeta', {})
    return {**{k: v for k, v in source.items() if k != 'snapshotMeta'},
            'quotes': len(rows), 'verifiedQuotes': sum(r.get('identityResolved', False) for r in rows),
            'inStockQuotes': sum(stock_state(r) == 'in_stock' for r in rows),
            'matchedInStockQuotes': sum(r.get('identityResolved', False) and stock_state(r) == 'in_stock' for r in rows),
            'conditionCounts': dict(Counter(r.get('condition', 'unknown') for r in rows)),
            'matchReasons': dict(Counter(r.get('matchStatus', 'unmatched') for r in rows)),
            'coverage': meta.get('coverage', 'partial'), 'scope': meta.get('scope'),
            'complete': meta.get('complete') is True,
            'generatedAt': meta.get('generatedAt'),
            'progress': {k: meta[k] for k in ('reportedItems', 'observedItems', 'totalPages', 'nextPage', 'scanFinished', 'pagesCompleted', 'advertisedProducts', 'uniqueObservedProducts', 'capturedPages', 'plannedPages', 'sourceObservedItems', 'sourceCountsComplete', 'retainedPreviousItems') if k in meta}}
