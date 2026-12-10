"""Real finish regressions plus isolated positive-price transport checks."""
import copy
import json
from pathlib import Path
import unittest

import test_japan_market_builder as fixtures
import test_market_foil_split as cloud_fixture
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog

AT = '2026-12-10T15:00:00+00:00'
FIXTURES = json.loads((Path(__file__).parent / 'fixtures/hareruya_named_finishes_20261210.json').read_text())['records']


class PendingNamedFinishPipeline(unittest.TestCase):
    render = cloud_fixture.FoilSplitMarketTests.render

    def catalog(self, row, ck, official):
        raw = {'items': [row]}
        resolutions, identities = build_proofs(official, raw, AT, 'complete-test-archive', AT)
        return build_catalog(raw, {'meta': {'capturedAt': AT}, 'cards': ck},
            {'base_code': 'USD', 'sourceAt': AT, 'rates': {'JPY': 160}}, identities, {}, AT, resolutions)

    def fixture(self, saved):
        sample = copy.deepcopy(saved)
        row, ck = sample['raw'], sample['ck']
        official = sample['officialCompleteGroup']
        # Deliberately synthetic prices make every identity exercise the actual
        # spread join. The original recorded price assertions are separate.
        row.update(buy={'EN': 8000}, buyCapturedAt='2026-12-01T00:00:00Z')
        ck.update(conditions={'nm_price': 20, 'nm_qty': 1})
        data = fixtures.LosslessBuilderTests().fixture()
        data['hareruya_prices_light.json.gz']['items'] = [row]
        data['data.json.gz']['cards'] = [ck]
        data['data.json.gz']['meta']['generatedAt'] = '2026-11-30T00:00:00Z'
        data['hareruya_ck_retail.json.gz'] = {'meta': {'capturedAt': '2026-12-02T00:00:00Z'},
            'cards': [{**ck, 'conditions': {'nm_price': 22, 'nm_qty': 3}}]}
        data['hareruya_opportunity_catalog.json.gz'] = self.catalog(row, [ck], official)
        return data, official

    def routes(self, data, official):
        return [r for r in self.render(data, official) if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']

    def test_ten_recorded_prints_keep_real_quote_and_time(self):
        for sample in FIXTURES:
            with self.subTest(finish=sample['treatment']):
                before = copy.deepcopy(sample)
                result = self.catalog(sample['raw'], sample['currentCKClaims'], sample['officialCompleteGroup'])['items'][0]
                self.assertEqual(result['matchStatus'], 'verified')
                self.assertEqual(result['finish'], sample['treatment'])
                self.assertEqual(result['scryfallId'], sample['official']['id'])
                self.assertEqual(result['hareruyaBuyJpy'], sample['raw']['buy']['EN'])
                self.assertEqual(result['hareruyaCapturedAt'], sample['raw']['buyCapturedAt'])
                self.assertEqual(sample, before)

    def test_historical_quotes_survive_cloud_join_with_distinct_treatment(self):
        for sample in FIXTURES:
            with self.subTest(finish=sample['treatment']):
                data, official = self.fixture(sample)
                before = copy.deepcopy(data)
                routes = self.routes(data, official)
                self.assertEqual(len(routes), 1)
                row = routes[0]
                self.assertEqual(row['finish'], sample['treatment'])
                self.assertEqual(row['buy']['capturedAt'], '2026-12-01T00:00:00Z')
                self.assertEqual(row['sale']['capturedAt'], '2026-12-02T00:00:00Z')
                self.assertEqual((row['sale']['originalPrice'], row['sale']['quantity']), (22, 3))
                self.assertEqual(row['status'], 'review')
                self.assertIn('回收价需重新核价', row['reasons'])
                self.assertEqual(data, before)

    def test_complete_official_rival_and_unknown_ck_rival_cannot_form_spread(self):
        for sample in FIXTURES:
            with self.subTest(finish=sample['treatment']):
                data, official = self.fixture(sample)
                rival = {**sample['official'], 'id': 'competing-id', 'name': 'Different physical print'}
                self.assertEqual(self.routes(copy.deepcopy(data), [*official, rival]), [])
                row = data['hareruya_prices_light.json.gz']['items'][0]
                ck = data['data.json.gz']['cards'][0]
                self.assertNotEqual(self.catalog(row, [ck], [*official, rival])['items'][0]['matchStatus'], 'verified')
                rival_ck = {**ck, 'sku': 'unknown-rival', 'variation': ck['variation'] + ' Unknown Process'}
                self.assertNotEqual(self.catalog(row, [ck, rival_ck], official)['items'][0]['matchStatus'], 'verified')
                data['data.json.gz']['cards'].append(rival_ck)
                self.assertEqual(self.routes(data, official), [])


if __name__ == '__main__':
    unittest.main()
