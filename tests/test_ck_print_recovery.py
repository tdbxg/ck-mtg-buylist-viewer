import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import update_site_data as update

ANCHOR = {'scryfallId': 'known', 'scryfallSet': 'slz', 'edition': 'Secret Lair: The Zeta Set'}
ROW = {'scryfallId': '', 'edition': ANCHOR['edition'], 'sku': 'SLZ-0340',
       'name': 'Chrome Mox', 'ckName': 'Chrome Mox', 'variation': '0340', 'foil': False,
       'cashUsd': 260, 'qtyBuying': 5, 'conditions': {'NM': 260}}
CARD = {'id': 'recovered', 'name': 'Chrome Mox', 'lang': 'en', 'set': 'slz',
        'set_name': 'The Zeta Set', 'collector_number': '340', 'finishes': ['nonfoil'],
        'released_at': '2026-09-02', 'image_uris': {'normal': 'https://cards.scryfall.io/exact.jpg'},
        'prices': {'usd': '300'}}


class PrintRecoveryTests(unittest.TestCase):
    def test_recent_sets_are_distinct_and_deterministic_at_date_ties(self):
        rows = [{'scryfallSet': f's{i:02}', 'releasedAt': '2026-12-01'} for i in range(40)]
        rows += [{'scryfallSet': 's39', 'releasedAt': f'2026-11-{i:02}'} for i in range(1, 29)]
        expected = {f's{i:02}' for i in range(10, 40)}
        self.assertEqual(update.recent_codes(rows), expected)
        self.assertEqual(update.recent_codes(list(reversed(rows))), expected)

    def resolve(self, records, row=None, anchor=None):
        row = copy.deepcopy(ROW if row is None else row)
        payload = {'meta': {'generatedAt': 'original'}, 'cards': [copy.deepcopy(anchor or ANCHOR), row]}
        with patch.dict('os.environ', {}, clear=True), patch.object(update, 'scryfall_bulk_cards', return_value=iter(records)):
            update.enrich_market_reference(payload)
        return payload, row

    def test_exact_bulk_identity_repairs_set_image_and_keeps_ck_quote(self):
        payload, row = self.resolve([CARD])
        self.assertEqual(row['scryfallId'], 'recovered')
        self.assertEqual(row['scryfallSet'], 'slz')
        self.assertEqual(row['collectorNumber'], '340')
        self.assertEqual(row['image'], CARD['image_uris']['normal'])
        self.assertEqual(row['cashUsd'], 260)
        self.assertEqual(row['conditions'], ROW['conditions'])
        self.assertEqual(payload['meta']['generatedAt'], 'original')
        self.assertEqual(row['marketUsd'], 300)

    def test_name_number_language_finish_and_series_must_all_match(self):
        for change in ({'name': 'Another Card'}, {'collector_number': '341'}, {'lang': 'ja'},
                       {'set': 'mrd'}, {'finishes': ['foil']}):
            with self.subTest(change=change):
                _, row = self.resolve([{**CARD, **change}])
                self.assertFalse(row['scryfallId'])

    def test_ambiguous_records_or_existing_id_are_not_replaced(self):
        _, row = self.resolve([CARD, {**CARD, 'id': 'different'}])
        self.assertFalse(row['scryfallId'])
        _, row = self.resolve([CARD], {**ROW, 'scryfallId': 'already-known'})
        self.assertEqual(row['scryfallId'], 'already-known')

    def test_sku_without_confirmed_edition_mapping_is_not_identity(self):
        _, row = self.resolve([CARD], anchor={**ANCHOR, 'scryfallSet': 'other'})
        self.assertFalse(row['scryfallId'])

    def test_prior_proven_identity_survives_bulk_outage_without_copying_price(self):
        previous, known = self.resolve([CARD])
        current = {**ROW, 'cashUsd': 200}
        with patch.dict('os.environ', {'CK_SKIP_MARKET_BULK': '1'}):
            update.enrich_market_reference({'cards': [current]}, previous)
        self.assertEqual(current['scryfallId'], known['scryfallId'])
        self.assertEqual(current['cashUsd'], 200)
        changed = {**ROW, 'edition': 'A different printing'}
        update.restore_recovered_prints({'cards': [changed]}, previous)
        self.assertFalse(changed['scryfallId'])

