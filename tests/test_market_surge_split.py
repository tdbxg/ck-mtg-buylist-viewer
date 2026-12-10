import copy
import unittest

import test_hareruya_surge_identity as surge_fixture
import test_market_foil_split as foil_fixture
import test_japan_market_builder as market_fixture
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog, build_feed

AT = '2026-12-04T00:00:00Z'


class SurgeCloudJoinTests(unittest.TestCase):
    render = foil_fixture.FoilSplitMarketTests.render

    def fixture(self):
        example = surge_fixture.SurgeSplitTests(); example.setUp()
        data = market_fixture.LosslessBuilderTests().fixture()
        row, ck = copy.deepcopy((example.row, example.ck))
        row.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available',
                   buyUrl='https://www.hareruyamtg.com/ja/purchase/detail/' + row['productId'],
                   sale={'EN': {'NM': 10}}, saleStock={'EN': {'NM': 2}}, retailVerified=True,
                   saleCapturedAt=AT, saleUrl='https://www.hareruyamtg.com/ja/products/detail/' + row['productId'])
        ck.update(conditions={'nm_price': 20, 'nm_qty': 3}, cashUsd=100, qtyBuying=4,
                  ckUrl='https://www.cardkingdom.com/mtg/warhammer-40000/aberrant-surge-foil')
        official = [example.old, example.target]
        hr = {**data['hareruya_prices_light.json.gz'], 'items': [row]}
        resolutions, identities = build_proofs(official, hr, AT, 'test-complete-bulk', AT)
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(catalog['items'][0]['collectorNumber'], example.target['collector_number'])
        self.assertEqual(catalog['items'][0]['ckRetailUsd'], 20)
        feed = build_feed(hr, retail, fx, identities, {}, AT, resolutions=resolutions)
        self.assertEqual(len(feed['items']), 1)
        stale = copy.deepcopy(hr); stale['items'][0]['buyCapturedAt'] = '2026-12-01T00:00:00Z'
        self.assertEqual(build_feed(stale, retail, fx, identities, {}, AT, resolutions=resolutions)['items'], [])
        data['hareruya_prices_light.json.gz'] = hr
        data['hareruya_opportunity_catalog.json.gz'] = catalog
        data['data.json.gz']['cards'] = [ck]
        data['hareruya_ck_retail.json.gz'] = retail
        return data, official

    def test_both_directions_use_current_surge_print_and_preserve_quotes(self):
        data, official = self.fixture()
        before = copy.deepcopy(data)
        rows = self.render(data, official)
        forward = [r for r in rows if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']
        reverse = [r for r in rows if r['sale']['store'] == 'hareruya' and r['buy']['store'] == 'ck']
        self.assertEqual((len(forward), len(reverse)), (1, 1))
        self.assertEqual(forward[0]['finish'], 'surgefoil')
        self.assertEqual((forward[0]['sale']['originalPrice'], forward[0]['sale']['quantity']), (20, 3))
        self.assertEqual(forward[0]['buy']['capturedAt'], AT)
        self.assertEqual(data, before)

    def test_missing_or_changed_saved_proof_cannot_fall_back_to_generic_special_finish(self):
        for mode in ('missing_proof', 'source_number', 'source_title', 'ordinary_ck', 'rival', 'tampered_art'):
            data, official = self.fixture()
            proof = data['hareruya_opportunity_catalog.json.gz']['items'][0]
            raw = data['hareruya_prices_light.json.gz']['items'][0]
            if mode == 'missing_proof': proof.pop('hareruyaIdentityRepairEvidence')
            elif mode == 'source_number': raw['collectorNumber'] = '87'
            elif mode == 'source_title': raw['variation'] = raw['variation'].replace('サージ・Foil', 'Foil')
            elif mode == 'ordinary_ck': data['data.json.gz']['cards'][0]['variation'] = 'Foil'
            elif mode == 'rival': official.append({**official[0], 'id': 'rival', 'name': 'Different Name'})
            elif mode == 'tampered_art': proof['hareruyaIdentityRepairEvidence']['proof']['targetIdentity']['illustration_id'] = 'other-art'
            rows = self.render(data, official)
            self.assertEqual([r for r in rows if {r['sale']['store'], r['buy']['store']} == {'ck', 'hareruya'}], [], mode)


if __name__ == '__main__':
    unittest.main()
