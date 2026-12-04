import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from collect_japan_shops import parse_bigmagic, parse_toretoku, resolve, index_prints
from build_japan_market import opportunity, fresh, newer_ck_quote


class JapanMarketTests(unittest.TestCase):
    def test_bigmagic_expands_explicit_languages_without_losing_print_identity(self):
        data = {'props': {'pageProps': {'typeId': 1, 'storePath': '/akihabara/buyinglist?id=1', 'data': [
            {'id': 1, 'name': '古えの墳墓/Ancient Tomb', 'sub_name': '日・英', 'series': 'ZNE', 'card_number': '', 'buying_price': 18000},
        ]}}}
        page = 'Magic The Gathering Non Foil<script id="__NEXT_DATA__">' + json.dumps(data) + '</script>'
        rows = parse_bigmagic(page)
        self.assertEqual({r['language'] for r in rows}, {'EN', 'JP'})
        self.assertTrue(all(r['name'] == 'Ancient Tomb' and r['foil'] is False for r in rows))
        with self.assertRaises(ValueError): parse_bigmagic(page.replace('Non Foil', 'Foil'))

    def test_newer_ck_quote_requires_same_sku_print_finish_and_newer_time(self):
        row = {'sku': 'SET-1', 'scryfallId': 'one', 'foil': False, 'cashUsd': 1}
        old = {'generatedAt': '2026-12-03T09:00:00Z'}
        meta = {'capturedAt': '2026-12-03T14:00:00Z', 'sourceCreatedAtRaw': 'original raw time'}
        updated, at, raw = newer_ck_quote(row, old, {**row, 'cashUsd': 2}, meta)
        self.assertEqual((updated['cashUsd'], at, raw), (2, meta['capturedAt'], meta['sourceCreatedAtRaw']))
        for changes in [{'sku': 'SET-2'}, {'scryfallId': 'two'}, {'foil': True}]:
            self.assertEqual(newer_ck_quote(row, old, {**row, 'cashUsd': 2, **changes}, meta)[0]['cashUsd'], 1)
        self.assertEqual(newer_ck_quote(row, old, {**row, 'cashUsd': 2}, {'capturedAt': '2026-12-02T14:00:00Z'})[0]['cashUsd'], 1)

    def test_toretoku_does_not_guess_unmarked_finish(self):
        page = '<li data-modelnumber="MH3-123" data-language="英語" data-name="Card MH3-123" data-price="1200"><img alt="Card" src="https://example.test/card.jpg"></li>'
        row = parse_toretoku(page)[0]
        index = index_prints([{'id': 'one', 'name': 'Card', 'set': 'mh3', 'lang': 'en', 'collector_number': '123', 'finishes': ['foil', 'nonfoil']}], {})
        self.assertEqual(resolve(row, index)['matchStatus'], 'finishUnspecified')

    def test_same_name_different_print_is_not_merged(self):
        cards = [{'id': str(n), 'name': 'Card', 'set': 'mh3', 'lang': 'en', 'collector_number': str(n), 'finishes': ['nonfoil']} for n in (1, 2)]
        row = {'rawSet': 'MH3', 'name': 'Card', 'foil': False, 'language': 'EN'}
        self.assertEqual(resolve(row, index_prints(cards, {}))['matchStatus'], 'ambiguousPrint')
        self.assertEqual(resolve({**row, 'collectorNumber': '002'}, index_prints(cards, {}))['scryfallId'], '2')

    def test_prices_never_cross_languages_conditions_or_finishes(self):
        at = '2026-12-04T00:00:00+00:00'; card = {'key': 'test', 'productType': 'card'}
        sale = {'store': 'ck', 'productType': 'card', 'verified': True, 'priceJpy': 100, 'language': 'EN', 'finish': 'nonfoil', 'scryfallId': 'one', 'condition': 'NM', 'capturedAt': at, 'quantity': 1}
        buy = {**sale, 'store': 'bigmagic', 'priceJpy': 200, 'quantity': None}
        self.assertEqual(opportunity(card, sale, buy, at, True)['grossJpy'], 100)
        for changed in [{'language': 'JP'}, {'finish': 'foil'}, {'scryfallId': 'two'}, {'verified': False}, {'store': 'ck'}, {'condition': 'PLD'}, {'condition': 'unknown'}, {'productType': 'sealed'}, {'finish': 'unknown'}]:
            self.assertIsNone(opportunity(card, sale, {**buy, **changed}, at, True))
        self.assertIsNone(opportunity(card, {**sale, 'condition': 'EX'}, buy, at, True))

    def test_old_pdf_downloaded_today_is_not_a_recent_quote(self):
        at = '2026-12-04T00:00:00+00:00'; card = {'key': 'test', 'productType': 'card'}
        sale = {'store': 'ck', 'productType': 'card', 'verified': True, 'priceJpy': 100, 'language': 'EN', 'finish': 'nonfoil', 'scryfallId': 'one', 'condition': 'NM', 'capturedAt': at, 'quantity': 1}
        buy = {**sale, 'store': 'dorasuta_otaroad_mtg', 'priceJpy': 200, 'quantity': None,
               'sourceDocumentDate': '2026-11-13'}
        result = opportunity(card, sale, buy, at, True)
        self.assertEqual(result['status'], 'review')
        self.assertIn('回收价需重新核价', result['reasons'])
        self.assertEqual(opportunity(card, sale, {**buy, 'sourceDocumentDate': '2026-12-04'}, at, True)['status'], 'recentInStock')

    def test_stale_or_out_of_stock_is_review_only(self):
        at = '2026-12-04T00:00:00+00:00'; card = {'key': 'test', 'productType': 'card'}
        sale = {'store': 'ck', 'productType': 'card', 'verified': True, 'priceJpy': 100, 'language': 'EN', 'finish': 'nonfoil', 'scryfallId': 'one', 'condition': 'NM', 'capturedAt': '2026-12-03T00:00:00+00:00', 'quantity': 0}
        buy = {**sale, 'store': 'bigmagic', 'priceJpy': 200, 'quantity': None, 'capturedAt': at}
        result = opportunity(card, sale, buy, at, True)
        self.assertEqual(result['status'], 'review')
        self.assertIn('当前缺货', result['reasons'])
        self.assertFalse(fresh('2026-12-04 00:00:00', at))
        self.assertFalse(fresh('2099-01-01T00:00:00Z', at))
