import gzip
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import collect_cardrush_retail as cr

POLICY = '<p>特に表記が無い場合ニアミント(NM)～ニアミントマイナス(NM-)</p>'.encode()
AT = '2026-12-05T00:00:00+00:00'


def item(pid, title=None, price='1,200円 (税込)', stock='在庫数 3枚'):
    title = title or f'(FOIL)({pid:04d})稲妻/Lightning Bolt《英語》【TST】'
    return f'<a class="item_data_link" href="https://www.cardrush-mtg.jp/product/{pid}"><img alt="{title}" src="/data/card.jpg"><span class="goods_name">{title}</span><p class="selling_price">{price}</p><p class="stock">{stock}</p></a>'


def listing(ids, total=None, page=1, changes=None):
    total = len(ids) if total is None else total
    next_link = f'<a class="to_next_page" href="/product-list?available=1&amp;page={page+1}">次 »</a>' if page * 100 < total else ''
    products = ''.join(item(i, **(changes or {}).get(i, {})) for i in ids)
    return ('<div class="category_item_count">' + f'{total:,} 件</div><select name="num"><option value="100" selected>100</option></select><input type="hidden" name="available" value="1"><input type="checkbox" name="available" checked value="1">' + products + next_link).encode()


def unpriced_item(pid):
    # Official page 131: complete card tile and explicit stock, no price/cart.
    title = f'(FOIL)({pid:04d})稲妻/Lightning Bolt《英語》【TST】'
    return (f'<div class="item_data" data-product-id="{pid}"><a class="item_data_link" href="https://www.cardrush-mtg.jp/product/{pid}">'
            f'<span class="goods_name">{title}</span><div class="item_info"><p class="stock">在庫数 1枚</p></div></a></div>').encode()


def all_listing(ids, total=None, page=1, changes=None):
    return listing(ids, total, page, changes).replace(b' checked value="1"', b' value="1"').replace(b'?available=1&amp;page=', b'?page=')


def snapshot(folder):
    import json
    return json.loads(gzip.decompress((Path(folder) / 'cardrush-retail.json.gz').read_bytes()))


class FakeClock:
    def __init__(self): self.now = 0; self.waits = []
    def __call__(self): return self.now
    def sleep(self, seconds): self.waits.append(seconds); self.now += seconds


class CardRushRetailTests(unittest.TestCase):
    def setUp(self): self.policy = cr.parse_condition_policy(POLICY)

    def parse(self, raw, page=1):
        return cr.parse_listing(raw, cr.START + (f'&page={page}' if page > 1 else ''), AT, self.policy)

    def test_price_stock_tax_and_range_are_preserved(self):
        row = self.parse(listing([15]))['items'][0]
        self.assertEqual((row['saleJpy'], row['quantity'], row['stockStatus'], row['taxIncluded']), (1200, 3, 'in_stock', True))
        self.assertEqual((row['condition'], row['conditionRaw']), ('NM_RANGE', 'NM～NM-'))
        self.assertEqual(row['cardRushName'], '(FOIL)(0015)稲妻/Lightning Bolt')
        self.assertEqual((row['language'], row['rawSet'], row['collectorNumber']), ('EN', 'TST', '15'))
        self.assertEqual(row['sourceSha256'], cr.digest(listing([15])))

    def test_out_of_stock_and_unquantified_stock_not_fabricated(self):
        rows = self.parse(listing([1, 2, 3], changes={1: {'stock': '在庫なし'}, 2: {'stock': '在庫あり'}, 3: {'stock': 'お一人様4枚まで'}}))['items']
        self.assertEqual([(r['quantity'], r['stockStatus']) for r in rows], [(0, 'out_of_stock'), (None, 'in_stock'), (None, 'unknown')])

    def test_unknown_stock_phrase_does_not_become_positive_integer(self):
        row = self.parse(listing([1], changes={1: {'stock': '在庫数 少量'}}))['items'][0]
        self.assertIsNone(row['quantity']); self.assertEqual(row['stockStatus'], 'unknown')

    def test_explicit_grade_special_treatments_and_name_false_positives(self):
        rows = [cr.parse_title(s, self.policy) for s in [
            '[EX+](FOIL)(015)稲妻/Lightning Bolt《英語》【TST】',
            '[NM]稲妻/Lightning Bolt《日本語》【TST】',
            '(サージFOIL)原初のうねり/Primal Surge《英語》【TST】',
            '(エッチングFOIL)原初のうねり/Primal Surge《英語》【TST】',
            '原初のうねり/Primal Surge《英語》【TST】',
            '(サインド)稲妻/Lightning Bolt《英語》【TST】',
            '〔PSA10鑑定済〕(レイズドFOIL)稲妻/Lightning Bolt《英語》【TST】']]
        self.assertEqual([r['condition'] for r in rows], ['PLD', 'NM', 'NM_RANGE', 'NM_RANGE', 'NM_RANGE', 'SIGNED', 'GRADED'])
        self.assertEqual([r['finish'] for r in rows[:5]], ['foil', 'nonfoil', 'special', 'etched', 'nonfoil'])
        self.assertEqual(rows[0]['conditionRaw'], 'EX+')

    def test_unverified_policy_does_not_assume_nm(self):
        self.assertEqual(cr.parse_title('稲妻/Lightning Bolt《英語》【TST】', None)['condition'], 'unknown')
        with self.assertRaises(ValueError): cr.parse_condition_policy(b'<p>Near mint</p>')

    def test_named_or_unknown_foil_treatment_never_becomes_ordinary_foil(self):
        for marker in ['マナFOIL', 'ファセットFOIL', 'FutureUnknownFOIL']:
            row = cr.parse_title(f'({marker})(0001)稲妻/Lightning Bolt《英語》【TST】', self.policy)
            self.assertEqual(row['finish'], 'special')
            self.assertIsNone(row['foil'])
            self.assertIn(marker, row['treatmentMarkers'])

    def test_saved_identity_upgrade_keeps_quote_stock_date_and_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing([1], changes={1: {'title': '(マナFOIL)(0001)稲妻/Lightning Bolt《英語》【TST】'}}), sleeper=lambda _: None)
            db = cr.database(Path(temp) / 'cardrush-retail.sqlite3')
            before = json.loads(db.execute('SELECT payload FROM products').fetchone()[0])
            broken = {**before, 'finish': 'foil', 'foil': True, 'parserRevision': 1}
            with db:
                cr.put_state(db, 'parserRevision', 1)
                db.execute('UPDATE products SET payload=?', (cr.json_text(broken),))
            cr.upgrade_saved_identities(db)
            after = json.loads(db.execute('SELECT payload FROM products').fetchone()[0]); db.close()
            self.assertEqual(after['finish'], 'special')
            for key in ['saleJpy', 'quantity', 'stockStatus', 'capturedAt', 'stockObservedAt', 'sourceSha256', 'conditionPolicySha256']:
                self.assertEqual(before[key], after[key], key)

    def test_non_cards_and_price_ranges_are_accounted_exclusions(self):
        result = self.parse(listing([1, 2, 3], changes={1: {'title': 'ブースターBOX《-》【未開封BOX】', 'stock': '在庫数 2個'}, 2: {'price': '880円～5,980円(税込)'}, 3: {'title': '【当店初利用の方限定特価品】稲妻'}}))
        self.assertEqual(result['items'], [])
        self.assertEqual({r['reason'] for r in result['exclusions']}, {'notSingleCard', 'priceRangeRequiresSkuSelection', 'restrictedIntroductoryOffer'})
        self.assertEqual(len(result['sourceIds']), 3)

    def test_complete_unpriced_tile_is_accounted_without_a_quote(self):
        raw = listing([1, 2]).replace(item(1).encode(), unpriced_item(1))
        parsed = self.parse(raw)
        self.assertEqual([r['sourceProductId'] for r in parsed['items']], ['2'])
        self.assertEqual(parsed['sourceIds'], ['1', '2'])
        excluded = parsed['exclusions'][0]
        self.assertEqual(excluded['reason'], 'unpricedPublicListing')
        self.assertEqual((excluded['sourcePage'], excluded['sourceSha256'], excluded['capturedAt']), (1, cr.digest(raw), AT))
        self.assertEqual(excluded['stockEvidence'], '在庫数 1枚')
        self.assertNotIn('saleJpy', excluded)

    def test_missing_price_is_not_a_generic_skip_for_broken_or_new_markup(self):
        valid = unpriced_item(1)
        variants = [
            valid.replace(b'item_info', b'unknown_info'),
            valid.replace(b'goods_name', b'unknown_name'),
            valid.replace('在庫数 1枚'.encode(), b'unknown'),
            valid.replace(b'</a>', b'<div class="price"></div></a>'),
            valid.replace(b'</a>', '<div class="new_price">1,000円(税込)</div></a>'.encode()),
            valid.replace(b'</a>', b'</a><div class="add_cart"><form><input type="submit"></form></div>'),
        ]
        for variant in variants:
            with self.assertRaises(ValueError): self.parse(listing([1]).replace(item(1).encode(), variant))

    def test_unpriced_refresh_keeps_old_price_date_but_invalidates_stock(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing([1]), sleeper=lambda _: None)
            before = snapshot(temp)['items'][0]
            raw = listing([1]).replace(item(1).encode(), unpriced_item(1))
            result = cr.collect(temp, refresh_hours=0, fetcher=lambda _: raw, sleeper=lambda _: None)
            after = snapshot(temp)['items'][0]
            self.assertEqual((after['saleJpy'], after['capturedAt'], after['sourceSha256']), (before['saleJpy'], before['capturedAt'], before['sourceSha256']))
            self.assertEqual(after['stockStatus'], 'unknown'); self.assertIsNone(after['quantity']); self.assertTrue(after['failed'])
            self.assertEqual(result['excludedProducts'], {'unpricedPublicListing': 1})

    def test_broken_or_duplicate_page_never_silently_drops_rows(self):
        for raw in [listing([1, 1]), listing([1]).replace(b'selling_price', b'missing_price'), listing([1]).replace(b'1,200', b'N/A'), listing([1], total=100)]:
            with self.assertRaises(ValueError): self.parse(raw)

    def test_next_link_cannot_escape_or_remove_stock_filter(self):
        raw = listing(range(1, 101), total=101)
        for target in [b'https://evil.test/?page=2', b'/product-list?page=2', b'/product-list?available=1&amp;page=3']:
            changed = raw.replace(b'/product-list?available=1&amp;page=2', target)
            with self.assertRaises(ValueError): self.parse(changed)

    def test_checkpoint_resume_and_complete_accounting(self):
        pages = {cr.CONDITION_URL: POLICY, cr.START: listing(range(1, 101), total=102), cr.START + '&page=2': listing([101, 102], total=102, page=2)}
        with tempfile.TemporaryDirectory() as temp:
            calls = []
            def fetch(url): calls.append(url); return pages[url]
            first = cr.collect(temp, max_pages=1, fetcher=fetch, sleeper=lambda _: None)
            self.assertEqual(first['status'], 'partial'); self.assertEqual(first['rows'], 100)
            second = cr.collect(temp, max_pages=1, fetcher=fetch, sleeper=lambda _: None)
            self.assertEqual(second['status'], 'ok'); self.assertEqual(second['rows'], 102)
            self.assertEqual(calls, [cr.CONDITION_URL, cr.START, cr.START + '&page=2'])
            out = snapshot(temp); self.assertEqual(out['meta']['coverage'], 'completePublicDirectory'); self.assertEqual(out['meta']['scope'], 'inStockPublicDirectory')
            self.assertEqual(len({r['sourceProductId'] for r in out['items']}), 102)

    def test_failure_retains_quote_timestamp_and_next_page_then_cooldown(self):
        with tempfile.TemporaryDirectory() as temp:
            pages = {cr.CONDITION_URL: POLICY, cr.START: listing(range(1, 101), total=101)}
            cr.collect(temp, max_pages=1, fetcher=pages.__getitem__, sleeper=lambda _: None)
            before = snapshot(temp)['items'][0]
            def denied(url): raise HTTPError(url, 403, 'Forbidden', {}, None)
            result = cr.collect(temp, fetcher=denied, sleeper=lambda _: None)
            after = snapshot(temp)['items'][0]
            self.assertEqual(result['status'], 'retained'); self.assertTrue(after['failed'])
            self.assertEqual((before['saleJpy'], before['capturedAt']), (after['saleJpy'], after['capturedAt']))
            self.assertIn('page=2', result['nextUrl'])
            cr.collect(temp, fetcher=lambda _: self.fail('Cooldown must not request again'), sleeper=lambda _: None)

    def seed_retry_checkpoint(self, temp):
        cr.collect(temp, max_pages=1, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing(range(1, 101), total=101), sleeper=lambda _: None)
        return snapshot(temp)['items'][0]

    def test_transient_server_errors_retry_same_page_then_commit_once(self):
        with tempfile.TemporaryDirectory() as temp:
            before = self.seed_retry_checkpoint(temp); clock = FakeClock(); calls = []; bodies = []
            def fetch(url):
                calls.append(url)
                if len(calls) <= 2:
                    body = io.BytesIO(b'server error'); bodies.append(body)
                    raise HTTPError(url, [500, 502][len(calls) - 1], 'Server error', {}, body)
                self.assertTrue(all(body.closed for body in bodies))
                return listing([101], total=101, page=2)
            result = cr.collect(temp, fetcher=fetch, sleeper=clock.sleep, clock=clock)
            self.assertEqual(calls, [cr.START + '&page=2'] * 3)
            self.assertEqual([x for x in clock.waits if x], [10, 30])
            self.assertEqual((result['status'], result['pagesCompleted'], result['rows']), ('ok', 2, 101))
            self.assertEqual(result['transport']['httpRetries'], 2)
            self.assertEqual(result['transport']['transientHttpFailures'], 2)
            self.assertEqual(result['transport']['lastHttpRetryDecision'], 'recovered')
            after = next(r for r in snapshot(temp)['items'] if r['sourceProductId'] == before['sourceProductId'])
            self.assertEqual(after, before)
            db = cr.database(Path(temp) / 'cardrush-retail.sqlite3')
            self.assertEqual(cr.read_state(db, 'transportLastRun'), result['transport']); db.close()

    def test_transient_error_exhaustion_retains_page_cursor_and_closes_responses(self):
        with tempfile.TemporaryDirectory() as temp:
            before = self.seed_retry_checkpoint(temp); clock = FakeClock(); calls = []; bodies = []
            def fetch(url):
                calls.append(url); body = io.BytesIO(b'gateway timeout'); bodies.append(body)
                raise HTTPError(url, 504, 'Gateway timeout', {}, body)
            result = cr.collect(temp, fetcher=fetch, sleeper=clock.sleep, clock=clock)
            self.assertEqual(calls, [cr.START + '&page=2'] * 3)
            self.assertTrue(all(body.closed for body in bodies))
            self.assertEqual((result['status'], result['pagesCompleted'], result['rows']), ('retained', 1, 100))
            self.assertEqual(result['nextUrl'], cr.START + '&page=2')
            self.assertEqual(result['transport']['lastHttpRetryDecision'], 'attemptsExhausted')
            self.assertEqual(result['transport']['httpRetries'], 2)
            after = snapshot(temp)['items'][0]
            for key in ['saleJpy', 'quantity', 'capturedAt', 'sourceSha256']: self.assertEqual(after[key], before[key])

    def test_denials_and_503_never_gain_http_retries(self):
        for code in [401, 403, 429, 451, 503]:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temp:
                self.seed_retry_checkpoint(temp); clock = FakeClock(); calls = []; body = io.BytesIO(b'denied')
                def fetch(url): calls.append(url); raise HTTPError(url, code, 'Unavailable', {}, body)
                result = cr.collect(temp, fetcher=fetch, sleeper=clock.sleep, clock=clock)
                self.assertEqual(calls, [cr.START + '&page=2']); self.assertTrue(body.closed)
                self.assertEqual([x for x in clock.waits if x], [])
                self.assertEqual(result['transport']['httpRetries'], 0)
                self.assertEqual(result['transport']['lastHttpRetryDecision'], 'notRetryable')
                self.assertEqual(bool(result['blockedUntil']), code in cr.BLOCKED)

    def test_retry_stops_before_wait_when_time_budget_would_expire(self):
        with tempfile.TemporaryDirectory() as temp:
            self.seed_retry_checkpoint(temp); clock = FakeClock(); calls = []
            def fetch(url): calls.append(url); raise HTTPError(url, 500, 'Server error', {}, io.BytesIO())
            result = cr.collect(temp, max_seconds=10, fetcher=fetch, sleeper=clock.sleep, clock=clock)
            self.assertEqual(calls, [cr.START + '&page=2']); self.assertEqual(clock.waits, [])
            self.assertEqual(result['transport']['httpRetries'], 0)
            self.assertEqual(result['transport']['lastHttpRetryDecision'], 'timeBudgetExhausted')
            self.assertEqual(result['pagesCompleted'], 1)

    def test_overslept_retry_does_not_issue_a_request_after_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            self.seed_retry_checkpoint(temp); clock = FakeClock(); calls = []
            def fetch(url): calls.append(url); raise HTTPError(url, 500, 'Server error', {}, io.BytesIO())
            def oversleep(seconds): clock.sleep(seconds + 20)
            result = cr.collect(temp, max_seconds=20, fetcher=fetch, sleeper=oversleep, clock=clock)
            self.assertEqual(calls, [cr.START + '&page=2'])
            self.assertEqual(result['transport']['httpRetries'], 0)
            self.assertEqual(result['transport']['lastHttpRetryDecision'], 'timeBudgetExhausted')

    def test_parser_failure_and_legacy_flag_resume_same_next_page(self):
        for legacy in [False, True]:
            with tempfile.TemporaryDirectory() as temp:
                cr.collect(temp, max_pages=1, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing(range(1, 101), total=101), sleeper=lambda _: None)
                db = cr.database(Path(temp) / 'cardrush-retail.sqlite3'); before = cr.read_state(db, 'scan'); db.close()
                failed = cr.collect(temp, fetcher=lambda _: b'<html>maintenance</html>', sleeper=lambda _: None)
                db = cr.database(Path(temp) / 'cardrush-retail.sqlite3'); saved = cr.read_state(db, 'scan')
                self.assertFalse(saved.get('restartRequired')); self.assertEqual(saved['runId'], before['runId'])
                if legacy:
                    saved['restartRequired'] = True
                    with db: cr.put_state(db, 'scan', saved)
                db.close(); calls = []
                def repaired(url): calls.append(url); return listing([101], total=101, page=2)
                result = cr.collect(temp, fetcher=repaired, sleeper=lambda _: None)
                self.assertEqual(calls, [cr.START + '&page=2']); self.assertEqual(result['rows'], 101)
                db = cr.database(Path(temp) / 'cardrush-retail.sqlite3'); after = cr.read_state(db, 'scan'); db.close()
                self.assertEqual(after['runId'], before['runId']); self.assertEqual(after['pages'], 2)
                self.assertFalse(after.get('restartRequired'))
                self.assertEqual(bool(after.get('legacyParserRestartRecoveredAt')), legacy)

    def test_inconsistent_legacy_checkpoint_is_not_reset_or_requested(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, max_pages=1, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing(range(1, 101), total=101), sleeper=lambda _: None)
            db = cr.database(Path(temp) / 'cardrush-retail.sqlite3'); scan = cr.read_state(db, 'scan'); scan.update(restartRequired=True, nextUrl=cr.START + '&page=3')
            with db: cr.put_state(db, 'scan', scan)
            db.close()
            result = cr.collect(temp, fetcher=lambda _: self.fail('Inconsistent cursor must not request'), sleeper=lambda _: None)
            self.assertEqual(result['status'], 'retained'); self.assertEqual(result['rows'], 100)
            self.assertIn('inconsistent', result['error'])
            db = cr.database(Path(temp) / 'cardrush-retail.sqlite3'); after = cr.read_state(db, 'scan'); db.close()
            self.assertEqual(after, scan)

    def test_full_scope_promotion_archives_seed_and_default_stays_full(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda u: POLICY if u == cr.CONDITION_URL else listing([9002]), sleeper=lambda _: None)
            original = snapshot(temp)['items'][0]; calls = []
            def full(url):
                calls.append(url)
                return all_listing(range(1, 101), total=101, changes={1: {'stock': '在庫なし'}}) if url == cr.ORIGIN + '/product-list' else all_listing([101], total=101, page=2)
            cr.collect(temp, all_products=True, promote_to_full=True, max_pages=1, fetcher=full, sleeper=lambda _: None)
            first = snapshot(temp); old = next(r for r in first['items'] if r['sourceProductId'] == '9002')
            self.assertEqual(first['meta']['scope'], 'allPublicProducts'); self.assertTrue(old['failed'])
            for key in ['saleJpy', 'quantity', 'capturedAt', 'sourceSha256']: self.assertEqual(old[key], original[key])
            self.assertEqual(first['meta']['retainedPreviousItems'], 1)
            archived = json.loads(gzip.decompress((Path(temp) / 'cardrush-in-stock-seed.json.gz').read_bytes()))
            self.assertEqual(archived['items'], [original])
            db = cr.database(Path(temp) / 'cardrush-retail.sqlite3')
            self.assertEqual(db.execute('select count(*) from in_stock_pages_archive').fetchone()[0], 1)
            self.assertEqual(cr.read_state(db, 'previousInStockScan')['scope'], 'inStockPublicDirectory'); db.close()
            cr.collect(temp, fetcher=full, sleeper=lambda _: None)
            self.assertEqual(calls, [cr.ORIGIN + '/product-list', cr.ORIGIN + '/product-list?page=2'])
            final = snapshot(temp); self.assertTrue(final['meta']['complete'])
            self.assertEqual(len({r['sourceProductId'] for r in final['items']}), len(final['items']))
            sold = next(r for r in final['items'] if r['sourceProductId'] == '1')
            self.assertEqual((sold['quantity'], sold['stockStatus']), (0, 'out_of_stock'))
            gone = next(r for r in final['items'] if r['sourceProductId'] == '9002'); self.assertIsNone(gone['quantity'])

    def test_requested_promotion_finishes_stock_cursor_before_full_page_one(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, max_pages=1, fetcher=lambda u: POLICY if u == cr.CONDITION_URL else listing(range(1, 101), total=101), sleeper=lambda _: None)
            calls = []
            def fetch(url):
                calls.append(url)
                return listing([101], total=101, page=2) if 'available=1' in url else all_listing([1])
            cr.collect(temp, all_products=True, promote_to_full=True, max_pages=1, fetcher=fetch, sleeper=lambda _: None)
            self.assertEqual(calls, [cr.START + '&page=2'])
            self.assertEqual(snapshot(temp)['meta']['scope'], 'inStockPublicDirectory')
            cr.collect(temp, max_pages=1, fetcher=fetch, sleeper=lambda _: None)
            self.assertEqual(calls[-1], cr.ORIGIN + '/product-list')
            self.assertEqual(snapshot(temp)['meta']['scope'], 'allPublicProducts')

    def test_scope_change_without_explicit_promotion_does_not_fetch(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda u: POLICY if u == cr.CONDITION_URL else listing([1]), sleeper=lambda _: None)
            result = cr.collect(temp, all_products=True, fetcher=lambda _: self.fail('Unapproved scope transition'), sleeper=lambda _: None)
            self.assertEqual(result['status'], 'retained'); self.assertEqual(result['scope'], 'inStockPublicDirectory')

    def test_streaming_failure_keeps_last_published_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda u: POLICY if u == cr.CONDITION_URL else listing([1, 2]), sleeper=lambda _: None)
            out = Path(temp); target = out / 'cardrush-retail.json.gz'; before = target.read_bytes(); db = cr.database(out / 'cardrush-retail.sqlite3'); real = cr.json_text
            def broken(value):
                if isinstance(value, dict) and value.get('sourceProductId') == '2': raise ValueError('synthetic interrupted serialization')
                return real(value)
            with patch.object(cr, 'json_text', side_effect=broken):
                with self.assertRaises(ValueError): cr.write_snapshot(db, out, 'partial')
            db.close(); self.assertEqual(target.read_bytes(), before)
            self.assertFalse((out / 'cardrush-retail.json.gz.tmp').exists())

    def test_reused_transport_preserves_gzip_bounds_and_final_host_validation(self):
        class Transport:
            last_url = cr.START
            last_headers = {'Content-Encoding': 'gzip'}
            def __call__(self, url): return gzip.compress(listing([1]))
        transport = Transport()
        self.assertEqual(cr.fetch_html(cr.START, transport), listing([1]))
        transport.last_headers = {'Content-Encoding': 'br'}
        with self.assertRaises(ValueError): cr.fetch_html(cr.START, transport)
        transport.last_headers = {'Content-Encoding': 'gzip'}; transport.last_url = 'https://other.example/'
        with self.assertRaises(ValueError): cr.fetch_html(cr.START, transport)
        transport.last_url = cr.START
        with patch.object(cr, 'MAX_BYTES', 30):
            with self.assertRaises(ValueError): cr.fetch_html(cr.START, transport)

    def test_completed_refresh_marks_disappeared_stock_unknown_not_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            cr.collect(temp, fetcher=lambda url: POLICY if url == cr.CONDITION_URL else listing([1, 2]), sleeper=lambda _: None)
            before = next(r for r in snapshot(temp)['items'] if r['sourceProductId'] == '2')
            cr.collect(temp, refresh_hours=0, fetcher=lambda url: listing([1]), sleeper=lambda _: None)
            old = next(r for r in snapshot(temp)['items'] if r['sourceProductId'] == '2')
            self.assertEqual(old['stockStatus'], 'unknown'); self.assertIsNone(old['quantity']); self.assertTrue(old['failed'])
            self.assertEqual(before['capturedAt'], old['capturedAt']); self.assertEqual(before['saleJpy'], old['saleJpy'])

    def test_duplicate_between_pages_prevents_false_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            pages = {cr.CONDITION_URL: POLICY, cr.START: listing(range(1, 101), total=101), cr.START + '&page=2': listing([1], total=101, page=2)}
            result = cr.collect(temp, fetcher=pages.__getitem__, sleeper=lambda _: None)
            self.assertTrue(result['traversalComplete']); self.assertEqual(result['status'], 'partial'); self.assertEqual(result['duplicateProducts'], 1)


if __name__ == '__main__': unittest.main()
