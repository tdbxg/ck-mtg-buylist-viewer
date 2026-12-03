import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import refresh_hareruya_retail as retail

AT = '2026-12-03T16:00:00+00:00'
PAGE = '''<h2 class="goods_name_">【Foil】《甲/Example》[10ED] 緑R</h2>
<div id="priceTable-EN"><div class="row"><div>NM</div><div>￥1,200</div><div>0</div></div></div>
<div id="priceTable-JP"><div class="row"><div>NM</div><div>￥1,000</div><div>3</div></div></div>'''


def row(pid='3', lang='EN', **extra):
    return dict(productId=pid, language=lang, name='Example', set='10ED', foil=True,
                buy={lang:700}, buyCapturedAt='2026-11-20T00:00:00Z', **extra)


class RetailRotationTests(unittest.TestCase):
    def test_all_catalog_rows_are_eligible_without_ck_match_or_buy_refresh(self):
        rows = [row('3'), row('3', 'JP'), row('4', sale={'EN': {'NM': 50}}, saleCapturedAt='2026-12-03T15:00:00Z')]
        self.assertEqual([p for p, _ in retail.select_products(rows, AT, 10)], ['3'])

    def test_missing_prices_precede_stale_and_recent_failure_does_not_starve_queue(self):
        rows = [row('4', sale={'EN': {'NM': 50}}, saleCapturedAt='2026-11-01T00:00:00Z'),
                row('3'), row('2', lastRetailAttemptAt='2026-12-03T15:00:00Z', saleCaptureError='missing table')]
        self.assertEqual([p for p, _ in retail.select_products(rows, AT, 10)], ['3', '4'])

    def test_one_page_populates_each_language_without_refreshing_buy_time(self):
        before = [row(), row(lang='JP')]
        updated = retail.apply_page(before, PAGE, AT, 'https://www.hareruyamtg.com/ja/products/detail/3')
        self.assertEqual([r['sale'][r['language']]['NM'] for r in updated], [1200, 1000])
        self.assertEqual([r['saleStock'][r['language']]['NM'] for r in updated], [0, 3])
        self.assertEqual([r['buyCapturedAt'] for r in updated], [r['buyCapturedAt'] for r in before])
        self.assertEqual([r['buy'] for r in updated], [r['buy'] for r in before])
        self.assertTrue(all(r['retailVerified'] for r in updated))
        self.assertEqual(len(updated[0]['saleIdentityEvidence']['pageSha256']), 64)
        self.assertNotIn('sale', before[0])

    def test_wrong_print_retains_previous_price_and_time(self):
        old = row(sale={'EN': {'NM': 99}}, saleCapturedAt='2026-11-01T00:00:00Z')
        updated = retail.apply_page([old], PAGE.replace('[10ED]', '[9ED]'), AT, 'https://www.hareruyamtg.com/ja/products/detail/3')[0]
        self.assertEqual(updated['sale'], old['sale'])
        self.assertEqual(updated['saleCapturedAt'], old['saleCapturedAt'])
        self.assertFalse(updated.get('retailVerified', False))
        self.assertIn('differs', updated['saleCaptureError'])

    def test_missing_english_table_cannot_take_japanese_price(self):
        page = PAGE.replace('priceTable-EN', 'unrelated-table')
        updated = retail.apply_page([row()], page, AT, 'https://www.hareruyamtg.com/ja/products/detail/3')[0]
        self.assertFalse(updated.get('sale'))
        self.assertTrue(updated['saleCaptureError'])

    def test_cooldown_honors_all_existing_source_restrictions(self):
        for field in ['retailBlockedUntil', 'sourceBlockedUntil']:
            self.assertTrue(retail.cooldown({'versionValidation': {field:'2026-12-04T00:00:00Z'}}, AT))
        self.assertTrue(retail.cooldown({'retailCapture': {'blockedUntil':'2026-12-04T00:00:00Z'}}, AT))
        self.assertIsNone(retail.cooldown({}, AT))

    def test_block_stops_queue_and_persists_original_quotes(self):
        original = {'meta': {'generatedAt': AT}, 'items': [row(str(i)) for i in range(3, 10)]}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'prices.json'
            with patch.object(retail.legacy, 'OUTPUT', output), \
                 patch.object(retail.legacy, 'load_previous', return_value=original), \
                 patch.object(retail.legacy, 'fetch', side_effect=HTTPError('url', 403, 'Forbidden', {}, None)) as fetch, \
                 patch.object(retail, 'record_refresh'), patch.object(retail.time, 'sleep'):
                retail.refresh(limit=7, workers=1)
            saved = json.loads(output.read_text())
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(saved['meta']['generatedAt'], AT)
        self.assertEqual(saved['meta']['retailCapture']['status'], 'blocked')
        self.assertTrue(saved['meta']['retailCapture']['blockedUntil'])
        self.assertEqual(saved['meta']['versionValidation']['retailBlockedUntil'], saved['meta']['retailCapture']['blockedUntil'])
        self.assertEqual([r['buy'] for r in saved['items']], [r['buy'] for r in original['items']])
