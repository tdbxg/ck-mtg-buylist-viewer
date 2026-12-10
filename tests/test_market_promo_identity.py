"""Promo source labels survive the actual cloud join, with no ordinary alias."""
import copy
import unittest

import test_market_foil_split as foil_fixtures
import test_japan_market_builder as market_fixtures
import test_hareruya_promo_identity as promo_fixtures
from hareruya_promo_identity import promo_pair_evidence


class PromoMarketTests(unittest.TestCase):
    render = foil_fixtures.FoilSplitMarketTests.render

    def fixture(self, kind='prerelease', foil=True):
        example = promo_fixtures.PromoIdentityTests(); example.setUp()
        data = market_fixtures.LosslessBuilderTests().fixture()
        row, ck, exact = copy.deepcopy((example.row, example.ck, example.exact))
        if kind == 'promopack':
            row['variation'] = row['variation'].replace('■プレリリース■', '■プロモスタンプ付■')
            exact.update(collector_number='42p', finishes=['foil', 'nonfoil'], promo_types=['promopack', 'stamped'])
            ck.update(collectorNumber='42p', variation='Promo Pack', edition='Promo Pack')
        row['foil'] = ck['foil'] = foil
        if not foil: row['variation'] = row['variation'].replace('【Foil】', '')
        row.update(buy={'EN': 8000}, buyCapturedAt='2026-12-04T00:00:00Z',
                   buyUrl='https://www.hareruyamtg.com/ja/purchase/detail/' + row['productId'])
        ck['conditions'] = {'nm_price': 20, 'nm_qty': 1}
        recent = {**ck, 'conditions': {'nm_price': 22, 'nm_qty': 3}}
        evidence = promo_pair_evidence(row, ck, exact)
        self.assertIsNotNone(evidence)
        data['hareruya_prices_light.json.gz']['items'] = [row]
        data['hareruya_opportunity_catalog.json.gz']['items'] = [{
            'productId': row['productId'], 'name': row['name'], 'language': 'EN',
            'set': exact['set'], 'collectorNumber': exact['collector_number'],
            'scryfallId': exact['id'], 'finish': 'foil' if foil else 'nonfoil',
            'matchStatus': 'verified', 'promoEvidence': evidence}]
        data['data.json.gz']['cards'] = [ck]
        data['hareruya_ck_retail.json.gz'] = {
            'meta': {'capturedAt': '2026-12-04T01:00:00Z', 'sourceCreatedAtRaw': 'Original CK timestamp'},
            'cards': [recent]}
        return data, [exact]

    def routes(self, data, official):
        return [r for r in self.render(data, official)
                if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']

    def test_promos_keep_actual_foil_source_labels_prices_and_stock(self):
        for kind, foil in [('prerelease', True), ('promopack', True), ('promopack', False)]:
            with self.subTest(kind=kind, foil=foil):
                data, official = self.fixture(kind, foil)
                original = copy.deepcopy(data)
                rows = self.routes(data, official)
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual((row['set'], row['finish']), ('pdsk', 'foil' if foil else 'nonfoil'))
                self.assertEqual((row['sale']['originalPrice'], row['sale']['quantity']), (22, 3))
                self.assertEqual(row['sale']['capturedAt'], '2026-12-04T01:00:00Z')
                self.assertEqual(row['buy']['capturedAt'], '2026-12-04T00:00:00Z')
                for side in ('sale', 'buy'):
                    self.assertEqual(row[side]['promoEvidence']['promoType'], kind)
                    self.assertEqual(row[side]['promoEvidence']['hareruya']['set'], 'DSK')
                self.assertEqual(data, original)

    def test_current_source_official_print_and_ck_must_all_still_match_saved_proof(self):
        for mode in ('title', 'number', 'language', 'source_name', 'ordinary_ck', 'ck_other_promo',
                     'ck_wrong_number', 'official_other_promo', 'official_missing', 'tampered_proof',
                     'missing_proof', 'missing_proof_and_marker', 'official_rival'):
            with self.subTest(mode=mode):
                data, official = self.fixture()
                raw = data['hareruya_prices_light.json.gz']['items'][0]
                ck = data['data.json.gz']['cards'][0]
                if mode == 'title': raw['variation'] = raw['variation'].replace('■プレリリース■', '')
                elif mode == 'number': raw['collectorNumber'] = '43'
                elif mode == 'language': raw.update(language='JP', buy={'JP': 8000})
                elif mode == 'source_name': raw['name'] = 'Different card'
                elif mode == 'ordinary_ck': ck.update(scryfallId='ordinary', scryfallSet='dsk', collectorNumber='42')
                elif mode == 'ck_other_promo': ck['variation'] = 'Promo Pack'
                elif mode == 'ck_wrong_number': ck['collectorNumber'] = '42p'
                elif mode == 'official_other_promo': official[0]['promo_types'] = ['promopack', 'stamped']
                elif mode == 'official_missing': official.clear()
                elif mode == 'official_rival': official.append({**official[0], 'id': 'another-official-print'})
                elif mode == 'tampered_proof':
                    data['hareruya_opportunity_catalog.json.gz']['items'][0]['promoEvidence']['ck']['variation'] = 'Foil'
                elif mode in ('missing_proof', 'missing_proof_and_marker'):
                    data['hareruya_opportunity_catalog.json.gz']['items'][0].pop('promoEvidence')
                    if mode == 'missing_proof_and_marker': raw['variation'] = raw['variation'].replace('■プレリリース■', '')
                self.assertEqual(self.routes(data, official), [])

    def test_legacy_double_faced_proof_is_rechecked_with_full_current_official_names(self):
        data, official = self.fixture()
        raw = data['hareruya_prices_light.json.gz']['items'][0]
        original_name = raw['name']
        full_name = original_name + ' // Other Side'
        official[0].update(name=full_name, card_faces=[{'name':original_name}, {'name':'Other Side'}])
        raw.update(name=full_name, variation=raw['variation'].replace(original_name, full_name))
        for name in ('data.json.gz', 'hareruya_ck_retail.json.gz'):
            data[name]['cards'][0].update(name=full_name, ckName=original_name)
        proof = promo_pair_evidence(raw, data['data.json.gz']['cards'][0], official[0])
        self.assertIsNotNone(proof)
        for field in ('card_faces', 'printed_name', 'flavor_name', 'layout', 'type_line',
                      'attraction_lights', 'secretLairAliasEvidence'):
            proof['official'].pop(field, None)
        data['hareruya_opportunity_catalog.json.gz']['items'][0].update(name=full_name, promoEvidence=proof)
        rows = self.routes(data, official)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['sale']['originalPrice'], rows[0]['sale']['quantity']), (22, 3))
        for side in ('sale','buy'):
            self.assertEqual(rows[0][side]['promoEvidence']['official']['card_faces'], official[0]['card_faces'])
        self.assertEqual(self.routes(data, []), [])
