"""Numeric nonfoil siblings must not hit a foil-only resolution cache entry."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
from hareruya_sld_product_identity import sld_exact_resolution_key
import test_japan_market_builder as market_fixture
import test_market_foil_split as render_fixture

FIXTURE = json.loads((ROOT / 'tests/fixtures/hareruya_sld_nonfoil_siblings.json').read_text())
AT = FIXTURE['at']
FX = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}


class NonfoilSiblingTests(unittest.TestCase):
    render = render_fixture.FoilSplitMarketTests.render

    def catalog(self, group):
        hr = {'meta': {'jpyCny': 0.05}, 'items': group['source']}
        retail = {'meta': {'capturedAt': FIXTURE['ckGeneratedAt']}, 'cards': group['ck']}
        resolutions, identities = build_proofs(iter(group['officialGroup']), hr, AT, 'official-current', AT)
        return build_catalog(hr, retail, FX, identities, {}, AT, resolutions)

    def test_real_six_products_keep_original_skus_prices_and_times(self):
        for group in FIXTURE['groups']:
            before = copy.deepcopy(group)
            rows = self.catalog(group)['items']
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual(row['matchStatus'], 'verified', row['productId'])
                source = next(r for r in group['source'] if r['productId'] == row['productId'])
                ck = next(r for r in group['ck'] if r['foil'] is source['foil'])
                self.assertEqual(row['ckSku'], ck['sku'])
                self.assertEqual(row['scryfallId'], ck['scryfallId'])
                self.assertEqual(row['hareruyaBuyJpy'], source['buy']['EN'])
                self.assertEqual(row['hareruyaCapturedAt'], source['buyCapturedAt'])
                self.assertEqual(row['ckRetailUsd'], float(ck['conditions']['nm_price']))
                self.assertEqual(row['ckNmQty'], ck['conditions']['nm_qty'])
                self.assertEqual(row['ckCapturedAt'], FIXTURE['ckGeneratedAt'])
                self.assertEqual(bool(row.get('sldExactEvidence')), source['foil'])
            self.assertEqual(group, before)

    def test_resolution_keys_separate_explicit_finish_dimensions(self):
        for group in FIXTURE['groups']:
            self.assertNotEqual(sld_exact_resolution_key(group['source'][0]), sld_exact_resolution_key(group['source'][1]))

    def test_unknown_foil_competitors_and_contradictory_nonfoil_source_still_reject(self):
        for group in FIXTURE['groups']:
            for mode in ('ckunknownfoil', 'ckrival', 'sourceboolean', 'sourcetitle'):
                changed = copy.deepcopy(group)
                if mode == 'ckunknownfoil':
                    next(c for c in changed['ck'] if c['foil'])['variation'] += ' - Cosmic'
                elif mode == 'ckrival':
                    c = next(c for c in changed['ck'] if c['foil'])
                    changed['ck'].append({**c, 'sku': 'unknown-competitor', 'scryfallSet': 'other'})
                else:
                    r = next(r for r in changed['source'] if not r['foil'])
                    if mode == 'sourceboolean': r['foil'] = True
                    else: r['variation'] += ' Cosmic'
                rows = {r['productId']: r for r in self.catalog(changed)['items']}
                target = group['foilProductId'] if mode.startswith('ck') else group['plainProductId']
                self.assertNotEqual(rows[target]['matchStatus'], 'verified', mode)

    def test_both_directions_both_finishes_in_the_same_market(self):
        for original in FIXTURE['groups']:
            group = copy.deepcopy(original)
            for r in group['source']:
                r.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available',
                         sale={'EN': {'NM': 10}}, saleStock={'EN': {'NM': 2}},
                         retailVerified=True, saleCapturedAt=AT)
            for ck in group['ck']:
                ck.update(conditions={'nm_price': 20, 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
            catalog = self.catalog(group)
            data = market_fixture.LosslessBuilderTests().fixture()
            data.update({'hareruya_prices_light.json.gz': {'meta': {'jpyCny': 0.05}, 'items': group['source']},
                         'hareruya_opportunity_catalog.json.gz': catalog,
                         'data.json.gz': {'meta': {'generatedAt': FIXTURE['ckGeneratedAt']}, 'cards': group['ck']},
                         'hareruya_ck_retail.json.gz': {'meta': {'capturedAt': FIXTURE['ckGeneratedAt']}, 'cards': group['ck']},
                         'hareruya_ck_fx.json': FX})
            routes = [r for r in self.render(data, group['officialGroup']) if {r['sale']['store'], r['buy']['store']} == {'ck','hareruya'}]
            self.assertEqual(len(routes), 4)
            for route in routes:
                ck = route['sale'] if route['sale']['store'] == 'ck' else route['buy']
                hr = route['buy'] if route['buy']['store'] == 'hareruya' else route['sale']
                source = next(r for r in group['source'] if r['productId'] == hr['sourceProductId'])
                expected = next(c for c in group['ck'] if c['foil'] is source['foil'])
                self.assertEqual(ck['sourceProductId'], expected['sku'])
                self.assertEqual(route['finish'], 'foil' if source['foil'] else 'nonfoil')


if __name__ == '__main__':
    unittest.main()
