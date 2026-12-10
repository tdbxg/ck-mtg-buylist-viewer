"""Actual category identities with explicit synthetic bidirectional prices.

The independent original DST record comes from the pinned current official
catalog (65e2edb4...), not a set-name label copied out of the saved PLST proof.
"""
import copy
import json
from pathlib import Path
import unittest

import test_japan_market_builder as market_fixture
import test_market_foil_split as render_fixture
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog

AT = '2026-12-10T04:56:33+00:00'
PRODUCTS = ('20113', '21187', '107404', '79833', '101836', '99626')
DST_ORIGINAL = {'id': '741c479b-5e92-4837-9673-9bc72aa11d26', 'name': 'Aether Vial',
                'set': 'dst', 'set_name': 'Darksteel', 'lang': 'en', 'collector_number': '91',
                'finishes': ['nonfoil', 'foil'], 'digital': False, 'oversized': False}


class CategoryMarketIdentityTests(unittest.TestCase):
    render = render_fixture.FoilSplitMarketTests.render

    def fixture(self, product):
        examples = json.loads((Path(__file__).parent / 'fixtures/hareruya_category_real.json').read_text())
        example = copy.deepcopy(next(x for x in examples if x['row']['productId'] == product))
        row, ck, official = example['row'], example['ck'], example['candidates']
        # Prove the CK literal original-set label from an independent record.
        if product == '99626':
            official.append(copy.deepcopy(DST_ORIGINAL))
            ck['variation'] = 'Darksteel'
        for card in official:
            card.pop('categoryOriginalSetName', None)
        row.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available',
                   buyUrl='https://www.hareruyamtg.com/ja/purchase/detail/' + product,
                   sale={'EN': {'NM': 10}}, saleStock={'EN': {'NM': 2}}, retailVerified=True,
                   saleCapturedAt=AT, saleUrl='https://www.hareruyamtg.com/ja/products/detail/' + product)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        hr = {'meta': {'jpyCny': 0.05}, 'items': [row]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'fixed-official-fixture', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified', product)
        self.assertTrue(catalog['items'][0].get('categoryEvidence'), product)
        data = market_fixture.LosslessBuilderTests().fixture()
        data['hareruya_prices_light.json.gz'] = hr
        data['hareruya_opportunity_catalog.json.gz'] = catalog
        data['hareruya_ck_retail.json.gz'] = retail
        data['data.json.gz'] = {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]}
        data['hareruya_ck_fx.json'] = fx
        return data, official

    def routes(self, data, official):
        return [r for r in self.render(data, official)
                if {r['sale']['store'], r['buy']['store']} == {'ck', 'hareruya'}]

    def test_all_categories_reach_both_directions_with_original_quotes_and_evidence(self):
        for product in PRODUCTS:
            with self.subTest(product=product):
                data, official = self.fixture(product)
                before = copy.deepcopy((data, official))
                rows = self.routes(data, official)
                forward = [r for r in rows if r['sale']['store'] == 'ck']
                reverse = [r for r in rows if r['sale']['store'] == 'hareruya']
                self.assertEqual((len(forward), len(reverse)), (1, 1))
                self.assertEqual((forward[0]['sale']['originalPrice'], forward[0]['sale']['quantity']), (20, 3))
                self.assertEqual((forward[0]['buy']['priceJpy'], reverse[0]['sale']['priceJpy']), (8000, 10))
                self.assertEqual(reverse[0]['sale']['quantity'], 2)
                for route in rows:
                    for quote in (route['sale'], route['buy']):
                        self.assertEqual(quote['capturedAt'], AT)
                        self.assertTrue(quote.get('categoryEvidence'))
                self.assertEqual((data, official), before)

    def test_missing_proof_cannot_use_canonical_set_or_title_in_either_direction(self):
        for product in PRODUCTS:
            for mode in ('unchanged_source', 'canonical_set', 'canonical_set_and_title'):
                with self.subTest(product=product, mode=mode):
                    data, official = self.fixture(product)
                    proof = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    raw = data['hareruya_prices_light.json.gz']['items'][0]
                    proof.pop('categoryEvidence')
                    if mode != 'unchanged_source':
                        previous_set = raw['set']
                        raw['set'] = proof['set']
                        if mode == 'canonical_set_and_title':
                            raw['variation'] = raw['variation'].replace('[' + previous_set + ']', '[' + proof['set'] + ']')
                    self.assertEqual(self.routes(data, official), [])

    def test_current_ck_unknown_label_or_wrong_name_is_not_a_saved_proof_authority(self):
        for product in PRODUCTS:
            for changes in ({'variation': 'Unknown Finish'}, {'ckName': 'Another Card'}):
                with self.subTest(product=product, changes=changes):
                    data, official = self.fixture(product)
                    for name in ('data.json.gz', 'hareruya_ck_retail.json.gz'):
                        data[name]['cards'][0].update(changes)
                    self.assertEqual(self.routes(data, official), [])

    def test_current_complete_official_group_must_be_present_and_unique(self):
        for product in PRODUCTS:
            for mode in ('no_official', 'physical_rival'):
                with self.subTest(product=product, mode=mode):
                    data, official = self.fixture(product)
                    if mode == 'no_official':
                        official = []
                    else:
                        sid = data['hareruya_opportunity_catalog.json.gz']['items'][0]['scryfallId']
                        exact = next(c for c in official if c['id'] == sid)
                        official.append({**exact, 'id': 'another-physical-print', 'illustration_id': 'different-art'})
                    self.assertEqual(self.routes(data, official), [])

    def test_plst_saved_set_name_cannot_replace_current_independent_set_metadata(self):
        data, official = self.fixture('99626')
        # The saved category proof still contains Darksteel, but the current
        # archive must independently establish that original set name.
        official = [c for c in official if c['set'] != 'dst']
        self.assertEqual(self.routes(data, official), [])
        data, official = self.fixture('99626')
        official.append({**DST_ORIGINAL, 'id': 'ambiguous-original-set-name', 'set_name': 'Wrong Edition'})
        self.assertEqual(self.routes(data, official), [])


if __name__ == '__main__':
    unittest.main()
