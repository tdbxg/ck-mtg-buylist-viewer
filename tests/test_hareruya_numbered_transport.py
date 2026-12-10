"""Real LCC capture → trim_item → same-snapshot restoration → cloud market."""
import copy
import gzip
import json
import unittest
from pathlib import Path

import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture
from build_hareruya_frontend_payload import trim_item

with gzip.open(Path(__file__).parent / 'fixtures/hareruya_lcc_transport_real.json.gz', 'rt') as stream:
    REAL = json.load(stream)


class NumberedTransportTests(unittest.TestCase):
    render = pipeline_fixture.SLDStarPipelineTests.render

    def fixture(self, trimmed=True, title_retained=False):
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices.json.gz': copy.deepcopy(REAL['raw']),
                     'hareruya_prices_light.json.gz': copy.deepcopy(REAL['light'] if trimmed else REAL['raw']),
                     'hareruya_opportunity_catalog.json.gz': copy.deepcopy(REAL['catalog']),
                     'data.json.gz': copy.deepcopy(REAL['ck']), 'hareruya_ck_fx.json': copy.deepcopy(REAL['fx'])})
        data.pop('hareruya_ck_retail.json.gz', None)
        if title_retained:
            by_id = {r['productId']: r for r in REAL['raw']['items']}
            for row in data['hareruya_prices_light.json.gz']['items']:
                row['variation'] = by_id[row['productId']]['variation']
        return data

    def test_real_forty_trimmed_rows_preserve_verified_quotes_and_economics(self):
        self.assertEqual(len(REAL['raw']['items']), 40)
        self.assertEqual({r['productId']: trim_item(r) for r in REAL['raw']['items']},
                         {r['productId']: r for r in REAL['light']['items']})
        expected_routes, expected_quotes = self.render(self.fixture(trimmed=False), REAL['official'])
        data = self.fixture()
        before = copy.deepcopy(data)
        routes, quotes = self.render(data, REAL['official'])
        self.assertEqual(data, before)
        self.assertEqual(quotes, expected_quotes)
        self.assertEqual(routes, expected_routes)
        self.assertEqual(len(quotes), 40)
        self.assertTrue(all(q['verified'] and q.get('numberedProductEvidence') for q in quotes))
        raw = {r['productId']: r for r in REAL['raw']['items']}
        for quote in quotes:
            source = raw[quote['sourceProductId']]
            self.assertEqual(quote['originalPrice'], source['buy']['EN'])
            self.assertEqual(quote['capturedAt'], source['buyCapturedAt'])

    def test_retained_title_without_directory_evidence_is_also_restored(self):
        self.assertEqual(self.render(self.fixture(title_retained=True), REAL['official']),
                         self.render(self.fixture(trimmed=False), REAL['official']))

    def test_current_snapshot_conflicts_and_existing_bad_evidence_cannot_be_overwritten(self):
        cases = (
            ('buy', {'EN': 999999}), ('saleStock', {'EN': {'NM': 999}}),
            ('buyCapturedAt', '2000-01-01T00:00:00Z'), ('name', 'Different'),
            ('collectorNumber', '999'), ('set', 'OTHER'), ('foil', None),
            ('variation', 'Different title'),
        )
        for field, value in cases:
            with self.subTest(field=field):
                data = self.fixture()
                data['hareruya_prices_light.json.gz']['items'][0][field] = value
                with self.assertRaisesRegex(ValueError, 'Numbered-product source/runtime mismatch'):
                    self.render(data, REAL['official'])
        data = self.fixture()
        data['hareruya_prices_light.json.gz']['items'][0]['identityEvidence'] = {'kind': 'conflicting'}
        with self.assertRaisesRegex(ValueError, 'Numbered-product source/runtime mismatch'):
            self.render(data, REAL['official'])
        data = self.fixture()
        data['hareruya_prices.json.gz']['meta']['generatedAt'] = '2000-01-01T00:00:00Z'
        with self.assertRaisesRegex(ValueError, 'does not match compact snapshot time'):
            self.render(data, REAL['official'])
        data = self.fixture()
        data['hareruya_prices.json.gz']['items'].append(copy.deepcopy(data['hareruya_prices.json.gz']['items'][0]))
        with self.assertRaisesRegex(ValueError, 'Numbered-product source/runtime mismatch'):
            self.render(data, REAL['official'])


if __name__ == '__main__':
    unittest.main()
