"""Real SLD treatment pairs through complete-source and cloud market joins."""
import contextlib
import copy
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import test_japan_market_builder as market_fixture
from build_japan_market import build, write
from build_hareruya_opportunities import build_catalog
from hareruya_bulk_prints import build_proofs
from hareruya_sld_star_identity import (build_sld_star_proofs, ck_sld_star_pair_matches,
    hareruya_sld_star_evidence, revalidate_hareruya_sld_star_evidence)

AT = '2026-12-10T04:56:33+00:00'
PRODUCTS = ('153489', '149643', '110212', '151101')


def examples():
    return json.loads((Path(__file__).parent / 'fixtures/hareruya_sld_star_real.json').read_text())['records']


def example(product):
    return copy.deepcopy(next(r for r in examples() if r['productId'] == product))


class SLDStarIdentityTests(unittest.TestCase):
    def test_all_15_real_pairs_keep_exact_process_and_original_fields(self):
        for ex in examples():
            old, target, row, ck = (ex[k] for k in ('oldOfficial', 'targetOfficial', 'source', 'ck'))
            before = copy.deepcopy(ex)
            proof = build_sld_star_proofs([old, target], 'fixed-official', AT)[old['id']]
            self.assertTrue(ck_sld_star_pair_matches(ck, proof), ex['productId'])
            evidence = hareruya_sld_star_evidence(row, proof)
            self.assertEqual(evidence['scryfallId'], target['id'])
            self.assertTrue(revalidate_hareruya_sld_star_evidence(evidence, proof))
            self.assertEqual(ex, before)

    def test_full_number_group_uniqueness_precedes_all_art_name_finish_filters(self):
        for product in PRODUCTS:
            ex = example(product); old, target = ex['oldOfficial'], ex['targetOfficial']
            for base in (old, target):
                for change in ({'name': 'Another Card'}, {'illustration_id': 'other-art'},
                               {'finishes': ['nonfoil']}, {'digital': True}, {'oversized': True}):
                    self.assertEqual(build_sld_star_proofs([old, target, {**base, **change, 'id': 'rival'}]), {})

    def test_only_three_named_relations_and_required_physical_fields(self):
        for product in PRODUCTS:
            ex = example(product); old, target = ex['oldOfficial'], ex['targetOfficial']
            for field in ('name', 'oracle_id', 'illustration_id', 'frame', 'layout', 'type_line',
                          'border_color', 'full_art', 'textless', 'oversized', 'digital'):
                self.assertEqual(build_sld_star_proofs([{k: v for k, v in old.items() if k != field}, target]), {})
            for change in ({'promo_types': (target.get('promo_types') or []) + ['unknown']},
                           {'frame_effects': (target.get('frame_effects') or []) + ['unknown']},
                           {'finishes': ['foil', 'etched']}, {'digital': True}, {'name': 'Another Card'},
                           {'collector_number': '9999★'}, {'lang': 'ja'}):
                self.assertEqual(build_sld_star_proofs([old, {**target, **change}]), {})

    def test_current_ck_names_numbers_and_explicit_process_cannot_be_erased(self):
        for product in PRODUCTS:
            ex = example(product); old, target, ck, row = (ex[k] for k in ('oldOfficial', 'targetOfficial', 'ck', 'source'))
            proof = build_sld_star_proofs([old, target])[old['id']]
            for change in ({'name': 'Other'}, {'ckName': ''}, {'ckName': 'Other'}, {'sku': ''},
                           {'edition': 'Japanese Secret Lair'}, {'foil': False}, {'collectorNumber': '999'},
                           {'variation': 'Foil'}, {'variation': ck['variation'] + ' - Unknown'}):
                self.assertFalse(ck_sld_star_pair_matches({**ck, **change}, proof))
            direct = {**ck, 'scryfallId': target['id'], 'collectorNumber': target['collector_number']}
            self.assertTrue(ck_sld_star_pair_matches(direct, proof))
            self.assertFalse(ck_sld_star_pair_matches({**direct, 'collectorNumber': old['collector_number']}, proof))
            for change in ({'name': 'Other'}, {'foil': False}, {'language': 'JP'}, {'collectorNumber': '999'},
                           {'variation': row['variation'] + ' Unknown'},
                           {'variation': row['variation'].replace('(プレリリース)', '') + '(999)'}):
                self.assertIsNone(hareruya_sld_star_evidence({**row, **change}, proof))


class SLDStarPipelineTests(unittest.TestCase):
    def fixture(self, product, rival=None, native=False):
        ex = example(product); row, ck = ex['source'], ex['ck']
        official = [ex['oldOfficial'], ex['targetOfficial']]
        if native:
            old_number = row['collectorNumber']
            row['variation'] = row['variation'].replace('(' + old_number + ')', '(' + official[1]['collector_number'] + ')')
            row['collectorNumber'] = official[1]['collector_number']
            ck.update(scryfallId=official[1]['id'], collectorNumber=official[1]['collector_number'])
        if rival: official.append({**official[1], 'id': 'rival', **rival})
        row.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                   saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        hr = {'meta': {'jpyCny': 0.05}, 'items': [row]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'fixed-official-fixture', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail,
                     'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official

    def render(self, data, official):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in data.items(): write(name, value, root)
            path = root / 'official.jsonl.gz'
            with gzip.open(path, 'wt') as stream:
                for card in official: stream.write(json.dumps(card) + '\n')
            with contextlib.redirect_stdout(io.StringIO()): build(root, root / 'out', catalog_path=path)
            def read(name): return json.loads(gzip.decompress((root / 'out' / name).read_bytes()))
            routes = [r for r in read('japan-opportunities.json.gz')['items']
                      if {r['sale']['store'], r['buy']['store']} == {'ck', 'hareruya'}]
            quotes = [q for r in read('japan-market.json.gz')['items'] for q in r['quotes'] if q['store'] == 'hareruya']
            return routes, quotes

    def test_all_real_source_and_market_pairs_preserve_prices_stock_and_time(self):
        for ex in examples():
            product = ex['productId']; data, official = self.fixture(product)
            saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
            self.assertEqual(saved['matchStatus'], 'verified', (product, saved))
            self.assertEqual(saved['scryfallId'], official[1]['id'])
            before = copy.deepcopy((data, official))
            routes, quotes = self.render(data, official)
            self.assertEqual(len(routes), 2, product)
            self.assertTrue(all(q['verified'] for q in quotes))
            forward = next(r for r in routes if r['sale']['store'] == 'ck')
            reverse = next(r for r in routes if r['sale']['store'] == 'hareruya')
            self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20, 3))
            self.assertEqual((forward['buy']['priceJpy'], reverse['sale']['priceJpy']), (8000, 10))
            self.assertEqual(reverse['sale']['quantity'], 2)
            for route in routes:
                self.assertEqual(route['finish'], saved['finish'])
                for quote in (route['sale'], route['buy']): self.assertEqual(quote['capturedAt'], AT)
            self.assertEqual((data, official), before)

    def test_source_full_bulk_keeps_different_name_or_art_same_number_rivals(self):
        for product in PRODUCTS:
            for rival in ({'name': 'Other Card'}, {'illustration_id': 'other-art'}):
                data, _ = self.fixture(product, rival)
                self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'], 'verified')

    def test_explicit_native_star_still_requires_the_complete_physical_pair(self):
        for product in PRODUCTS:
            data, official = self.fixture(product, native=True)
            saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
            self.assertEqual(saved['matchStatus'], 'verified')
            self.assertEqual(saved['hareruyaIdentityRepairEvidence']['sourceNumberStyle'], 'explicitStar')
            routes, quotes = self.render(data, official)
            self.assertEqual(len(routes), 2)
            self.assertTrue(all(q['verified'] for q in quotes))
            for rival in ({'name': 'Other Card'}, {'illustration_id': 'other-art'}):
                data, _ = self.fixture(product, rival=rival, native=True)
                self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'], 'verified')

    def test_star_resolution_does_not_poison_same_number_ordinary_nonfoil_or_foil(self):
        for product in PRODUCTS:
            data, official = self.fixture(product)
            raw = data['hareruya_prices_light.json.gz']; retail = data['hareruya_ck_retail.json.gz']
            special = raw['items'][0]
            for finish in official[0]['finishes']:
                ordinary = copy.deepcopy(special)
                ordinary.update(productId=product + '-' + finish, foil=finish == 'foil')
                import re
                ordinary['variation'] = re.sub(r'【(?:Foil|ギャラクシー・Foil|エッチング・Foil)】',
                                               '【Foil】' if finish == 'foil' else '', ordinary['variation'])
                ck = copy.deepcopy(retail['cards'][0])
                ck.update(sku='ordinary-' + finish, scryfallId=official[0]['id'],
                          collectorNumber=official[0]['collector_number'], foil=finish == 'foil',
                          variation=official[0]['collector_number'] + (' - Foil' if finish == 'foil' else ''))
                hr = {**raw, 'items': [special, ordinary]}; ck_data = {**retail, 'cards': [retail['cards'][0], ck]}
                resolutions, identities = build_proofs(iter(official), hr, AT, 'full-group', AT)
                catalog = build_catalog(hr, ck_data, data['hareruya_ck_fx.json'], identities, {}, AT, resolutions)
                self.assertTrue(all(r['matchStatus'] == 'verified' for r in catalog['items']), catalog['items'])
                actual = next(r for r in catalog['items'] if r['productId'] == ordinary['productId'])
                self.assertEqual((actual['scryfallId'], actual['finish']), (official[0]['id'], finish))

    def test_market_current_proof_required_even_with_forged_generic_finish_or_number(self):
        for product in PRODUCTS:
            for mode in ('missing_proof', 'missing_both_proofs_generic', 'missing_both_proofs_original_number',
                         'wrong_source', 'no_official', 'rival_name', 'rival_art', 'proof_tamper'):
                with self.subTest(product=product, mode=mode):
                    data, official = self.fixture(product)
                    saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    row = data['hareruya_prices_light.json.gz']['items'][0]
                    if mode.startswith('missing'):
                        saved.pop('hareruyaIdentityRepairEvidence')
                        if mode.startswith('missing_both'):
                            saved.pop('ckIdentityRepairEvidence', None); saved.pop('treatmentEvidence', None)
                            saved['finish'] = 'foil'
                            if mode.endswith('original_number'): saved['collectorNumber'] = row['collectorNumber']
                    elif mode == 'wrong_source': row['name'] = 'Other Card'
                    elif mode == 'no_official': official.clear()
                    elif mode.startswith('rival'):
                        official.append({**official[1], 'id': 'other-print',
                                         ('name' if mode == 'rival_name' else 'illustration_id'): 'Other'})
                    elif mode == 'proof_tamper': saved['hareruyaIdentityRepairEvidence']['proof']['targetIdentity']['frame'] = 'wrong'
                    routes, quotes = self.render(data, official)
                    self.assertEqual(routes, [])
                    self.assertFalse(any(q['verified'] for q in quotes))

    def test_newer_ck_conflicting_names_finish_or_number_preserve_original_quote(self):
        for product in PRODUCTS:
            for changes in ({'name': 'Other'}, {'ckName': 'Other'}, {'variation': 'Foil'}, {'collectorNumber': '999'}):
                data, official = self.fixture(product)
                recent = data['hareruya_ck_retail.json.gz']
                recent['meta']['capturedAt'] = '2026-12-10T05:00:00+00:00'
                recent['cards'][0].update(conditions={'nm_price': 22, 'nm_qty': 8}, cashUsd=120, **changes)
                routes, _ = self.render(data, official)
                forward = next(r for r in routes if r['sale']['store'] == 'ck')
                reverse = next(r for r in routes if r['sale']['store'] == 'hareruya')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20, 3))
                self.assertEqual(reverse['buy']['originalPrice'], 100)
                self.assertEqual(forward['sale']['capturedAt'], AT)


if __name__ == '__main__': unittest.main()
