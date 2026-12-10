"""Transport retains contradictory API rows; it never proves their identities."""
import copy
import unittest

import test_hareruya_numbered_product_identity as fixture_module
from test_hareruya_numbered_product_identity import FIXTURE, AT, build_proofs, build_catalog
from build_hareruya_opportunities import compact_retail, hareruya_identity


def api_snapshot(cards):
    return {
        'meta': {'base_url': 'https://www.cardkingdom.com', 'created_at': AT},
        'data': [{
            'sku': card['sku'], 'scryfall_id': card['scryfallId'],
            'name': card['ckName'], 'edition': card['edition'], 'variation': card['variation'],
            'is_foil': card['foil'], 'condition_values': copy.deepcopy(card['conditions']),
            'price_buy': card['cashUsd'], 'qty_buying': card['qtyBuying'],
            'url': '/mtg/test/' + card['sku'],
        } for card in cards],
    }


class NumberedCompactTests(unittest.TestCase):
    fixture = fixture_module.NumberedProductPipeline.fixture
    render = fixture_module.NumberedProductPipeline.render

    def compact(self, data, official):
        hr = data['hareruya_prices_light.json.gz']
        resolutions, identities = build_proofs(iter(official), hr, AT, 'complete-current-products', AT)
        requested = {hareruya_identity(row, resolutions, AT)[0] for row in hr['items']}
        cards = data['data.json.gz']['cards']
        raw = api_snapshot(cards)
        metadata = {'cards': copy.deepcopy(cards)}
        before = copy.deepcopy((raw, metadata))
        compact = compact_retail(raw, metadata, requested, AT, identities)
        self.assertEqual((raw, metadata), before)
        return compact, resolutions, identities

    def test_all_sixty_two_real_api_shapes_preserve_economics_and_identity(self):
        for family in ('lcc', 'fdn'):
            for index in range(len(FIXTURE[family])):
                with self.subTest(family=family, index=index):
                    data, official = self.fixture(family, index)
                    compact, resolutions, identities = self.compact(data, official)
                    original = data['data.json.gz']['cards'][0]
                    self.assertEqual(len(compact['cards']), 1)
                    for field in ('sku', 'scryfallId', 'scryfallSet', 'collectorNumber', 'foil',
                                  'name', 'ckName', 'edition', 'variation', 'conditions', 'cashUsd', 'qtyBuying'):
                        self.assertEqual(compact['cards'][0][field], original[field], field)
                    catalog = build_catalog(data['hareruya_prices_light.json.gz'], compact,
                        data['hareruya_ck_fx.json'], identities, {}, AT, resolutions)
                    self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')

    def test_same_sid_wrong_original_set_or_number_survives_and_blocks_both_directions(self):
        for family in ('lcc', 'fdn'):
            for changes in ({'scryfallSet': 'wrong'}, {'collectorNumber': '999'},
                            {'scryfallSet': 'wrong', 'collectorNumber': '999'},
                            {'scryfallId': 'wrong-sid', 'variation': 'Unknown'}):
                with self.subTest(family=family, changes=changes):
                    data, official = self.fixture(family)
                    rival = {**copy.deepcopy(data['data.json.gz']['cards'][0]),
                             'sku': 'contradictory-api-sku', **changes}
                    data['data.json.gz']['cards'].append(rival)
                    compact, resolutions, identities = self.compact(data, official)
                    self.assertEqual({r['sku'] for r in compact['cards']},
                                     {r['sku'] for r in data['data.json.gz']['cards']})
                    catalog = build_catalog(data['hareruya_prices_light.json.gz'], compact,
                        data['hareruya_ck_fx.json'], identities, {}, AT, resolutions)
                    self.assertNotEqual(catalog['items'][0]['matchStatus'], 'verified')
                    # Even when given an older valid source catalog, the current
                    # transported CK conflict must exclude both market directions.
                    data['hareruya_ck_retail.json.gz'] = copy.deepcopy(compact)
                    data['data.json.gz']['cards'] = copy.deepcopy(compact['cards'])
                    routes, _ = self.render(data, official)
                    self.assertEqual(routes, [])


if __name__ == '__main__':
    unittest.main()
