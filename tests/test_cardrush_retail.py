import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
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


def snapshot(folder):
    import json
    return json.loads(gzip.decompress((Path(folder) / 'cardrush-retail.json.gz').read_bytes()))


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
