"""Checkpoint BIGWEB retail inventory, including sold-out SKUs and raw grades.

This uses the website's public products API in is_purchase=0 mode. It never
reads buylist stock as retail stock, and never operates a cart or an account.
The two disjoint official condition filters (NM foil, then NM nonfoil) make
the first bounded pass useful without claiming to cover the entire shop.
SQLite/source bodies are private evidence; only the normalized gzip is input
to the market builder. At most two rounds of source bodies are retained.
"""
import argparse
from collections import Counter
from datetime import timedelta
import fcntl
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
import uuid

from collect_bigweb import (CaptureError, InconsistentSnapshot, atomic_json,
                           encoded, http_fetch, now_iso, number,
                           parse_coverage_page, parse_timestamp)
from retail_http import PersistentHTTPFetch

API = 'https://api.bigweb.co.jp/products'
PUBLIC = 'https://www.bigweb.co.jp/ja/products/mtg'
PARTITIONS = (4, 1)
ALL_PARTITIONS = (4, 1, 2, 3, 13, 5, 6, 661, 662, 663, 0)
SCOPE = 'Official NM single-card retail catalog: ordinary foil and nonfoil, including sold-out items; excludes other grades, special finishes and sealed products'
ALL_SCOPE = 'All official retail condition partitions, including the separately verified blank-grade partition and sold-out cards, PLD/HPLD, signed and etched variants; excludes individually identified sealed/supply products. Blank grades remain unknown. Exact spreads still require compatible NM ordinary finishes.'
CONDITION_LABELS = {1: ('NM', 'ニアミント', 'nonfoil'), 4: ('NM', 'FOILニアミント', 'foil'),
    2: ('PLD', 'プレイド', 'nonfoil'), 3: ('HPLD', 'ヘビー', 'nonfoil'),
    5: ('PLD', 'FOILプレイド', 'foil'), 6: ('HPLD', 'FOILヘビープレイド', 'foil'),
    661: ('NM', 'Etched FOIL NM', 'etched'), 662: ('PLD', 'Etched FOIL PLD', 'etched'),
    663: ('HPLD', 'Etched FOIL HPLD', 'etched')}


def snapshot_items(path):
    """Migrate an old candidate one item at a time, with a bounded JSON buffer."""
    class Reader:
        def __init__(self, stream):
            self.stream, self.buffer, self.pos, self.eof = stream, '', 0, False
            self.decoder = json.JSONDecoder()

        def more(self):
            chunk = self.stream.read(65536)
            self.buffer = self.buffer[self.pos:] + chunk; self.pos = 0
            if len(self.buffer) > 8 * 1024 * 1024: raise CaptureError('Oversized retail snapshot value')
            if not chunk: self.eof = True

        def peek(self):
            while True:
                while self.pos < len(self.buffer) and self.buffer[self.pos].isspace(): self.pos += 1
                if self.pos < len(self.buffer): return self.buffer[self.pos]
                if self.eof: return ''
                self.more()

        def take(self, token):
            if self.peek() != token: raise CaptureError('Malformed retained retail snapshot')
            self.pos += 1

        def value(self):
            self.peek()
            while True:
                try:
                    value, self.pos = self.decoder.raw_decode(self.buffer, self.pos)
                    return value
                except json.JSONDecodeError as error:
                    if self.eof: raise CaptureError('Truncated retained retail snapshot') from error
                    self.more()

    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        reader = Reader(stream); reader.take('{'); valid_header = False
        while reader.peek() != '}':
            key = reader.value(); reader.take(':')
            if key == 'items':
                if not valid_header: raise CaptureError('Retained file lacks a retail header')
                reader.take('[')
                while reader.peek() != ']':
                    row = reader.value()
                    if not isinstance(row, dict): raise CaptureError('Invalid retained retail item')
                    yield row
                    if reader.peek() == ']': break
                    reader.take(',')
                reader.take(']')
            else:
                value = reader.value()
                if key == 'meta': valid_header = isinstance(value, dict) and value.get('kind') == 'retail' and value.get('rowsValidated') is True
            if reader.peek() == '}': break
            reader.take(',')
        reader.take('}')
        if reader.peek(): raise CaptureError('Unexpected trailing snapshot content')


def page_url(condition_id, page):
    if condition_id not in ALL_PARTITIONS or not isinstance(page, int) or page < 1:
        raise ValueError('Invalid retail partition or page')
    return API + '?' + urlencode({'game_id': 1, 'is_purchase': 0, 'is_box': 0,
                                  'condition': json.dumps([condition_id]),
                                  'page': page, 'sortBy': 'id'})


def directory_url():
    return API + '?' + urlencode({'game_id': 1, 'is_purchase': 0, 'is_box': 0, 'page': 1, 'sortBy': 'id'})


def require_retail_url(url):
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    if (parsed.scheme != 'https' or parsed.netloc != 'api.bigweb.co.jp'
            or parsed.path != '/products' or query.get('is_purchase') != ['0']
            or query.get('game_id') != ['1']):
        raise InconsistentSnapshot('Retail normalization requires the explicit official retail URL')


def normalize(item, captured_at, source_hash, source_url):
    require_retail_url(source_url)
    if not isinstance(item, dict) or not str(item.get('id', '')).isdigit() or item.get('game_id') != 1:
        raise InconsistentSnapshot('Invalid official MTG retail SKU')
    identifier = str(item['id'])
    if item.get('is_box') is not False or item.get('is_supply') is not False:
        return None, 'notSingleCard'
    if item.get('is_hidden_price') is not False:
        return None, 'hiddenOrUnconfirmedPrice'
    price = number(item.get('price'))
    if price is None or price <= 0:
        return None, 'nonPositivePrice'
    raw_condition = item.get('card_condition') or item.get('condition') or {}
    if not isinstance(raw_condition, dict): raw_condition = {'web': str(raw_condition)}
    condition_id = number(raw_condition.get('id'))
    label = str(raw_condition.get('web') or '').strip()
    source_grade = str(raw_condition.get('name') or '').strip().upper()
    condition = source_grade if source_grade in ('NM', 'PLD', 'HPLD', 'SIGNED') else 'unknown'
    finish = 'unknown'
    expected = CONDITION_LABELS.get(condition_id)
    if expected and condition == expected[0] and label == expected[1]:
        finish = expected[2]
    if condition_id == 1 and condition == 'NM' and label in ('NM', 'Near Mint'):
        finish = 'nonfoil'
    if condition_id == 13:
        # A signature is a treatment, never evidence for NM quality/foil.
        condition = 'SIGNED' if label == 'サイン' else 'unknown'
    language_raw = item.get('language') or {}
    if not isinstance(language_raw, dict): language_raw = {'web': str(language_raw)}
    language_id = number(language_raw.get('id', item.get('lang')))
    language = {1: 'EN', 2: 'JP'}.get(language_id, 'unknown')
    label_language = str(language_raw.get('web') or '').strip()
    if (language == 'EN' and label_language not in ('英語', 'English', 'EN')) or (language == 'JP' and label_language not in ('日本語', 'Japanese', 'JP', 'JA')):
        language = 'unknown'
    quantity = number(item.get('stock_count'))
    if not isinstance(quantity, int): quantity = None
    sold_out = item.get('is_sold_out')
    conflict = isinstance(sold_out, bool) and quantity is not None and sold_out != (quantity == 0)
    if conflict or item.get('is_preorder_item') is True: quantity = None
    stock_status = 'unknown' if quantity is None else 'in_stock' if quantity > 0 else 'out_of_stock'
    stock_evidence = ('Conflicting official stock_count and is_sold_out; no executable quantity' if conflict else
                      'Preorder product; stock_count is not confirmed immediate stock' if item.get('is_preorder_item') is True else
                      'Official is_purchase=0 stock_count; website labels this field 在庫, not 買取上限枚数')
    cardset = item.get('cardset') or {}
    raw_set = str(cardset.get('slip') or cardset.get('web') or '') if isinstance(cardset, dict) else str(cardset)
    return {
        'store': 'bigweb_online', 'sourceProductId': identifier, 'id': identifier,
        'productType': 'card', 'unit': 'card', 'name': str(item.get('name') or ''),
        'nameJa': str(item.get('fname') or ''), 'rawName': str(item.get('name') or ''),
        'rawSet': raw_set.strip(), 'set': raw_set.strip(),
        'collectorNumber': str(item.get('collector_number') or item.get('card_number') or ''),
        'language': language, 'languageRaw': language_raw, 'condition': condition,
        'conditionRaw': raw_condition,
        'conditionBasis': 'Explicit official retail card_condition.name and card_condition.web; no default grade',
        'finish': finish, 'foil': True if finish == 'foil' else False if finish == 'nonfoil' else None,
        'saleJpy': price, 'quantity': quantity, 'quantityMeaning': 'saleStock',
        'stockStatus': stock_status, 'stockEvidence': stock_evidence,
        'stockCountRaw': item.get('stock_count'), 'sourceSoldOut': sold_out,
        'stockConflict': conflict, 'isPreorder': item.get('is_preorder_item') is True,
        'taxIncluded': None, 'priceEvidence': 'Official retail price field; sale_prices is a crossed-out reference price. Tax inclusion not verified.',
        'capturedAt': captured_at, 'sourceUpdatedAt': None,
        'sourceUrl': PUBLIC + '/cardViewer/' + identifier, 'sourceApiUrl': source_url,
        'sourceSha256': source_hash, 'image': str(item.get('image') or ''),
        'comment': str(item.get('comment') or ''),
        'description': str(item.get('exposition') or item.get('description') or ''),
        'matchStatus': 'unmatched',
    }, None


def parse_page(raw, condition_id, page, captured_at):
    items, meta = parse_coverage_page(raw, page)
    ids = [str(x.get('id', '')) for x in items if isinstance(x, dict)]
    if len(ids) != len(items) or any(not x.isdigit() for x in ids) or len(set(ids)) != len(ids):
        raise InconsistentSnapshot('Missing or repeated retail IDs within a page')
    if [int(x) for x in ids] != sorted(int(x) for x in ids):
        raise InconsistentSnapshot('Official ID order changed')
    digest = hashlib.sha256(raw).hexdigest()
    url = page_url(condition_id, page)
    normalized, exclusions, seen = [], {}, {}
    for parent in items:
        related = parent.get('relatedItems') or []
        if not isinstance(related, list): raise InconsistentSnapshot('Malformed related retail SKUs')
        for item in [parent, *related]:
            raw_condition = item.get('card_condition') or item.get('condition') or {}
            if not isinstance(raw_condition, dict) or number(raw_condition.get('id')) != condition_id:
                raise InconsistentSnapshot('Official condition filter returned a different grade')
            row, excluded = normalize(item, captured_at, digest, url)
            sku = str(item['id'])
            signature = encoded(row or {'excluded': excluded})
            if sku in seen:
                if seen[sku] != signature: raise InconsistentSnapshot('Conflicting parent and related retail SKU')
                continue
            seen[sku] = signature
            if excluded: exclusions[excluded] = exclusions.get(excluded, 0) + 1
            else: normalized.append(row)
    meta.update(actualRows=len(items), sourceIds=ids, reviewedIds=list(seen), exclusions=exclusions,
                shortPage=len(items) != meta['expected'] or meta['current'] != meta['expected'])
    if meta['nextPage'] is not (page < meta['pageCount']) or meta['prevPage'] is not (page > 1):
        raise InconsistentSnapshot('Official next/previous markers disagree with page count')
    return normalized, meta


SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS rounds(id TEXT PRIMARY KEY,started_at TEXT,finished_at TEXT,status TEXT,error TEXT);
CREATE TABLE IF NOT EXISTS partitions(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,condition_id INTEGER,next_page INTEGER DEFAULT 1,reported_start INTEGER,reported_latest INTEGER,page_count INTEGER,page_size INTEGER,rechecked INTEGER DEFAULT 0,PRIMARY KEY(round_id,condition_id));
CREATE TABLE IF NOT EXISTS pages(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,condition_id INTEGER,page INTEGER,purpose TEXT,acquired_at TEXT,url TEXT,sha256 TEXT,body_gzip BLOB,meta_json TEXT,PRIMARY KEY(round_id,condition_id,page,purpose));
CREATE TABLE IF NOT EXISTS products(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,sku TEXT,row_json TEXT,conflicted INTEGER DEFAULT 0,PRIMARY KEY(round_id,sku));
CREATE TABLE IF NOT EXISTS observed(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,sku TEXT,condition_id INTEGER,page INTEGER,PRIMARY KEY(round_id,sku));
CREATE TABLE IF NOT EXISTS issues(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,code TEXT,detail TEXT,UNIQUE(round_id,code,detail));
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS reviewed(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,sku TEXT,PRIMARY KEY(round_id,sku));
CREATE TABLE IF NOT EXISTS published_products(sku TEXT PRIMARY KEY,row_json TEXT NOT NULL,retained INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS directory_checks(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,purpose TEXT,acquired_at TEXT,url TEXT,sha256 TEXT,body_gzip BLOB,meta_json TEXT,PRIMARY KEY(round_id,purpose));
CREATE TABLE IF NOT EXISTS page_failures(round_id TEXT REFERENCES rounds(id) ON DELETE CASCADE,url TEXT,attempts INTEGER,last_error TEXT,PRIMARY KEY(round_id,url));
'''


class Collector:
    def __init__(self, output_dir, max_pages=120, max_seconds=900, min_interval=1,
                 refresh_hours=1, fetch=None, timestamp=now_iso,
                 monotonic=time.monotonic, sleep=time.sleep, all_conditions=False,
                 resume_blocked=False):
        self.root = Path(output_dir); self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / 'bigweb-retail.sqlite')
        self.db.row_factory = sqlite3.Row; self.db.executescript(SCHEMA)
        self.max_pages, self.max_seconds = max_pages, max_seconds
        self.min_interval, self.refresh_hours = min_interval, refresh_hours
        self.transport = PersistentHTTPFetch(min_interval=min_interval, monotonic=monotonic, sleep=sleep) if fetch is None else None
        self.fetch, self.timestamp, self.monotonic, self.sleep = fetch or self.transport, timestamp, monotonic, sleep
        self.all_conditions, self.resume_blocked = all_conditions, resume_blocked
        self.partitions = ALL_PARTITIONS if all_conditions else PARTITIONS
        self.requests = 0; self.last_request = None; self.round_id = None; self.requested_url = None

    def cooldown(self):
        values = dict(self.db.execute("SELECT key,value FROM state WHERE key IN ('cooldownUntil','cooldownReason')"))
        return values

    def issue(self, code, detail):
        self.db.execute('INSERT OR IGNORE INTO issues VALUES(?,?,?)', (self.round_id, code, str(detail)))

    def choose_round(self):
        row = self.db.execute("SELECT * FROM rounds WHERE status IN ('pending','blocked') ORDER BY rowid DESC LIMIT 1").fetchone()
        last = self.db.execute('SELECT * FROM rounds ORDER BY rowid DESC LIMIT 1').fetchone()
        previous_ids = {x[0] for x in self.db.execute('SELECT condition_id FROM partitions WHERE round_id=?', (last['id'],))} if last else set()
        # Once expanded, a later scheduler invocation cannot silently shrink it.
        self.all_conditions = self.all_conditions or bool(previous_ids - set(PARTITIONS))
        self.partitions = ALL_PARTITIONS if self.all_conditions else PARTITIONS
        if row or (last and self.all_conditions and previous_ids != set(ALL_PARTITIONS)):
            row = row or last
            with self.db:
                existing = {x[0] for x in self.db.execute('SELECT condition_id FROM partitions WHERE round_id=?', (row['id'],))}
                missing = [x for x in self.partitions if x not in existing]
                self.db.executemany('INSERT INTO partitions(round_id,condition_id) VALUES(?,?)', [(row['id'], x) for x in missing])
                if missing:
                    self.db.execute('UPDATE partitions SET rechecked=0 WHERE round_id=?', (row['id'],))
                    self.db.execute("UPDATE rounds SET finished_at=NULL,status=CASE WHEN status='blocked' THEN status ELSE 'pending' END WHERE id=?", (row['id'],))
                if row['status'] == 'blocked' and self.resume_blocked:
                    self.db.execute("UPDATE rounds SET status='pending',error=NULL WHERE id=?", (row['id'],))
                    self.db.execute('DELETE FROM page_failures WHERE round_id=?', (row['id'],))
            return row['id']
        now = self.timestamp()
        if last and last['finished_at'] and parse_timestamp(now) < parse_timestamp(last['finished_at']) + timedelta(hours=self.refresh_hours):
            return last['id']
        identifier = 'retail-' + uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO rounds VALUES(?,?,NULL,?,NULL)', (identifier, now, 'pending'))
            self.db.executemany('INSERT INTO partitions(round_id,condition_id) VALUES(?,?)', [(identifier, x) for x in self.partitions])
            old = self.db.execute('SELECT id FROM rounds ORDER BY rowid DESC LIMIT -1 OFFSET 2').fetchall()
            self.db.executemany('DELETE FROM rounds WHERE id=?', [(x['id'],) for x in old])
        return identifier

    @property
    def scope(self):
        return ALL_SCOPE if self.all_conditions else SCOPE

    def accept_directory(self, raw, acquired, purpose):
        _, meta = parse_coverage_page(raw, 1)
        with self.db:
            self.db.execute('DELETE FROM page_failures WHERE round_id=? AND url=?', (self.round_id, directory_url()))
            self.db.execute('INSERT OR REPLACE INTO directory_checks VALUES(?,?,?,?,?,?,?)',
                (self.round_id, purpose, acquired, directory_url(), hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0), encoded(meta).decode()))
            if purpose == 'end':
                start = self.db.execute("SELECT meta_json FROM directory_checks WHERE round_id=? AND purpose='start'", (self.round_id,)).fetchone()
                if start and json.loads(start[0])['count'] != meta['count']:
                    self.issue('unfilteredDirectoryCountChanged', f'{json.loads(start[0])["count"]}:{meta["count"]}')
                total = self.db.execute('SELECT coalesce(sum(reported_start),0) FROM partitions WHERE round_id=?', (self.round_id,)).fetchone()[0]
                if total != meta['count']:
                    self.issue('conditionPartitionTotalMismatch', f'{total}:{meta["count"]}')

    def request(self, url):
        if self.requests >= self.max_pages or self.monotonic() >= self.deadline: return None
        if self.last_request is not None:
            wait = max(0, self.min_interval - (self.monotonic() - self.last_request))
            if self.monotonic() + wait >= self.deadline: return None
            if wait: self.sleep(wait)
        self.last_request = self.monotonic(); self.requests += 1
        self.requested_url = url
        return self.fetch(url), self.timestamp()

    def accept(self, condition_id, page, raw, acquired, purpose='scan'):
        latest = self.root / 'bigweb-retail-latest-response.json.gz'
        temp = latest.with_suffix('.tmp')
        temp.write_bytes(gzip.compress(raw, mtime=0)); temp.replace(latest)
        atomic_json(self.root / 'bigweb-retail-latest-response-receipt.json',
                    {'url': page_url(condition_id, page), 'capturedAt': acquired,
                     'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw), 'purpose': purpose})
        rows, meta = parse_page(raw, condition_id, page, acquired)
        current = self.db.execute('SELECT * FROM partitions WHERE round_id=? AND condition_id=?', (self.round_id, condition_id)).fetchone()
        with self.db:
            self.db.execute('DELETE FROM page_failures WHERE round_id=? AND url=?', (self.round_id, page_url(condition_id, page)))
            self.db.execute('INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,?,?,?,?)', (self.round_id, condition_id, page, purpose, acquired, page_url(condition_id, page), hashlib.sha256(raw).hexdigest(), gzip.compress(raw, mtime=0), encoded(meta).decode()))
            if current['reported_start'] is None:
                self.db.execute('UPDATE partitions SET reported_start=?,page_count=?,page_size=? WHERE round_id=? AND condition_id=?', (meta['count'], meta['pageCount'], meta['perPage'], self.round_id, condition_id))
            elif (current['reported_start'], current['page_count'], current['page_size']) != (meta['count'], meta['pageCount'], meta['perPage']):
                self.issue('sourceCountChanged', f'{condition_id}:{page}:{meta["count"]}')
            self.db.execute('UPDATE partitions SET reported_latest=? WHERE round_id=? AND condition_id=?', (meta['count'], self.round_id, condition_id))
            if meta['shortPage']: self.issue('shortPage', f'{condition_id}:{page}')
            if purpose == 'recheck':
                first = self.db.execute("SELECT meta_json FROM pages WHERE round_id=? AND condition_id=? AND page=1 AND purpose='scan'", (self.round_id, condition_id)).fetchone()
                if json.loads(first[0])['sourceIds'] != meta['sourceIds']: self.issue('firstPageMembershipChanged', condition_id)
                self.db.execute('UPDATE partitions SET rechecked=1 WHERE round_id=? AND condition_id=?', (self.round_id, condition_id))
                return
            if page > 1:
                previous_page = self.db.execute("SELECT meta_json FROM pages WHERE round_id=? AND condition_id=? AND page=? AND purpose='scan'", (self.round_id, condition_id, page-1)).fetchone()
                prior_ids = json.loads(previous_page[0])['sourceIds'] if previous_page else []
                if prior_ids and meta['sourceIds'] and int(prior_ids[-1]) >= int(meta['sourceIds'][0]):
                    self.issue('crossPageOrderChanged', f'{condition_id}:{page}')
            for sku in meta['sourceIds']:
                if self.db.execute('SELECT 1 FROM observed WHERE round_id=? AND sku=?', (self.round_id, sku)).fetchone(): self.issue('repeatedSourceId', sku)
                else: self.db.execute('INSERT INTO observed VALUES(?,?,?,?)', (self.round_id, sku, condition_id, page))
            for row in rows:
                sku = row['sourceProductId']
                previous = self.db.execute('SELECT row_json FROM products WHERE round_id=? AND sku=?', (self.round_id, sku)).fetchone()
                if previous:
                    old = json.loads(previous[0])
                    fields = ('saleJpy', 'quantity', 'stockStatus', 'condition', 'finish', 'language', 'rawSet', 'name')
                    if any(old.get(k) != row.get(k) for k in fields):
                        self.db.execute('UPDATE products SET conflicted=1 WHERE round_id=? AND sku=?', (self.round_id, sku)); self.issue('conflictingSku', sku)
                else: self.db.execute('INSERT INTO products(round_id,sku,row_json) VALUES(?,?,?)', (self.round_id, sku, encoded(row).decode()))
            self.db.execute('UPDATE partitions SET next_page=? WHERE round_id=? AND condition_id=?', (page + 1, self.round_id, condition_id))

    def progress(self):
        row = dict(self.db.execute('SELECT * FROM rounds WHERE id=?', (self.round_id,)).fetchone())
        parts = [dict(x) for x in self.db.execute('SELECT * FROM partitions WHERE round_id=? ORDER BY condition_id DESC', (self.round_id,))]
        for part in parts: part.pop('round_id', None)
        parts.sort(key=lambda p: self.partitions.index(p['condition_id']))
        checks = {x['purpose']: {**json.loads(x['meta_json']), 'capturedAt': x['acquired_at'], 'sourceSha256': x['sha256']} for x in self.db.execute('SELECT * FROM directory_checks WHERE round_id=?', (self.round_id,))}
        report = {'snapshotId': self.round_id, 'scope': self.scope, 'scopeConditionIds': list(self.partitions), 'startedAt': row['started_at'], 'finishedAt': row['finished_at'], 'status': row['status'], 'lastError': row['error'], 'partitions': parts, 'directoryChecks': checks, 'issues': [dict(x) for x in self.db.execute('SELECT code,detail FROM issues WHERE round_id=?', (self.round_id,))], 'requestsThisRun': self.requests,
                  'pageFailures': [dict(x) for x in self.db.execute('SELECT url,attempts,last_error FROM page_failures WHERE round_id=?', (self.round_id,))]}
        if self.transport: report['transport'] = self.transport.stats()
        report.update(self.cooldown())
        atomic_json(self.root / 'bigweb-retail-progress.json', report)
        return report

    def publish(self):
        progress = self.progress()
        target = self.root / 'bigweb-retail.json.gz'
        failed = bool(progress['lastError'])
        parts = progress['partitions']
        planned = sum(x['reported_start'] or 0 for x in parts)
        observed = self.db.execute('SELECT count(*) FROM observed WHERE round_id=?', (self.round_id,)).fetchone()[0]
        complete = progress['status'] == 'finished' and not progress['issues'] and observed == planned
        pages = self.db.execute("SELECT count(*) FROM pages WHERE round_id=? AND purpose='scan'", (self.round_id,)).fetchone()[0]
        exclusions = {}
        for record in self.db.execute("SELECT meta_json FROM pages WHERE round_id=? AND purpose='scan'", (self.round_id,)):
            page_meta = json.loads(record[0])
            for key, value in page_meta['exclusions'].items(): exclusions[key] = exclusions.get(key, 0) + value
        # The retained publication is a persistent SQLite relation, not another
        # in-memory copy of a quarter-million quote dictionaries. Replacing the
        # gzip happens before committing this merge, so an interrupted write
        # leaves the last published file and merge state recoverable.
        with self.db:
            initialized = self.db.execute("SELECT 1 FROM state WHERE key='publicationInitialized'").fetchone()
            if not initialized:
                if target.exists():
                    for old in snapshot_items(target):
                        sku = str(old.get('sourceProductId') or '')
                        if old.get('store') != 'bigweb_online' or not sku.isdigit(): raise CaptureError('Unexpected retained retail SKU')
                        self.db.execute('INSERT OR REPLACE INTO published_products VALUES(?,?,?)', (sku, encoded(old).decode(), int(bool(old.get('retainedPrevious')))))
                self.db.execute("INSERT OR REPLACE INTO state VALUES('publicationInitialized','1')")
            for record in self.db.execute("SELECT meta_json FROM pages WHERE round_id=? AND purpose='scan'", (self.round_id,)):
                page_meta = json.loads(record[0])
                self.db.executemany('INSERT OR IGNORE INTO reviewed VALUES(?,?)', ((self.round_id, sku) for sku in page_meta.get('reviewedIds', page_meta['sourceIds'])))
            if complete:
                self.db.execute('DELETE FROM published_products')
            else:
                self.db.execute('DELETE FROM published_products WHERE sku IN (SELECT sku FROM reviewed WHERE round_id=?)', (self.round_id,))
                cursor = self.db.execute('SELECT sku,row_json FROM published_products WHERE retained=0')
                for old in cursor:
                    row = json.loads(old['row_json'])
                    row.update(failed=True, retainedPrevious=True, retainedReason='Not rechecked in the current retail scan; capturedAt is unchanged')
                    self.db.execute('UPDATE published_products SET row_json=?,retained=1 WHERE sku=?', (encoded(row).decode(), old['sku']))
            self.db.execute('INSERT OR REPLACE INTO published_products SELECT sku,row_json,0 FROM products WHERE round_id=? AND conflicted=0', (self.round_id,))
            count, retained = self.db.execute('SELECT count(*),coalesce(sum(retained),0) FROM published_products').fetchone()
            counts, captured = Counter(), None
            for (text,) in self.db.execute('SELECT row_json FROM published_products'):
                row = json.loads(text); counts[row['stockStatus']] += 1
                if captured is None or row['capturedAt'] > captured: captured = row['capturedAt']
            meta = {'schemaVersion': 1, 'kind': 'retail', 'generatedAt': self.timestamp(), 'rowsValidated': True,
                'snapshotId': self.round_id, 'scope': self.scope, 'coverage': 'completePublicDirectory' if complete else 'partial',
                'complete': complete, 'scanFinished': progress['status'] == 'finished', 'startedAt': progress['startedAt'],
                'completedAt': progress['finishedAt'] if complete else None, 'sourceReportedItems': planned,
                'sourceCountsComplete': all(x['reported_start'] is not None for x in parts),
                'scopeConditionIds': list(self.partitions),
                'allOfficialConditions': self.all_conditions,
                'unfilteredDirectoryReportedItems': progress['directoryChecks'].get('end', progress['directoryChecks'].get('start', {})).get('count'),
                'unpartitionedReportedItems': max(0, progress['directoryChecks'].get('end', progress['directoryChecks'].get('start', {})).get('count', planned) - planned) if all(x['reported_start'] is not None for x in parts) else None,
                'completenessBasis': 'Unique source IDs, every planned page, stable per-partition totals and first-page rechecks; all-condition scans also require start/end unfiltered totals equal the partition sum. Non-cards and invalid prices are explicit exclusions. Observed over a scan interval, not an atomic stock snapshot.',
                'sourceObservedItems': observed, 'sourceGap': max(0, planned-observed) if progress['status'] == 'finished' else None,
                'remainingReportedItems': max(0, planned-observed), 'capturedPages': pages,
                'plannedPages': sum(x['page_count'] or 0 for x in parts), 'capturedAt': captured,
                'itemCount': count, 'retainedPreviousItems': retained,
                'currentScanItems': count - retained, 'inStockItems': counts['in_stock'],
                'outOfStockItems': counts['out_of_stock'], 'unknownStockItems': counts['unknown'],
                'exclusions': exclusions, 'issues': progress['issues'], 'captureFailed': failed,
                'refreshStatus': 'retained' if failed or retained else 'ok', 'progress': progress}
            store = {'id': 'bigweb_online', 'name': 'BIGWEB 线上', 'url': PUBLIC,
                   'status': 'retained' if failed else 'partial' if retained else 'ok', 'error': progress['lastError'], 'capturedAt': captured,
                   'retailQuotes': count, 'retailScope': self.scope}
            self.write_snapshot(target, meta, store)
        return progress

    def write_snapshot(self, path, meta, store):
        tmp = path.with_suffix(path.suffix + '.tmp')
        try:
            with gzip.open(tmp, 'wt', encoding='utf-8', compresslevel=6) as stream:
                stream.write('{"meta":' + encoded(meta).decode() + ',"stores":' + encoded([store]).decode() + ',"items":[')
                first = True
                for (text,) in self.db.execute('SELECT row_json FROM published_products ORDER BY CAST(sku AS INTEGER)'):
                    if not first: stream.write(',')
                    stream.write(text); first = False
                stream.write(']}')
            tmp.replace(path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def run(self):
        self.deadline = self.monotonic() + self.max_seconds
        self.round_id = self.choose_round()
        row = self.db.execute('SELECT * FROM rounds WHERE id=?', (self.round_id,)).fetchone()
        if row['status'] != 'pending': return self.publish() if row['status'] == 'blocked' else self.progress()
        cooldown = self.cooldown()
        if cooldown.get('cooldownUntil') and parse_timestamp(self.timestamp()) < parse_timestamp(cooldown['cooldownUntil']):
            return self.publish()
        with self.db: self.db.execute("DELETE FROM state WHERE key IN ('cooldownUntil','cooldownReason')")
        with self.db: self.db.execute('UPDATE rounds SET error=NULL WHERE id=?', (self.round_id,))
        try:
            if self.all_conditions and not self.db.execute("SELECT 1 FROM directory_checks WHERE round_id=? AND purpose='start'", (self.round_id,)).fetchone():
                result = self.request(directory_url())
                if result is None: return self.publish()
                self.accept_directory(*result, purpose='start')
            for condition_id in self.partitions:
                while True:
                    part = self.db.execute('SELECT * FROM partitions WHERE round_id=? AND condition_id=?', (self.round_id, condition_id)).fetchone()
                    if part['page_count'] is not None and part['next_page'] > part['page_count']: break
                    result = self.request(page_url(condition_id, part['next_page']))
                    if result is None: return self.publish()
                    self.accept(condition_id, part['next_page'], *result); self.progress()
            for condition_id in self.partitions:
                part = self.db.execute('SELECT * FROM partitions WHERE round_id=? AND condition_id=?', (self.round_id, condition_id)).fetchone()
                if part['rechecked']: continue
                result = self.request(page_url(condition_id, 1))
                if result is None: return self.publish()
                self.accept(condition_id, 1, *result, purpose='recheck')
            if self.all_conditions:
                result = self.request(directory_url())
                if result is None: return self.publish()
                self.accept_directory(*result, purpose='end')
            with self.db: self.db.execute("UPDATE rounds SET status='finished',finished_at=? WHERE id=?", (self.timestamp(), self.round_id))
        except (CaptureError, ValueError, TypeError, KeyError, HTTPError, URLError, TimeoutError, OSError) as error:
            failure = {'url': self.requested_url, 'attemptedAt': self.timestamp(), 'error': type(error).__name__ + ': ' + str(error)}
            with self.db:
                self.db.execute('UPDATE rounds SET error=? WHERE id=?', (failure['error'], self.round_id))
                self.db.execute('INSERT INTO page_failures VALUES(?,?,1,?) ON CONFLICT(round_id,url) DO UPDATE SET attempts=attempts+1,last_error=excluded.last_error', (self.round_id, self.requested_url, failure['error']))
                attempts = self.db.execute('SELECT attempts FROM page_failures WHERE round_id=? AND url=?', (self.round_id, self.requested_url)).fetchone()[0]
                failure['failedRunsAtUrl'] = attempts
                if attempts >= 3:
                    self.db.execute("UPDATE rounds SET status='blocked' WHERE id=?", (self.round_id,))
                    failure['blocked'] = True
                if isinstance(error, HTTPError) and error.code in (401, 403, 429, 451):
                    until = (parse_timestamp(failure['attemptedAt']) + timedelta(hours=6)).isoformat(timespec='seconds')
                    self.db.executemany('INSERT OR REPLACE INTO state VALUES(?,?)', [('cooldownUntil', until), ('cooldownReason', f'HTTP {error.code}')])
                    failure.update(httpStatus=error.code, cooldownUntil=until)
            atomic_json(self.root / 'bigweb-retail-failure-receipt.json', failure)
            if isinstance(error, HTTPError): error.close()
            # One failed request ends the run; the next scheduled run resumes.
            self.publish()
            return self.progress()
        return self.publish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--max-pages', type=int, default=120)
    parser.add_argument('--max-seconds', type=float, default=900)
    parser.add_argument('--min-interval', type=float, default=1)
    parser.add_argument('--refresh-hours', type=float, default=1)
    parser.add_argument('--all-conditions', action='store_true', help='Extend the current NM round to all official conditions without rescanning completed pages')
    parser.add_argument('--resume-blocked', action='store_true', help='Explicitly resume the same checkpoint after three failed runs at one URL; HTTP cooldown still applies')
    args = parser.parse_args()
    if args.max_pages < 1 or args.max_seconds <= 0 or args.min_interval < 0 or args.refresh_hours < 0: parser.error('Invalid collection budget')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / 'bigweb-retail.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collector = Collector(**vars(args))
        try: print(json.dumps(collector.run(), ensure_ascii=False))
        finally:
            if collector.transport: collector.transport.close()
            collector.db.close()


if __name__ == '__main__':
    main()
