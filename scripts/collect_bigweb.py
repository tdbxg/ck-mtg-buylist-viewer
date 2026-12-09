"""Checkpoint BIGWEB; strict complete and explicitly partial coverage stay separate.

Python 3.10+, standard library only. The SQLite database and compressed source
pages are private capture evidence, never web assets. Complete snapshots refresh
after six hours by default. ``--force-new`` overrides that interval, while a
pending round is always resumed.
"""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import fcntl
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid


API = 'https://api.bigweb.co.jp/products'
PUBLIC = 'https://www.bigweb.co.jp/ja/purchase/mtg'
CATEGORIES = ('card', 'sealed')
MAX_RESPONSE = 8 * 1024 * 1024
CATALOG_CONFIG = 'https://www.bigweb.co.jp/ja/assets/data/cardsets.json'
FILTER_FIELDS = ('cardsets', 'lang', 'condition', 'rarity', 'colour')
CONDITIONS = {
    1: ('NM', 'nonfoil'), 2: ('PLD', 'nonfoil'),
    3: ('DAMAGED', 'nonfoil'), 4: ('NM', 'foil'),
    5: ('PLD', 'foil'), 6: ('DAMAGED', 'foil'),
    13: ('SIGNED', 'unknown'), 661: ('NM', 'etched'),
    662: ('PLD', 'etched'), 663: ('DAMAGED', 'etched'),
}


class CaptureError(Exception):
    """A failed request or malformed source; retain last complete publication."""


class InconsistentSnapshot(CaptureError):
    """Pagination changed or repeated IDs; this round cannot be published."""


class BudgetReached(Exception):
    pass


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def parse_timestamp(value):
    # Python 3.10 does not accept the trailing Z in fromisoformat directly.
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Snapshot timestamp must include a timezone')
    return parsed


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_bytes(encoded(value) + b'\n')
    temporary.replace(path)


def page_url(category, page, filters=None):
    if category not in CATEGORIES or page < 1:
        raise ValueError('Invalid category or page')
    result = API + '?game_id=1&is_purchase=1&is_box=' + str(int(category == 'sealed')) + '&page=' + str(page)
    if filters:
        result += '&' + urlencode({key: json.dumps(value, separators=(',', ':'))
                                   for key, value in filters.items()})
    return result


def number(value):
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            return None
        return int(amount) if amount == amount.to_integral_value() else float(amount)
    except (InvalidOperation, ValueError, TypeError):
        return None


def integer(value, label):
    amount = number(value)
    if not isinstance(amount, int):
        raise InconsistentSnapshot('Invalid integer: ' + label)
    return amount


def condition_fields(item, product_type):
    raw = item.get('card_condition') or item.get('condition') or {}
    if not isinstance(raw, dict):
        raw = {'web': str(raw)}
    if product_type == 'sealed':
        return 'unknown', 'unknown', raw
    text = str(raw.get('web') or '')
    # Special treatments must never become ordinary foil simply because a
    # generic condition ID was reused upstream.
    if '特殊' in text:
        return ('NM' if raw.get('name') == 'NM' else 'unknown'), 'special', raw
    identifier = number(raw.get('id'))
    quality, finish = CONDITIONS.get(identifier, ('unknown', 'unknown'))
    return quality, finish, raw


def product_unit(name, product_type):
    if product_type == 'card':
        return 'card'
    # A bundle keeps its original product unit. Never divide a quoted box into
    # individual packs, even when its description provides a pack count.
    if re.search(r'(?:[2-9]\d*\s*(?:BOX|ボックス|箱).*(?:セット|set)|bundle|バンドル|ギフト)', name, re.I):
        return 'product'
    if re.search(r'BOX|ボックス', name, re.I):
        return 'box'
    if re.search(r'パック|\bpack\b', name, re.I):
        return 'pack'
    return 'product'


def normalize(item, product_type, captured_at, source_hash):
    if not isinstance(item, dict) or not str(item.get('id', '')).isdigit():
        raise InconsistentSnapshot('A product is missing its official numeric ID')
    identifier = str(item['id'])
    if item.get('game_id') != 1:
        raise InconsistentSnapshot('Unexpected game product')
    if item.get('is_box') is not (product_type == 'sealed'):
        raise InconsistentSnapshot('Product category disagrees with requested category')
    language_raw = item.get('language') or {}
    if not isinstance(language_raw, dict):
        language_raw = {'web': str(language_raw)}
    lang_id = number(language_raw.get('id', item.get('lang')))
    language = {1: 'EN', 2: 'JP'}.get(lang_id, str(language_raw.get('web') or 'unknown').strip() or 'unknown')
    quality, finish, condition_raw = condition_fields(item, product_type)
    foil = False if finish == 'nonfoil' else True if finish in ('foil', 'etched', 'special') else None
    price, quantity = number(item.get('price')), number(item.get('stock_count'))
    if quantity is not None and not isinstance(quantity, int):
        quantity = None
    excluded_reason = 'supply_product' if bool(item.get('is_supply')) else ''
    status = ('excluded' if excluded_reason else 'unknown' if price is None or quantity is None else
              'zero_price' if price == 0 else 'not_buying' if quantity == 0 else 'active')
    cardset = item.get('cardset') or {}
    raw_set = str(cardset.get('slip') or cardset.get('web') or '') if isinstance(cardset, dict) else str(cardset)
    name = str(item.get('name') or '')
    return {
        'store': 'bigweb_online', 'id': identifier, 'sourceProductId': identifier,
        'productType': product_type, 'name': name, 'nameJa': str(item.get('fname') or ''),
        'rawName': name, 'rawSet': raw_set, 'set': raw_set,
        # Numbers in free-form comments are not automatically collector numbers.
        'collectorNumber': str(item.get('collector_number') or item.get('card_number') or ''),
        'language': language, 'languageRaw': language_raw,
        'finish': finish, 'foil': foil, 'condition': quality,
        'conditionRaw': condition_raw, 'buyJpy': price, 'quantity': quantity,
        'quantityMeaning': 'buyQuota',
        'unit': product_unit(name + ' ' + str(item.get('fname') or ''), product_type),
        'sourceUrl': PUBLIC + '/cardViewer/' + identifier,
        'image': str(item.get('image') or ''), 'capturedAt': captured_at,
        'sourceUpdatedAt': None, 'sourceSha256': source_hash,
        'comment': str(item.get('comment') or ''),
        'description': str(item.get('exposition') or item.get('description') or ''),
        'quoteStatus': status, 'matchStatus': 'unmatched',
        'excludedReason': excluded_reason,
    }


def parse_page(raw, category, page, count_only=False):
    if len(raw) > MAX_RESPONSE:
        raise CaptureError('Response exceeds size limit')
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise CaptureError('Response is not valid JSON') from error
    if not isinstance(payload, dict) or payload.get('success') is False:
        raise CaptureError('Source did not return a successful response')
    items, pagination = payload.get('items'), payload.get('pagenate')
    if not isinstance(items, list) or not isinstance(pagination, dict):
        raise CaptureError('Missing products or pagination')
    count = integer(pagination.get('count'), 'count')
    per_page = integer(pagination.get('perPage'), 'perPage')
    pages = integer(pagination.get('pageCount'), 'pageCount')
    if not 1 <= per_page <= 1000 or pages != max(1, math.ceil(count / per_page)):
        # BIGWEB may express a truly empty directory with pageCount zero.
        if not (count == 0 and pages == 0 and 1 <= per_page <= 1000):
            raise InconsistentSnapshot('Page count does not match total and page size')
    if integer(pagination.get('page'), 'page') != page or integer(pagination.get('requestedPage'), 'requestedPage') != page:
        raise InconsistentSnapshot('Server returned the wrong requested page')
    if page > max(1, pages):
        raise InconsistentSnapshot('Page exceeds advertised end')
    expected = min(per_page, max(0, count - (page - 1) * per_page))
    # Large partition probes only establish source counts; their first page is
    # evidence, never published rows. A single-page leaf must contain every row.
    size_ok = len(items) <= expected if count_only and pages > 1 else len(items) == expected
    if not size_ok or integer(pagination.get('current'), 'current') != expected:
        raise InconsistentSnapshot('Missing or extra rows on page ' + str(page))
    if pagination.get('nextPage') is not (page < pages):
        raise InconsistentSnapshot('Last-page marker disagrees with total')
    if pagination.get('prevPage') is not (page > 1):
        raise InconsistentSnapshot('Previous-page marker disagrees with position')
    if count:
        if integer(pagination.get('start'), 'start') != (page - 1) * per_page + 1 or integer(pagination.get('end'), 'end') != (page - 1) * per_page + expected:
            raise InconsistentSnapshot('Incorrect row range')
    identifiers = [str(x.get('id')) for x in items if isinstance(x, dict)]
    if len(identifiers) != len(items) or len(set(identifiers)) != len(identifiers):
        raise InconsistentSnapshot('Duplicate or malformed products within a page')
    return items, {'count': count, 'perPage': per_page, 'pageCount': max(1, pages)}


def http_fetch(url, timeout=30):
    request = Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise CaptureError('Response exceeds size limit')
    return raw


SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS snapshots (
 id TEXT PRIMARY KEY, started_at TEXT NOT NULL, completed_at TEXT,
 status TEXT NOT NULL, last_error TEXT, checked_at TEXT NOT NULL
 ,strategy TEXT NOT NULL DEFAULT 'flat'
);
CREATE TABLE IF NOT EXISTS categories (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 product_type TEXT NOT NULL, item_count INTEGER, page_count INTEGER,
 per_page INTEGER, verified INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(snapshot_id, product_type)
);
CREATE TABLE IF NOT EXISTS pages (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 product_type TEXT NOT NULL, page INTEGER NOT NULL, captured_at TEXT NOT NULL,
 sha256 TEXT NOT NULL, body_gzip BLOB NOT NULL, row_count INTEGER NOT NULL,
 PRIMARY KEY(snapshot_id, product_type, page)
);
CREATE TABLE IF NOT EXISTS products (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 product_type TEXT NOT NULL, product_id TEXT NOT NULL, page INTEGER NOT NULL,
 normalized_json TEXT NOT NULL, excluded_reason TEXT NOT NULL DEFAULT '',
 actual_type TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(snapshot_id, product_type, product_id)
);
CREATE TABLE IF NOT EXISTS rechecks (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 product_type TEXT NOT NULL, page INTEGER NOT NULL, captured_at TEXT NOT NULL,
 sha256 TEXT NOT NULL, body_gzip BLOB NOT NULL,
 PRIMARY KEY(snapshot_id, product_type, page)
);
CREATE TABLE IF NOT EXISTS failed_pages (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 product_type TEXT NOT NULL, page INTEGER NOT NULL, captured_at TEXT NOT NULL,
 sha256 TEXT NOT NULL, body_gzip BLOB NOT NULL, error TEXT NOT NULL,
 PRIMARY KEY(snapshot_id, product_type, page)
);
CREATE TABLE IF NOT EXISTS catalog_config (
 snapshot_id TEXT PRIMARY KEY REFERENCES snapshots(id) ON DELETE CASCADE,
 captured_at TEXT NOT NULL, sha256 TEXT NOT NULL, body_gzip BLOB NOT NULL,
 options_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS partitions (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
 node_id TEXT NOT NULL, parent_id TEXT, filters_json TEXT NOT NULL,
 phase TEXT NOT NULL, item_count INTEGER, page_count INTEGER, per_page INTEGER,
 captured_at TEXT, sha256 TEXT, body_gzip BLOB,
 source_type TEXT NOT NULL DEFAULT 'card',
 PRIMARY KEY(snapshot_id,node_id)
);
'''


class Collector:
    def __init__(self, data_dir, max_pages=300, max_seconds=900, min_interval=1,
                 fetch=http_fetch, timestamp=now_iso, monotonic=time.monotonic, sleep=time.sleep,
                 refresh_hours=6, partition_catalog=True):
        self.root = Path(data_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_pages, self.max_seconds, self.min_interval = max_pages, max_seconds, min_interval
        if not math.isfinite(refresh_hours) or refresh_hours <= 0:
            raise ValueError('Refresh interval must be positive and finite')
        self.refresh_hours = refresh_hours
        self.partition_catalog = partition_catalog
        self.strategy = 'mixed-partitions-v2' if partition_catalog else 'flat'
        self.fetch, self.timestamp, self.monotonic, self.sleep = fetch, timestamp, monotonic, sleep
        self.db = sqlite3.connect(self.root / 'bigweb.sqlite3', timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if 'excluded_reason' not in {row[1] for row in self.db.execute('PRAGMA table_info(products)')}:
            self.db.execute("ALTER TABLE products ADD COLUMN excluded_reason TEXT NOT NULL DEFAULT ''")
        if 'actual_type' not in {row[1] for row in self.db.execute('PRAGMA table_info(products)')}:
            self.db.execute("ALTER TABLE products ADD COLUMN actual_type TEXT NOT NULL DEFAULT ''")
        if 'strategy' not in {row[1] for row in self.db.execute('PRAGMA table_info(snapshots)')}:
            self.db.execute("ALTER TABLE snapshots ADD COLUMN strategy TEXT NOT NULL DEFAULT 'flat'")
        if 'source_type' not in {row[1] for row in self.db.execute('PRAGMA table_info(partitions)')}:
            self.db.execute("ALTER TABLE partitions ADD COLUMN source_type TEXT NOT NULL DEFAULT 'card'")
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.requests = 0
        self.last_request = None
        self.deadline = None
        self.snapshot_id = None

    def close(self):
        self.db.close()

    def request(self, category, page, filters=None):
        return self.request_url(page_url(category, page, filters))

    def request_url(self, url):
        if self.requests >= self.max_pages or self.monotonic() >= self.deadline:
            raise BudgetReached()
        for attempt in range(2):
            if self.last_request is not None:
                wait = max(0, self.min_interval - (self.monotonic() - self.last_request))
                if self.monotonic() + wait >= self.deadline:
                    raise BudgetReached()
                if wait:
                    self.sleep(wait)
            remaining = self.deadline - self.monotonic()
            if remaining <= 0 or self.requests >= self.max_pages:
                raise BudgetReached()
            self.requests += 1
            self.last_request = self.monotonic()
            try:
                raw = self.fetch(url, timeout=min(30, max(.1, remaining)))
                return raw, self.timestamp()
            except HTTPError as error:
                error.close()
                if error.code in (401, 403, 429):
                    raise CaptureError('HTTP ' + str(error.code) + '; stopped without retry') from error
                if error.code < 500 or attempt:
                    raise CaptureError('HTTP ' + str(error.code)) from error
            except (URLError, TimeoutError, OSError) as error:
                if attempt:
                    raise CaptureError(type(error).__name__ + ': ' + str(error)) from error
            delay = min(2, max(0, self.deadline - self.monotonic()))
            if delay:
                self.sleep(delay)
        raise CaptureError('Request failed')

    def choose_snapshot(self, force_new):
        pending = self.db.execute("SELECT * FROM snapshots WHERE status='pending' ORDER BY started_at DESC, rowid DESC LIMIT 1").fetchone()
        if pending and pending['strategy'] != self.strategy:
            # Keep incompatible old evidence intact; never mix two traversals.
            with self.db:
                self.db.execute("UPDATE snapshots SET status='rejected',last_error=? WHERE id=?",
                                ('Traversal changed; old checkpoint retained as evidence', pending['id']))
            pending = None
        if pending:
            return pending['id']
        last = self.last_success()
        started = self.timestamp()
        if last and not force_new:
            completed = parse_timestamp(last['completed_at'])
            if parse_timestamp(started) < completed + timedelta(hours=self.refresh_hours):
                return last['id']
        identifier = started.replace(':', '').replace('+', '_') + '-' + uuid.uuid4().hex[:10]
        with self.db:
            self.db.execute("INSERT INTO snapshots(id,started_at,status,checked_at,strategy) VALUES(?,?,'pending',?,?)", (identifier, started, started, self.strategy))
            self.db.executemany('INSERT INTO categories(snapshot_id,product_type) VALUES(?,?)', [(identifier, x) for x in CATEGORIES])
        return identifier

    def last_success(self):
        return self.db.execute("SELECT * FROM snapshots WHERE status='complete' ORDER BY completed_at DESC, rowid DESC LIMIT 1").fetchone()

    def category(self, category):
        return self.db.execute('SELECT * FROM categories WHERE snapshot_id=? AND product_type=?', (self.snapshot_id, category)).fetchone()

    def store_page(self, category, page, raw, captured):
        try:
            self._store_page(category, page, raw, captured)
        except (CaptureError, ValueError, TypeError, KeyError) as error:
            # Retain the rejected source page separately; it must never count as
            # a completed page or overwrite an accepted product observation.
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO failed_pages VALUES(?,?,?,?,?,?,?)',
                                (self.snapshot_id, category, page, captured,
                                 hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0),
                                 type(error).__name__ + ': ' + str(error)))
            raise

    def _store_page(self, category, page, raw, captured):
        items, meta = parse_page(raw, category, page)
        current = self.category(category)
        if current['item_count'] is not None and (current['item_count'], current['page_count'], current['per_page']) != (meta['count'], meta['pageCount'], meta['perPage']):
            raise InconsistentSnapshot('Directory count changed during capture: ' + category)
        digest = hashlib.sha256(raw).hexdigest()
        normalized = [normalize(x, category, captured, digest) for x in items]
        try:
            with self.db:
                self.db.execute('UPDATE categories SET item_count=?,page_count=?,per_page=? WHERE snapshot_id=? AND product_type=?',
                                (meta['count'], meta['pageCount'], meta['perPage'], self.snapshot_id, category))
                self.db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?,?)',
                                (self.snapshot_id, category, page, captured, digest, gzip.compress(raw, mtime=0), len(items)))
                self.db.executemany('INSERT INTO products(snapshot_id,product_type,product_id,page,normalized_json,excluded_reason,actual_type) VALUES(?,?,?,?,?,?,?)',
                                    [(self.snapshot_id, category, x['id'], page, encoded(x).decode(), x['excludedReason'], x['productType']) for x in normalized])
                self.db.execute('UPDATE snapshots SET checked_at=?,last_error=NULL WHERE id=?', (captured, self.snapshot_id))
        except sqlite3.IntegrityError as error:
            repeated = [x['id'] for x in normalized if self.db.execute(
                'SELECT 1 FROM products WHERE snapshot_id=? AND product_type=? AND product_id=?',
                (self.snapshot_id, category, x['id'])).fetchone()]
            raise InconsistentSnapshot('Repeated product ID across pages: ' + category + ' page ' + str(page) + ' IDs ' + ','.join(repeated[:20])) from error

    def get_catalog_options(self):
        saved = self.db.execute('SELECT options_json FROM catalog_config WHERE snapshot_id=?', (self.snapshot_id,)).fetchone()
        if saved:
            return json.loads(saved[0])
        raw, captured = self.request_url(CATALOG_CONFIG)
        if len(raw) > MAX_RESPONSE:
            raise CaptureError('Catalog configuration exceeds size limit')
        games = json.loads(raw)
        game = next((x for x in games if isinstance(x, dict) and x.get('code') == 'mtg'), None)
        if not game:
            raise InconsistentSnapshot('Official catalog configuration has no MTG entry')
        options = {'cardsets': [integer(x.get('id'), 'cardset ID') for x in game.get('cardsets', [])]}
        for field in game.get('search_filters', []):
            key = field.get('name')
            if key in FILTER_FIELDS[1:]:
                options[key] = [integer(x.get('value'), key + ' option') for x in field.get('search_filter_options', [])]
        if not options.get('colour'):
            options['colour'] = [integer(x.get('id'), 'colour ID') for x in game.get('colour', [])]
        for key in FILTER_FIELDS:
            if not options.get(key) or len(options[key]) != len(set(options[key])):
                raise InconsistentSnapshot('Missing or repeated official filter options: ' + key)
        with self.db:
            self.db.execute('INSERT INTO catalog_config VALUES(?,?,?,?,?)',
                            (self.snapshot_id, captured, hashlib.sha256(raw).hexdigest(),
                             gzip.compress(raw, mtime=0), encoded(options).decode()))
        return options

    def start_catalog(self, raw, captured, category='card'):
        items, meta = parse_page(raw, category, 1, count_only=True)
        digest = hashlib.sha256(raw).hexdigest()
        with self.db:
            self.db.execute('UPDATE categories SET item_count=?,page_count=?,per_page=? WHERE snapshot_id=? AND product_type=?',
                            (meta['count'], meta['pageCount'], meta['perPage'], self.snapshot_id, category))
            self.db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?,?)',
                            (self.snapshot_id, category, 1, captured, digest, gzip.compress(raw, mtime=0), len(items)))
            self.db.execute('INSERT INTO partitions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                            (self.snapshot_id, category + '-root', None, '{}', 'fetched', meta['count'],
                             meta['pageCount'], meta['perPage'], captured, digest, gzip.compress(raw, mtime=0), category))

    @staticmethod
    def actual_type(item):
        if not isinstance(item.get('is_box'), bool):
            raise InconsistentSnapshot('Source product has no explicit is_box classification')
        return 'sealed' if item['is_box'] else 'card'

    @staticmethod
    def check_predicates(items, filters):
        keys = {'cardsets': 'cardset', 'lang': 'language', 'condition': 'condition',
                'rarity': 'rarity', 'colour': 'colour'}
        for item in items:
            for field, allowed in filters.items():
                value = item.get(keys[field])
                if field == 'condition':
                    value = item.get('card_condition') or value
                if isinstance(value, dict):
                    value = value.get('id')
                # Some source responses omit colour entirely. Child-count
                # closure and global uniqueness remain mandatory in that case.
                if value is None and field == 'colour':
                    continue
                if number(value) not in allowed:
                    raise InconsistentSnapshot('Product violates official partition filter: ' + field)

    def process_partition(self, node):
        filters = json.loads(node['filters_json'])
        category = node['source_type']
        if node['phase'] == 'pending':
            raw, captured = self.request(category, 1, filters)
            # Save even a malformed or short leaf before checking it. Such a
            # node never contributes to accepted products or published output.
            with self.db:
                self.db.execute("UPDATE partitions SET phase='fetched',captured_at=?,sha256=?,body_gzip=? WHERE snapshot_id=? AND node_id=?",
                                (captured, hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0), self.snapshot_id, node['node_id']))
        else:
            raw, captured = gzip.decompress(node['body_gzip']), node['captured_at']
        try:
            items, meta = parse_page(raw, category, 1, count_only=True)
        except InconsistentSnapshot:
            raise
        except CaptureError as error:
            # Replaying the same malformed checkpoint forever cannot recover.
            # Reject this round while retaining its raw response; a later round
            # may try a fresh request without overwriting this evidence.
            raise InconsistentSnapshot('Unusable partition response: ' + str(error)) from error
        self.check_predicates(items, filters)
        if category == 'sealed' and any(self.actual_type(item) != 'sealed' for item in items):
            raise InconsistentSnapshot('Sealed reference partition contains a non-sealed product')
        with self.db:
            self.db.execute('UPDATE partitions SET item_count=?,page_count=?,per_page=? WHERE snapshot_id=? AND node_id=?',
                            (meta['count'], meta['pageCount'], meta['perPage'], self.snapshot_id, node['node_id']))
        if meta['pageCount'] <= 1:
            # parse_page requires rows == count for every single-page leaf.
            normalized = [normalize(item, self.actual_type(item), captured, hashlib.sha256(raw).hexdigest()) for item in items]
            try:
                with self.db:
                    self.db.executemany('INSERT INTO products(snapshot_id,product_type,product_id,page,normalized_json,excluded_reason,actual_type) VALUES(?,?,?,?,?,?,?)',
                                        [(self.snapshot_id, category, row['id'], 1, encoded(row).decode(), row['excludedReason'], row['productType']) for row in normalized])
                    self.db.execute("UPDATE partitions SET phase='complete' WHERE snapshot_id=? AND node_id=?", (self.snapshot_id, node['node_id']))
            except sqlite3.IntegrityError as error:
                raise InconsistentSnapshot('Repeated product ID across disjoint partition leaves: ' + node['node_id']) from error
        else:
            options = self.get_catalog_options()
            for field in FILTER_FIELDS:
                values = filters.get(field, options[field])
                if field in filters and len(values) == 1:
                    continue
                groups = [values] if len(values) == 1 else [values[:len(values) // 2], values[len(values) // 2:]]
                with self.db:
                    for group in groups:
                        child = dict(filters, **{field: group})
                        body = json.dumps(child, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                        identifier = hashlib.sha256((category + ':' + body).encode()).hexdigest()[:24]
                        self.db.execute("INSERT INTO partitions(snapshot_id,node_id,parent_id,filters_json,phase,source_type) VALUES(?,?,?,?,'pending',?)",
                                        (self.snapshot_id, identifier, node['node_id'], body, category))
                    self.db.execute("UPDATE partitions SET phase='split' WHERE snapshot_id=? AND node_id=?", (self.snapshot_id, node['node_id']))
                break
            else:
                raise InconsistentSnapshot('Official filters exhausted before reaching a single-page leaf')
        self.close_partition_parents(node['parent_id'])

    def close_partition_parents(self, parent_id):
        while parent_id:
            parent = self.db.execute('SELECT * FROM partitions WHERE snapshot_id=? AND node_id=?', (self.snapshot_id, parent_id)).fetchone()
            children = self.db.execute('SELECT * FROM partitions WHERE snapshot_id=? AND parent_id=?', (self.snapshot_id, parent_id)).fetchall()
            if not children or any(row['item_count'] is None for row in children):
                return
            if sum(row['item_count'] for row in children) != parent['item_count']:
                raise InconsistentSnapshot('Partition child counts do not cover parent: ' + parent_id)
            if not all(row['phase'] == 'complete' for row in children):
                return
            with self.db:
                self.db.execute("UPDATE partitions SET phase='complete' WHERE snapshot_id=? AND node_id=?", (self.snapshot_id, parent_id))
            parent_id = parent['parent_id']

    def capture_catalog(self, category='card'):
        # A process may stop after committing the last leaf but before updating
        # its ancestors. Close those ancestors from durable child state first.
        completed = self.db.execute("SELECT DISTINCT parent_id FROM partitions WHERE snapshot_id=? AND source_type=? AND phase='complete' AND parent_id IS NOT NULL",
                                    (self.snapshot_id, category)).fetchall()
        for row in completed:
            self.close_partition_parents(row['parent_id'])
        while True:
            node = self.db.execute("SELECT * FROM partitions WHERE snapshot_id=? AND source_type=? AND phase IN ('pending','fetched') ORDER BY rowid LIMIT 1", (self.snapshot_id, category)).fetchone()
            if not node:
                break
            self.process_partition(node)
            self.progress()

    def verify_catalog(self, category='card'):
        current = self.category(category)
        root = self.db.execute("SELECT * FROM partitions WHERE snapshot_id=? AND node_id=?", (self.snapshot_id, category + '-root')).fetchone()
        if not root or root['phase'] != 'complete':
            raise InconsistentSnapshot('Catalog partition tree is not complete')
        count = self.db.execute("SELECT count(*) FROM products WHERE snapshot_id=? AND product_type=?", (self.snapshot_id, category)).fetchone()[0]
        if count != current['item_count']:
            raise InconsistentSnapshot('Unique catalog IDs do not equal the advertised root count')
        if category == 'card':
            subset = self.db.execute("SELECT count(*) FROM products WHERE snapshot_id=? AND product_type='card' AND actual_type='sealed'", (self.snapshot_id,)).fetchone()[0]
            expected = self.category('sealed')['item_count']
            if subset != expected:
                raise InconsistentSnapshot('Mixed catalog sealed count disagrees with independent sealed directory')
            missing = self.db.execute("SELECT product_id FROM products WHERE snapshot_id=? AND product_type='sealed' EXCEPT SELECT product_id FROM products WHERE snapshot_id=? AND product_type='card' AND actual_type='sealed' LIMIT 1", (self.snapshot_id, self.snapshot_id)).fetchone()
            if missing:
                raise InconsistentSnapshot('Sealed directory is not an exact subset of the mixed catalog')
        # The root count and start sample are checked again after every leaf and
        # the independent sealed directory have finished.
        if not self.db.execute("SELECT 1 FROM rechecks WHERE snapshot_id=? AND product_type=? AND page=1", (self.snapshot_id, category)).fetchone():
            raw, captured = self.request(category, 1)
            items, meta = parse_page(raw, category, 1, count_only=True)
            if (meta['count'], meta['pageCount'], meta['perPage']) != (current['item_count'], current['page_count'], current['per_page']):
                raise InconsistentSnapshot(category + ' catalog count changed at final recheck')
            before = json.loads(gzip.decompress(root['body_gzip']))['items']
            if [str(x['id']) for x in before] != [str(x['id']) for x in items]:
                raise InconsistentSnapshot(category + ' catalog start sample changed at final recheck')
            with self.db:
                self.db.execute('INSERT INTO rechecks VALUES(?,?,?,?,?,?)', (self.snapshot_id, category, 1, captured, hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0)))
        with self.db:
            self.db.execute("UPDATE categories SET verified=1 WHERE snapshot_id=? AND product_type=?", (self.snapshot_id, category))

    def verify_category(self, category):
        current = self.category(category)
        pages = self.db.execute('SELECT page,row_count FROM pages WHERE snapshot_id=? AND product_type=? ORDER BY page', (self.snapshot_id, category)).fetchall()
        if [r['page'] for r in pages] != list(range(1, current['page_count'] + 1)) or sum(r['row_count'] for r in pages) != current['item_count']:
            raise InconsistentSnapshot('Incomplete page sequence: ' + category)
        count = self.db.execute('SELECT count(*) FROM products WHERE snapshot_id=? AND product_type=?', (self.snapshot_id, category)).fetchone()[0]
        if count != current['item_count']:
            raise InconsistentSnapshot('Unique product count mismatch: ' + category)
        for page in sorted({1, current['page_count']}):
            if self.db.execute('SELECT 1 FROM rechecks WHERE snapshot_id=? AND product_type=? AND page=?', (self.snapshot_id, category, page)).fetchone():
                continue
            raw, captured = self.request(category, page)
            items, meta = parse_page(raw, category, page)
            if (meta['count'], meta['pageCount'], meta['perPage']) != (current['item_count'], current['page_count'], current['per_page']):
                raise InconsistentSnapshot('Directory count changed at final recheck: ' + category)
            original = self.db.execute('SELECT body_gzip FROM pages WHERE snapshot_id=? AND product_type=? AND page=?', (self.snapshot_id, category, page)).fetchone()
            before = json.loads(gzip.decompress(original['body_gzip']))['items']
            if [str(x['id']) for x in before] != [str(x['id']) for x in items]:
                raise InconsistentSnapshot('Page ordering changed at final recheck: ' + category)
            with self.db:
                self.db.execute('INSERT INTO rechecks VALUES(?,?,?,?,?,?)', (self.snapshot_id, category, page, captured, hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0)))
        with self.db:
            self.db.execute('UPDATE categories SET verified=1 WHERE snapshot_id=? AND product_type=?', (self.snapshot_id, category))

    def publish(self):
        snapshot = self.db.execute('SELECT * FROM snapshots WHERE id=?', (self.snapshot_id,)).fetchone()
        categories = [dict(x) for x in self.db.execute('SELECT * FROM categories WHERE snapshot_id=? ORDER BY product_type', (self.snapshot_id,))]
        if len(categories) != 2 or not all(x['verified'] for x in categories):
            raise InconsistentSnapshot('Both categories must be verified before publication')
        completed = snapshot['completed_at'] or self.timestamp()
        mixed = snapshot['strategy'].startswith('mixed-partitions-')
        source_filter = " AND product_type='card'" if mixed else ''
        total = self.category('card')['item_count'] if mixed else sum(x['item_count'] for x in categories)
        excluded = self.db.execute("SELECT count(*) FROM products WHERE snapshot_id=? AND excluded_reason!=''" + source_filter, (self.snapshot_id,)).fetchone()[0]
        actual_counts = {'card': 0, 'sealed': 0}
        actual_counts.update({row[0]: row[1] for row in self.db.execute('SELECT actual_type,count(*) FROM products WHERE snapshot_id=?' + source_filter + ' GROUP BY actual_type', (self.snapshot_id,))})
        meta = {'snapshotId': self.snapshot_id, 'capturedAt': completed,
                'startedAt': snapshot['started_at'], 'completedAt': completed,
                'totalCatalogItems': total, 'excludedCatalogItems': excluded,
                'publishedItems': total - excluded, 'source': PUBLIC, 'apiSource': API,
                'coverage': 'completePublicDirectory', 'sourceUpdatedAt': None,
                'categoryCounts': actual_counts,
                'pageCounts': ({'catalogPartitions': self.db.execute("SELECT count(*) FROM partitions WHERE snapshot_id=? AND source_type='card'", (self.snapshot_id,)).fetchone()[0],
                                'sealedReferencePartitions': self.db.execute("SELECT count(*) FROM partitions WHERE snapshot_id=? AND source_type='sealed'", (self.snapshot_id,)).fetchone()[0]} if mixed else
                               {x['product_type']: x['page_count'] for x in categories}),
                'traversal': snapshot['strategy'],
                'sealedSubsetVerified': mixed,
                'priceTimeMeaning': 'Each quote retains its page acquisition time; upstream does not provide a quote-update timestamp.'}
        stores = [{'id': 'bigweb_online', 'name': 'BIGWEB 线上', 'url': PUBLIC,
                   'status': 'ok', 'coverage': '线上公开单卡与密封回收目录；与 BIG MAGIC 门店报价分开',
                   'capturedAt': completed, 'rows': total - excluded, 'sourceUpdatedAt': None}]
        target = self.root / 'bigweb-complete.json.gz'
        temporary = target.with_suffix('.tmp')
        # Stream rows so completion of a 110k-product round does not require
        # holding the entire source directory and its duplicated relatedItems.
        with temporary.open('wb') as stream:
            with gzip.GzipFile(fileobj=stream, mode='wb', mtime=0) as zipped:
                zipped.write(b'{"meta":' + encoded(meta) + b',"stores":' + encoded(stores) + b',"items":[')
                first = True
                for row in self.db.execute("SELECT normalized_json FROM products WHERE snapshot_id=? AND excluded_reason=''" + source_filter + " ORDER BY actual_type,product_id", (self.snapshot_id,)):
                    if not first:
                        zipped.write(b',')
                    zipped.write(row['normalized_json'].encode())
                    first = False
                zipped.write(b']}')
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(target)
        with self.db:
            self.db.execute("UPDATE snapshots SET status='complete',completed_at=?,checked_at=?,last_error=NULL WHERE id=?", (completed, completed, self.snapshot_id))
            obsolete = self.db.execute("SELECT id FROM snapshots WHERE status='complete' ORDER BY completed_at DESC,rowid DESC LIMIT -1 OFFSET 2").fetchall()
            self.db.executemany('DELETE FROM snapshots WHERE id=?', [(x['id'],) for x in obsolete])

    def progress(self, error=None):
        snapshot = self.db.execute('SELECT * FROM snapshots WHERE id=?', (self.snapshot_id,)).fetchone()
        last = self.last_success()
        counts = []
        for category in CATEGORIES:
            item = self.category(category)
            done = self.db.execute('SELECT count(*),coalesce(sum(row_count),0),coalesce(max(page),0) FROM pages WHERE snapshot_id=? AND product_type=?', (self.snapshot_id, category)).fetchone()
            counts.append({'productType': category, 'totalItems': item['item_count'], 'totalPages': item['page_count'],
                           'completedPages': done[0], 'completedItems': done[1],
                           'nextPage': done[2] + 1 if item['page_count'] is None or done[2] < item['page_count'] else None,
                           'verified': bool(item['verified'])})
        catalog_progress = None
        if snapshot['strategy'].startswith('mixed-partitions-'):
            nodes = self.db.execute("SELECT count(*),sum(CASE WHEN phase='complete' THEN 1 ELSE 0 END),sum(CASE WHEN captured_at IS NOT NULL THEN 1 ELSE 0 END) FROM partitions WHERE snapshot_id=? AND source_type='card'", (self.snapshot_id,)).fetchone()
            accepted = self.db.execute("SELECT count(*) FROM products WHERE snapshot_id=? AND product_type='card'", (self.snapshot_id,)).fetchone()[0]
            observed = {'card': 0, 'sealed': 0}
            observed.update({row[0]: row[1] for row in self.db.execute("SELECT actual_type,count(*) FROM products WHERE snapshot_id=? AND product_type='card' GROUP BY actual_type", (self.snapshot_id,))})
            done = all(self.category(key)['verified'] for key in CATEGORIES)
            counts = [{'productType': key, 'totalItems': observed[key] if done else None,
                       'completedItems': observed[key], 'totalPages': None,
                       'completedPages': None, 'nextPage': None, 'verified': done} for key in CATEGORIES]
            catalog_progress = {'reportedItems': self.category('card')['item_count'],
                                'observedItems': accepted, 'completedNodes': nodes[1] or 0,
                                'pendingNodes': nodes[0] - (nodes[1] or 0),
                                'discoveredNodes': nodes[0], 'fetchedNodes': nodes[2] or 0}
        error = error or snapshot['last_error']
        status = ('retained' if last else 'error') if error else 'complete' if snapshot['status'] == 'complete' else 'pending'
        report = {'status': status, 'snapshotId': self.snapshot_id, 'snapshotState': snapshot['status'],
                  'startedAt': snapshot['started_at'], 'checkedAt': self.timestamp(),
                  'categories': counts, 'requestsThisRun': self.requests, 'error': error,
                  'lastSuccess': {'snapshotId': last['id'], 'completedAt': last['completed_at'],
                                  'nextRefreshAt': (parse_timestamp(last['completed_at']) + timedelta(hours=self.refresh_hours)).isoformat(timespec='seconds')} if last else None,
                  'refreshHours': self.refresh_hours,
                  'completeFile': 'bigweb-complete.json.gz' if last else None,
                  'source': PUBLIC, 'partialPublication': False}
        if catalog_progress is not None:
            report['catalogProgress'] = catalog_progress
            report['referenceSealedCount'] = self.category('sealed')['item_count']
            reference = self.db.execute("SELECT count(*),sum(CASE WHEN phase='complete' THEN 1 ELSE 0 END) FROM partitions WHERE snapshot_id=? AND source_type='sealed'", (self.snapshot_id,)).fetchone()
            report['sealedReferenceProgress'] = {'discoveredNodes': reference[0], 'completedNodes': reference[1] or 0,
                                                'observedItems': self.db.execute("SELECT count(*) FROM products WHERE snapshot_id=? AND product_type='sealed'", (self.snapshot_id,)).fetchone()[0]}
        atomic_json(self.root / 'bigweb-progress.json', report)
        return report

    def run(self, force_new=False):
        self.deadline = self.monotonic() + self.max_seconds
        self.snapshot_id = self.choose_snapshot(force_new)
        snapshot = self.db.execute('SELECT * FROM snapshots WHERE id=?', (self.snapshot_id,)).fetchone()
        if snapshot['status'] == 'complete':
            if not (self.root / 'bigweb-complete.json.gz').exists():
                self.publish()
            return self.progress()
        with self.db:
            self.db.execute('UPDATE snapshots SET last_error=NULL WHERE id=?', (self.snapshot_id,))
        try:
            # Record the start count of both categories before continuing pages.
            for category in CATEGORIES:
                if self.category(category)['item_count'] is None:
                    raw, captured = self.request(category, 1)
                    if self.partition_catalog:
                        self.start_catalog(raw, captured, category)
                    else:
                        self.store_page(category, 1, raw, captured)
                    self.progress()
            for category in (('sealed', 'card') if self.partition_catalog else CATEGORIES):
                if self.partition_catalog:
                    self.capture_catalog(category)
                    continue
                current = self.category(category)
                stored = {x[0] for x in self.db.execute('SELECT page FROM pages WHERE snapshot_id=? AND product_type=?', (self.snapshot_id, category))}
                for page in range(1, current['page_count'] + 1):
                    if page not in stored:
                        raw, captured = self.request(category, page)
                        self.store_page(category, page, raw, captured)
                        self.progress()
            # Final checks run after both directories have finished, rather than
            # calling a category complete while its sibling is still downloading.
            for category in CATEGORIES:
                if not self.category(category)['verified']:
                    if self.partition_catalog:
                        self.verify_catalog(category)
                    else:
                        self.verify_category(category)
                    self.progress()
            self.publish()
        except BudgetReached:
            pass
        except (CaptureError, ValueError, TypeError, KeyError) as error:
            with self.db:
                self.db.execute('UPDATE snapshots SET last_error=?,checked_at=?,status=? WHERE id=?',
                                (type(error).__name__ + ': ' + str(error), self.timestamp(),
                                 'rejected' if isinstance(error, InconsistentSnapshot) else 'pending', self.snapshot_id))
            return self.progress()
        return self.progress()



COVERAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS coverage_scans (
 id TEXT PRIMARY KEY, started_at TEXT NOT NULL, checked_at TEXT NOT NULL,
 finished_at TEXT, status TEXT NOT NULL, last_error TEXT
);
CREATE TABLE IF NOT EXISTS coverage_categories (
 scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 source_type TEXT NOT NULL, reported_start INTEGER, reported_latest INTEGER,
 planned_pages INTEGER, page_size INTEGER, next_page INTEGER NOT NULL DEFAULT 1,
 rechecked INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(scan_id,source_type)
);
CREATE TABLE IF NOT EXISTS coverage_pages (
 scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 source_type TEXT NOT NULL, page INTEGER NOT NULL, purpose TEXT NOT NULL,
 acquired_at TEXT NOT NULL, url TEXT NOT NULL, sha256 TEXT NOT NULL,
 body_gzip BLOB NOT NULL, accepted INTEGER NOT NULL, row_count INTEGER NOT NULL,
 error TEXT, PRIMARY KEY(scan_id,source_type,page,purpose)
);
CREATE TABLE IF NOT EXISTS coverage_products (
 scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 product_id TEXT NOT NULL, normalized_json TEXT NOT NULL, signature TEXT NOT NULL,
 conflicted INTEGER NOT NULL DEFAULT 0, in_mixed INTEGER NOT NULL DEFAULT 0,
 in_sealed INTEGER NOT NULL DEFAULT 0, duplicate_count INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(scan_id,product_id)
);
CREATE TABLE IF NOT EXISTS coverage_observations (
 scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 source_type TEXT NOT NULL, page INTEGER NOT NULL, position INTEGER NOT NULL,
 product_id TEXT, signature TEXT, error TEXT,
 PRIMARY KEY(scan_id,source_type,page,position)
);
CREATE INDEX IF NOT EXISTS coverage_observations_scan_product_error
 ON coverage_observations(scan_id,product_id,error);
CREATE TABLE IF NOT EXISTS coverage_failed_attempts (
 id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 source_type TEXT NOT NULL, page INTEGER NOT NULL, purpose TEXT NOT NULL,
 acquired_at TEXT NOT NULL, url TEXT NOT NULL, sha256 TEXT NOT NULL,
 body_gzip BLOB NOT NULL, error TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS coverage_issues (
 scan_id TEXT NOT NULL REFERENCES coverage_scans(id) ON DELETE CASCADE,
 source_type TEXT NOT NULL, page INTEGER NOT NULL, code TEXT NOT NULL,
 detail TEXT NOT NULL, PRIMARY KEY(scan_id,source_type,page,code)
);
"""


def coverage_url(source_type, page):
    if source_type not in ('mixed', 'sealed'):
        raise ValueError('Unknown coverage scope')
    # Request ID ordering; actual returned ordering and duplicates are audited.
    return page_url('card' if source_type == 'mixed' else 'sealed', page) + '&sortBy=id'


def parse_coverage_page(raw, page):
    """Validate page identity/metadata; short rows are an explicit coverage gap."""
    if len(raw) > MAX_RESPONSE:
        raise CaptureError('Response exceeds size limit')
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise CaptureError('Response is not valid JSON') from error
    if not isinstance(payload, dict) or payload.get('success') is False:
        raise CaptureError('Source did not return a successful response')
    items, meta = payload.get('items'), payload.get('pagenate')
    if not isinstance(items, list) or not isinstance(meta, dict) or len(items) > 1000:
        raise CaptureError('Missing or oversized products/pagination')
    count = integer(meta.get('count'), 'count')
    size = integer(meta.get('perPage'), 'perPage')
    pages = integer(meta.get('pageCount'), 'pageCount')
    if not 1 <= size <= 1000 or pages not in ({0, 1} if count == 0 else {math.ceil(count / size)}):
        raise InconsistentSnapshot('Invalid coverage pagination totals')
    if integer(meta.get('page'), 'page') != page or integer(meta.get('requestedPage'), 'requestedPage') != page:
        raise InconsistentSnapshot('Server returned the wrong requested page')
    if page > max(1, pages):
        raise InconsistentSnapshot('Requested page exceeds current source range')
    expected = min(size, max(0, count - (page - 1) * size))
    current = integer(meta.get('current'), 'current')
    return items, {'count': count, 'pageCount': max(1, pages), 'perPage': size,
                   'expected': expected, 'current': current,
                   'nextPage': meta.get('nextPage'), 'prevPage': meta.get('prevPage')}


class CoverageCollector(Collector):
    """A bounded ID-ordered scan. Finishing a scan is never a completeness claim.

    Independent tables and files preserve all previous strict/rejected snapshots.
    Each source page and every rejected/conflicting observation stays private.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.db.executescript(COVERAGE_SCHEMA)

    def choose_coverage(self, force_new):
        pending = self.db.execute("SELECT id FROM coverage_scans WHERE status='pending' ORDER BY rowid DESC LIMIT 1").fetchone()
        if pending:
            return pending['id']
        last = self.db.execute("SELECT * FROM coverage_scans WHERE status='finished' ORDER BY rowid DESC LIMIT 1").fetchone()
        started = self.timestamp()
        if last and not force_new and parse_timestamp(started) < parse_timestamp(last['finished_at']) + timedelta(hours=self.refresh_hours):
            return last['id']
        identifier = 'coverage-' + started.replace(':', '').replace('+', '_') + '-' + uuid.uuid4().hex[:10]
        with self.db:
            self.db.execute('INSERT INTO coverage_scans VALUES(?,?,?,NULL,?,NULL)', (identifier, started, started, 'pending'))
            self.db.executemany('INSERT INTO coverage_categories(scan_id,source_type) VALUES(?,?)', [(identifier, scope) for scope in ('mixed', 'sealed')])
        return identifier

    def coverage_category(self, source_type):
        return self.db.execute('SELECT * FROM coverage_categories WHERE scan_id=? AND source_type=?', (self.snapshot_id, source_type)).fetchone()

    def issue(self, source_type, page, code, detail):
        self.db.execute('INSERT OR REPLACE INTO coverage_issues VALUES(?,?,?,?,?)',
                        (self.snapshot_id, source_type, page, code, str(detail)))

    def save_coverage_page(self, source_type, page, raw, captured, purpose='scan', source_url=None):
        supplemental = purpose.startswith('reconcile:')
        if source_url is not None and not supplemental:
            raise ValueError('Custom evidence URL is only valid for reconciliation')
        source_url = source_url or coverage_url(source_type, page)
        observation_scope = source_type + ':' + purpose if supplemental else source_type
        digest = hashlib.sha256(raw).hexdigest()
        if supplemental:
            saved = self.db.execute('SELECT sha256 FROM coverage_pages WHERE scan_id=? AND source_type=? AND page=? AND purpose=?',
                                    (self.snapshot_id, source_type, page, purpose)).fetchone()
            if saved:
                if saved['sha256'] != digest:
                    raise ValueError('Reconciliation evidence changed; use a distinct receipt')
                return
        current = self.coverage_category(source_type)
        try:
            items, meta = parse_coverage_page(raw, page)
        except (CaptureError, ValueError, TypeError, KeyError) as error:
            with self.db:
                self.db.execute('INSERT INTO coverage_failed_attempts(scan_id,source_type,page,purpose,acquired_at,url,sha256,body_gzip,error) VALUES(?,?,?,?,?,?,?,?,?)',
                                (self.snapshot_id, source_type, page, purpose, captured, source_url, digest, gzip.compress(raw, mtime=0), str(error)))
                self.db.execute('INSERT OR REPLACE INTO coverage_pages VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                (self.snapshot_id, source_type, page, purpose, captured,
                                 source_url, digest, gzip.compress(raw, mtime=0), 0, 0, str(error)))
                self.issue(source_type, page, 'invalidPage', str(error))
                # A bad known page is a recorded hole, not a permanent stop. A
                # missing first page cannot establish a finite traversal plan.
                if not supplemental and purpose == 'scan' and current['planned_pages'] is not None:
                    self.db.execute('UPDATE coverage_categories SET next_page=?,rechecked=0 WHERE scan_id=? AND source_type=?',
                                    (page + 1, self.snapshot_id, source_type))
                    return
            raise CaptureError('Cannot establish/recheck coverage scope: ' + str(error)) from error
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO coverage_pages VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                            (self.snapshot_id, source_type, page, purpose, captured,
                             source_url, digest, gzip.compress(raw, mtime=0), 1, len(items), None))
            if not supplemental:
                self.db.execute('UPDATE coverage_categories SET reported_start=coalesce(reported_start,?),reported_latest=?,planned_pages=max(coalesce(planned_pages,0),?),page_size=coalesce(page_size,?) WHERE scan_id=? AND source_type=?',
                                (meta['count'], meta['count'], meta['pageCount'], meta['perPage'], self.snapshot_id, source_type))
                if current['reported_start'] is not None and (current['reported_start'] != meta['count'] or current['page_size'] != meta['perPage']):
                    self.issue(source_type, page, 'sourceCountChanged', json.dumps({'initial': current['reported_start'], 'now': meta['count'], 'pageSize': meta['perPage']}))
                if len(items) != meta['expected'] or meta['current'] != len(items):
                    self.issue(source_type, page, 'rowCountGap', json.dumps({'expected': meta['expected'], 'reportedCurrent': meta['current'], 'returned': len(items)}))
                if meta['nextPage'] is not (page < meta['pageCount']) or meta['prevPage'] is not (page > 1):
                    self.issue(source_type, page, 'paginationMarkerMismatch', 'Navigation markers disagree with advertised total')
            ids = [int(x['id']) for x in items if isinstance(x, dict) and str(x.get('id', '')).isdigit()]
            previous_max = self.db.execute('SELECT max(CAST(product_id AS INTEGER)) FROM coverage_products WHERE scan_id=? AND ' + ('in_mixed' if source_type == 'mixed' else 'in_sealed') + '=1', (self.snapshot_id,)).fetchone()[0]
            if purpose == 'scan' and page > 1 and ids and previous_max is not None and min(ids) <= previous_max:
                self.issue(source_type, page, 'nonStrictIdOrderAcrossPages', 'Page IDs overlap or precede the prior observed ID range')
            if ids != sorted(ids) or len(ids) != len(set(ids)):
                self.issue(source_type, page, 'nonStrictIdOrder', 'ID ordering is not strictly increasing on this source page')
            if purpose == 'recheck':
                first = self.db.execute("SELECT body_gzip FROM coverage_pages WHERE scan_id=? AND source_type=? AND page=1 AND purpose='scan'", (self.snapshot_id, source_type)).fetchone()
                if first:
                    original = json.loads(gzip.decompress(first['body_gzip']))['items']
                    if [x.get('id') for x in original if isinstance(x, dict)] != [x.get('id') for x in items if isinstance(x, dict)]:
                        self.issue(source_type, page, 'startSampleChanged', 'First-page IDs changed during traversal')
                self.db.execute('UPDATE coverage_categories SET rechecked=1 WHERE scan_id=? AND source_type=?', (self.snapshot_id, source_type))
                return
            # Validate each returned record independently. A malformed row does
            # not hide the other valid rows or later pages.
            for position, item in enumerate(items):
                try:
                    row = normalize(item, self.actual_type(item), captured, digest)
                    if not row['name'].strip() and not row['nameJa'].strip():
                        raise InconsistentSnapshot('Product has no source name')
                    if source_type == 'sealed' and row['productType'] != 'sealed':
                        raise InconsistentSnapshot('Non-sealed item in sealed reference')
                except (CaptureError, ValueError, TypeError, KeyError, AttributeError) as error:
                    product_id = str(item.get('id')) if isinstance(item, dict) and str(item.get('id', '')).isdigit() else None
                    self.db.execute('INSERT INTO coverage_observations VALUES(?,?,?,?,?,?,?)',
                                    (self.snapshot_id, observation_scope, page, position, product_id, None, str(error)))
                    if product_id is not None:
                        self.db.execute('UPDATE coverage_products SET conflicted=1 WHERE scan_id=? AND product_id=?', (self.snapshot_id, product_id))
                    continue
                identity = {k: v for k, v in row.items() if k not in ('capturedAt', 'sourceSha256')}
                signature = hashlib.sha256(encoded(identity)).hexdigest()
                previous = self.db.execute('SELECT * FROM coverage_products WHERE scan_id=? AND product_id=?', (self.snapshot_id, row['id'])).fetchone()
                self.db.execute('INSERT INTO coverage_observations VALUES(?,?,?,?,?,?,?)',
                                (self.snapshot_id, observation_scope, page, position, row['id'], signature, None))
                mixed, sealed = int(source_type == 'mixed'), int(source_type == 'sealed')
                if previous:
                    duplicate = int(not supplemental and bool(previous['in_mixed'] if mixed else previous['in_sealed']))
                    self.db.execute('UPDATE coverage_products SET conflicted=max(conflicted,?),in_mixed=max(in_mixed,?),in_sealed=max(in_sealed,?),duplicate_count=duplicate_count+? WHERE scan_id=? AND product_id=?',
                                    (int(previous['signature'] != signature), mixed, sealed, duplicate, self.snapshot_id, row['id']))
                else:
                    invalid_before = self.db.execute('SELECT 1 FROM coverage_observations WHERE scan_id=? AND product_id=? AND error IS NOT NULL LIMIT 1', (self.snapshot_id, row['id'])).fetchone()
                    self.db.execute('INSERT INTO coverage_products VALUES(?,?,?,?,?,?,?,0)',
                                    (self.snapshot_id, row['id'], encoded(row).decode(), signature, int(bool(invalid_before)), mixed, sealed))
            if not supplemental:
                self.db.execute('UPDATE coverage_categories SET next_page=?,rechecked=0 WHERE scan_id=? AND source_type=?', (page + 1, self.snapshot_id, source_type))
            self.db.execute('UPDATE coverage_scans SET checked_at=? WHERE id=?', (captured, self.snapshot_id))

    def coverage_meta(self):
        scan = self.db.execute('SELECT * FROM coverage_scans WHERE id=?', (self.snapshot_id,)).fetchone()
        categories = {scope: dict(self.coverage_category(scope)) for scope in ('mixed', 'sealed')}
        totals = self.db.execute('SELECT count(*),coalesce(sum(conflicted),0),coalesce(sum(duplicate_count),0),coalesce(sum(in_mixed),0) FROM coverage_products WHERE scan_id=?', (self.snapshot_id,)).fetchone()
        issue_counts = {row[0]: row[1] for row in self.db.execute('SELECT code,count(*) FROM coverage_issues WHERE scan_id=? GROUP BY code', (self.snapshot_id,))}
        invalid = self.db.execute('SELECT count(*) FROM coverage_observations WHERE scan_id=? AND error IS NOT NULL', (self.snapshot_id,)).fetchone()[0]
        saved_reconciliation = self.db.execute('SELECT value FROM coverage_state WHERE key=?', ('reconciliation:' + self.snapshot_id,)).fetchone()
        reconciliation = json.loads(saved_reconciliation[0]) if saved_reconciliation else None
        reported = categories['mixed']['reported_latest']
        complete = scan['status'] == 'finished'
        progress = []
        for scope, cat in categories.items():
            seen = self.db.execute('SELECT count(*) FROM coverage_products WHERE scan_id=? AND ' + ('in_mixed' if scope == 'mixed' else 'in_sealed') + '=1', (self.snapshot_id,)).fetchone()[0]
            pages = self.db.execute("SELECT count(*),coalesce(sum(accepted),0) FROM coverage_pages WHERE scan_id=? AND source_type=? AND purpose='scan'", (self.snapshot_id, scope)).fetchone()
            progress.append({'scope': scope, 'reportedItems': cat['reported_latest'], 'reportedItemsAtStart': cat['reported_start'],
                             'observedItems': seen, 'plannedPages': cat['planned_pages'], 'attemptedPages': pages[0],
                             'validPages': pages[1], 'failedPages': pages[0] - pages[1], 'nextPage': cat['next_page'], 'rechecked': bool(cat['rechecked'])})
        return {'schemaVersion': 1, 'snapshotId': self.snapshot_id, 'complete': False, 'sourceComplete': False,
                'coverage': 'verifiedPartialDirectory', 'rowsValidated': True, 'traversal': 'mixed-id-pages-v1',
                'startedAt': scan['started_at'], 'capturedAt': scan['checked_at'], 'generatedAt': self.timestamp(),
                'scanFinished': complete, 'scanFinishedAt': scan['finished_at'],
                'scanFinishedMeaning': 'All initially advertised pages attempted and root metadata rechecked; not source completeness.',
                'reportedItems': reported, 'observedItems': totals[0], 'observedRootItems': totals[3],
                'missingItems': max(0, reported - totals[0]) if reported is not None else None,
                'observedExcessItems': max(0, totals[0] - reported) if reported is not None else None,
                'referenceOnlyItems': totals[0] - totals[3],
                'missingItemsMeaning': 'Not observed in this scan; includes unvisited pages while scanFinished=false.',
                'duplicateItems': self.db.execute('SELECT count(*) FROM coverage_products WHERE scan_id=? AND duplicate_count>0', (self.snapshot_id,)).fetchone()[0],
                'duplicateObservations': totals[2], 'conflictingItems': totals[1], 'invalidItems': invalid,
                'issues': issue_counts, 'progress': progress, 'reconciliation': reconciliation, 'source': PUBLIC, 'apiSource': API,
                'sourceUpdatedAt': None, 'error': scan['last_error'],
                'priceTimeMeaning': 'Original source page acquisition time; not the store price-update time.'}

    def export_partial(self):
        meta = self.coverage_meta()
        publish_ids = set()
        category_counts = {kind: 0 for kind in CATEGORIES}
        excluded = {'nonPositiveOrUnknownPrice': 0, 'supply': 0, 'conflicting': meta['conflictingItems']}
        # Only validated, unambiguous positive quotations enter the public input.
        for found in self.db.execute('SELECT normalized_json FROM coverage_products WHERE scan_id=? AND conflicted=0 ORDER BY product_id', (self.snapshot_id,)):
            row = json.loads(found[0])
            if row['excludedReason']:
                excluded['supply'] += 1
            elif row['buyJpy'] is None or row['buyJpy'] <= 0:
                excluded['nonPositiveOrUnknownPrice'] += 1
            else:
                publish_ids.add(row['id'])
                category_counts[row['productType']] += 1
        meta.update(publishedItems=len(publish_ids), exclusions=excluded, categoryCounts=category_counts)
        report = {**meta, 'status': 'error' if meta['error'] else 'scanFinished' if meta['scanFinished'] else 'pending',
                  'partialPublication': True, 'requestsThisRun': self.requests}
        stores = [{'id': 'bigweb_online', 'name': 'BIGWEB 线上', 'url': PUBLIC, 'status': 'partial',
                   'coverageStatus': 'partial', 'coverage': '已验证可返回报价；目录计数差异、重复与冲突单列，不代表完整目录',
                   'capturedAt': meta['capturedAt'], 'rows': len(publish_ids)}]
        candidate = self.root / 'bigweb-partial-candidate.json.gz'
        temporary = candidate.with_suffix('.tmp')
        with temporary.open('wb') as stream:
            with gzip.GzipFile(fileobj=stream, mode='wb', mtime=0) as zipped:
                zipped.write(b'{"meta":' + encoded(meta) + b',"stores":' + encoded(stores) + b',"items":[')
                first = True
                for found in self.db.execute('SELECT product_id,normalized_json FROM coverage_products WHERE scan_id=? ORDER BY product_id', (self.snapshot_id,)):
                    if found['product_id'] not in publish_ids: continue
                    if not first: zipped.write(b',')
                    zipped.write(found['normalized_json'].encode()); first = False
                zipped.write(b']}')
            stream.flush(); os.fsync(stream.fileno())
        temporary.replace(candidate)
        target = self.root / 'bigweb-partial.json.gz'
        saved = self.db.execute("SELECT value FROM coverage_state WHERE key='exportedMeta'").fetchone()
        previous_meta = json.loads(saved['value']) if saved else None
        if target.exists() and previous_meta is None:
            # One-time upgrade of the initial coverage export; later runs only
            # read the small metadata record, never parse the old large export.
            with gzip.open(target, 'rt') as handle:
                previous_meta = json.load(handle)['meta']
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO coverage_state VALUES('exportedMeta',?)", (encoded(previous_meta).decode(),))
        same_run = previous_meta is not None and previous_meta.get('snapshotId') == self.snapshot_id
        # First-ever scan is progressive. Later refreshes are candidates until
        # their finite traversal finishes, so 20 new rows cannot erase 100k old
        # quotes. No cross-run quote merge can resurrect quarantined records.
        promote = (not target.exists() or same_run or meta['scanFinished']) and bool(publish_ids)
        # Within the same run, new conflict evidence must also remove its last
        # previously published quote even if that leaves an empty partial file.
        if same_run and meta['observedItems']:
            promote = True
        if promote:
            if target.exists() and previous_meta and not same_run:
                previous = self.root / 'bigweb-partial-previous.json.gz'
                pending = previous.with_suffix('.tmp'); pending.unlink(missing_ok=True)
                os.link(target, pending); pending.replace(previous)
            pending = target.with_suffix('.tmp'); pending.unlink(missing_ok=True)
            os.link(candidate, pending); pending.replace(target)
            previous_meta = meta
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO coverage_state VALUES('exportedSnapshotId',?)", (self.snapshot_id,))
                self.db.execute("INSERT OR REPLACE INTO coverage_state VALUES('exportedMeta',?)", (encoded(meta).decode(),))
        available = target.exists() and previous_meta is not None
        retained = bool(available and previous_meta.get('snapshotId') != self.snapshot_id)
        published_digest = None
        if available:
            digest = hashlib.sha256()
            with target.open('rb') as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
            published_digest = digest.hexdigest()
        report.update(candidateFile=candidate.name, candidateItems=len(publish_ids),
                      partialFile=target.name if available else None,
                      publishedSnapshotId=previous_meta.get('snapshotId') if available else None,
                      publishedSnapshotSha256=published_digest,
                      publishedCapturedAt=previous_meta.get('capturedAt') if available else None,
                      publicPublishedItems=previous_meta.get('publishedItems', 0) if available else 0,
                      retainedPreviousPartial=retained, publicationHeldForRefresh=retained and not meta['scanFinished'],
                      quarantineProductIds=[row[0] for row in self.db.execute('SELECT product_id FROM coverage_products WHERE scan_id=? AND conflicted=1 ORDER BY product_id', (self.snapshot_id,))])
        atomic_json(self.root / 'bigweb-coverage-progress.json', report)
        return report

    def run(self, force_new=False):
        self.deadline = self.monotonic() + self.max_seconds
        self.snapshot_id = self.choose_coverage(force_new)
        scan = self.db.execute('SELECT * FROM coverage_scans WHERE id=?', (self.snapshot_id,)).fetchone()
        if scan['status'] == 'finished':
            saved_path = self.root / 'bigweb-coverage-progress.json'
            if saved_path.exists() and (self.root / 'bigweb-partial.json.gz').exists():
                try:
                    saved = json.loads(saved_path.read_text())
                    if (saved.get('snapshotId') == self.snapshot_id and saved.get('scanFinished')
                            and re.fullmatch('[a-f0-9]{64}', saved.get('publishedSnapshotSha256') or '')):
                        return {**saved, 'requestsThisRun': 0}
                except (ValueError, OSError):
                    pass
            return self.export_partial()
        with self.db:
            self.db.execute('UPDATE coverage_scans SET last_error=NULL WHERE id=?', (self.snapshot_id,))
        try:
            # Establish finite initial scopes before visiting later pages. is_box
            # zero is mixed; sealed is a reference subset, never added to totals.
            for scope in ('mixed', 'sealed'):
                if self.coverage_category(scope)['planned_pages'] is None:
                    raw, at = self.request_url(coverage_url(scope, 1))
                    self.save_coverage_page(scope, 1, raw, at)
            for scope in ('mixed', 'sealed'):
                while True:
                    if self.monotonic() >= self.deadline:
                        raise BudgetReached()
                    cat = self.coverage_category(scope)
                    if cat['next_page'] > cat['planned_pages']:
                        break
                    raw, at = self.request_url(coverage_url(scope, cat['next_page']))
                    self.save_coverage_page(scope, cat['next_page'], raw, at)
            for scope in ('mixed', 'sealed'):
                if not self.coverage_category(scope)['rechecked']:
                    raw, at = self.request_url(coverage_url(scope, 1))
                    self.save_coverage_page(scope, 1, raw, at, 'recheck')
            # A final root recheck can advertise additional pages. Keep this
            # same scan pending until those pages and a new root recheck finish.
            if all(self.coverage_category(scope)['next_page'] > self.coverage_category(scope)['planned_pages']
                   and self.coverage_category(scope)['rechecked'] for scope in ('mixed', 'sealed')):
                with self.db:
                    self.db.execute("UPDATE coverage_scans SET status='finished',finished_at=?,checked_at=? WHERE id=?", (self.timestamp(), self.timestamp(), self.snapshot_id))
        except BudgetReached:
            pass
        except (CaptureError, ValueError, TypeError, KeyError, AttributeError) as error:
            with self.db:
                self.db.execute('UPDATE coverage_scans SET last_error=?,checked_at=? WHERE id=?', (type(error).__name__ + ': ' + str(error), self.timestamp(), self.snapshot_id))
        return self.export_partial()

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--max-pages', type=int, default=300)
    parser.add_argument('--max-seconds', type=float, default=900)
    parser.add_argument('--min-interval', type=float, default=1)
    parser.add_argument('--refresh-hours', type=float, default=6,
                        help='Reuse a complete snapshot until this many hours after completion (default: 6)')
    parser.add_argument('--coverage', action='store_true', help='Scan validated partial coverage; never write the strict complete snapshot')
    parser.add_argument('--force-new', action='store_true', help='Start another round only when no pending round exists')
    args = parser.parse_args(argv)
    if args.max_pages < 1 or args.max_seconds <= 0 or args.min_interval < 0:
        parser.error('Budgets must be positive; minimum interval cannot be negative')
    if not math.isfinite(args.refresh_hours) or args.refresh_hours <= 0:
        parser.error('Refresh interval must be positive and finite')
    args.data_dir.mkdir(parents=True, exist_ok=True)
    with (args.data_dir / 'bigweb.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'status': 'locked', 'error': 'Another BIGWEB capture is running'}))
            return 3
        collector_class = CoverageCollector if args.coverage else Collector
        collector = collector_class(args.data_dir, args.max_pages, args.max_seconds, args.min_interval,
                              refresh_hours=args.refresh_hours)
        try:
            report = collector.run(args.force_new)
        finally:
            collector.close()
    print(json.dumps(report, ensure_ascii=False))
    return 2 if report['error'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
