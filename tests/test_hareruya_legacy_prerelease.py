"""Old explicit event titles keep their real N/N★ printing and full group proof."""
import copy
import json
from pathlib import Path
import unittest

import test_hareruya_promo_identity as existing
import test_market_category_identity as category_market
import test_japan_market_builder as market_fixture
from hareruya_promo_identity import (hareruya_promo_descriptor, promo_pair_evidence,
    resolve_hareruya_promo, promo_resolution_key, revalidate_promo_evidence)
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog, number

AT = '2026-12-10T04:56:33+00:00'


def example(product='30577'):
    data = json.loads((Path(__file__).parent / 'fixtures/hareruya_legacy_prerelease.json').read_text())
    return copy.deepcopy(next(x for x in data['records'] if x['productId'] == product))


class LegacyPrereleaseTests(unittest.TestCase):
    def test_real_number_star_and_undatestamped_event_keep_exact_original_identity(self):
        for product in ('30577', '30694', '30609'):
            record = example(product)
            row, ck, exact, group = (record[x] for x in ('source', 'ck', 'official', 'officialCandidates'))
            before = copy.deepcopy(record)
            proof = promo_pair_evidence(row, ck, exact, group)
            self.assertEqual(proof['sourceStyle'], 'legacyUnnumberedPrerelease')
            self.assertFalse(proof['official']['digital'])
            self.assertEqual(proof['official']['collector_number'], exact['collector_number'])
            self.assertTrue(revalidate_promo_evidence(proof, exact, group))
            self.assertIsNone(promo_pair_evidence(row, ck, exact))
            self.assertFalse(revalidate_promo_evidence(proof, exact))
            resolution = {promo_resolution_key(row): {'complete': True, 'checkedAt': AT, 'cards': group}}
            self.assertEqual(resolve_hareruya_promo(row, resolution, AT)[0],
                             (exact['set'], number(exact['collector_number']), 'foil'))
            self.assertEqual(record, before)

    def test_explicit_old_event_grammar_cannot_infer_other_languages_or_promos(self):
        record = example(); row, ck, exact, group = (record[x] for x in ('source', 'ck', 'official', 'officialCandidates'))
        mutations = [dict(language='JP'), dict(foil=False), dict(collectorNumber='75'), dict(set='THS'),
                     dict(name='Another Card')]
        for title in (row['variation'].replace('(プレリリース)', ''),
                      row['variation'].replace('(プレリリース)', '(プレリリース)(プレリリース)'),
                      row['variation'].replace('【Foil】', '【エッチング・Foil】'),
                      row['variation'].replace('【EN】', '【JP】'), row['variation'] + ' Signed',
                      row['variation'] + ' (ファイレクシア語)', row['variation'] + ' (75)',
                      row['variation'].replace('[THS-P]', '[THS-P][THS-P]')):
            mutations.append(dict(variation=title))
        for changes in mutations:
            with self.subTest(changes=changes):
                self.assertIsNone(promo_pair_evidence({**row, **changes}, ck, exact, group))

    def test_full_event_group_counts_dagger_rival_before_supported_number_filter(self):
        record = example('30704'); row, group = record['source'], record['officialCandidates']
        resolution = {promo_resolution_key(row): {'complete': True, 'checkedAt': AT, 'cards': group}}
        self.assertEqual(resolve_hareruya_promo(row, resolution, AT)[1], 'ambiguousPrint')
        ck = {**example()['ck'], 'name': group[0]['name'], 'ckName': group[0]['name'],
              'scryfallId': group[0]['id'], 'scryfallSet': group[0]['set'], 'collectorNumber': '122'}
        self.assertIsNone(promo_pair_evidence(row, ck, group[0], group))
        record = example(); row, ck, exact = record['source'], record['ck'], record['official']
        for changes in ({'collector_number': '75†'}, {'collector_number': '75s'}, {'digital': None},
                        {'promo_types': ['prerelease', 'unknown-treatment']}):
            rival = {**exact, 'id': 'another-physical-event', **changes}
            self.assertIsNone(promo_pair_evidence(row, ck, exact, [exact, rival]))

    def test_no_modern_suffix_digital_or_ck_name_fallback(self):
        record = example(); row, ck, exact = record['source'], record['ck'], record['official']
        for changes in ({'digital': None}, {'digital': True}, {'collector_number': '75s'},
                        {'collector_number': '75p'}, {'collector_number': '75†'},
                        {'lang': 'ja'}, {'oversized': True}, {'finishes': ['nonfoil']}):
            target = {**exact, **changes}
            product = {**ck, 'collectorNumber': target['collector_number']}
            self.assertIsNone(promo_pair_evidence(row, product, target, [target]))
        for changes in ({'ckName': ''}, {'ckName': 'Another Card'}, {'name': 'Another Card'},
                        {'variation': 'Foil'}, {'variation': 'Prerelease Foil - Unknown'},
                        {'collectorNumber': '75s'}, {'scryfallId': 'ordinary'}, {'foil': False}):
            self.assertIsNone(promo_pair_evidence(row, {**ck, **changes}, exact, [exact]))


class LegacyPrereleaseMarketTests(unittest.TestCase):
    render = category_market.CategoryMarketIdentityTests.render
    routes = category_market.CategoryMarketIdentityTests.routes

    def fixture(self, product='30577'):
        ex = example(product); row, ck, official = ex['source'], ex['ck'], ex['officialCandidates']
        row.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                   saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        hr = {'meta': {'jpyCny': 0.05}, 'items': [row]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'fixed-official-fixture', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified', catalog['items'][0])
        self.assertEqual(catalog['items'][0]['promoEvidence']['sourceStyle'], 'legacyUnnumberedPrerelease')
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail,
                     'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official

    def test_actual_source_and_market_both_directions_preserve_quotes(self):
        for product in ('30577', '30694', '30609'):
            data, official = self.fixture(product); before = copy.deepcopy((data, official))
            rows = self.routes(data, official)
            self.assertEqual(len(rows), 2, product)
            forward = next(r for r in rows if r['sale']['store'] == 'ck')
            reverse = next(r for r in rows if r['sale']['store'] == 'hareruya')
            self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity']), (20, 3))
            self.assertEqual((forward['buy']['priceJpy'], reverse['sale']['priceJpy']), (8000, 10))
            for route in rows:
                for quote in (route['sale'], route['buy']):
                    self.assertEqual(quote['capturedAt'], AT)
                    self.assertEqual(quote['promoEvidence']['sourceStyle'], 'legacyUnnumberedPrerelease')
            self.assertEqual((data, official), before)

    def test_current_source_ck_and_complete_official_group_remain_required(self):
        for mode in ('no_proof', 'no_proof_canonical', 'wrong_title', 'wrong_language', 'wrong_name',
                     'ck_name', 'ck_variant', 'no_official', 'rival', 'dagger_rival', 'digital_missing',
                     'digital_true', 'modern_suffix', 'proof_tamper'):
            with self.subTest(mode=mode):
                data, official = self.fixture(); raw = data['hareruya_prices_light.json.gz']['items'][0]
                saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                if mode.startswith('no_proof'):
                    saved.pop('promoEvidence')
                    if mode == 'no_proof_canonical': raw.update(set=official[0]['set'].upper(), collectorNumber=official[0]['collector_number'])
                elif mode == 'wrong_title': raw['variation'] = raw['variation'].replace('(プレリリース)', '')
                elif mode == 'wrong_language': raw['language'] = 'JP'
                elif mode == 'wrong_name': raw['name'] = 'Other Card'
                elif mode.startswith('ck_'):
                    for fname in ('data.json.gz', 'hareruya_ck_retail.json.gz'):
                        data[fname]['cards'][0]['ckName' if mode == 'ck_name' else 'variation'] = 'Other Card'
                elif mode == 'no_official': official.clear()
                elif mode in ('rival', 'dagger_rival'):
                    rival = {**official[0], 'id': 'another-official-event'}
                    if mode == 'dagger_rival': rival['collector_number'] = '75†'
                    official.append(rival)
                elif mode.startswith('digital_'): official[0]['digital'] = None if mode == 'digital_missing' else True
                elif mode == 'modern_suffix': official[0]['collector_number'] = '75s'
                elif mode == 'proof_tamper': saved['promoEvidence']['official']['digital'] = None
                self.assertEqual(self.routes(data, official), [])


if __name__ == '__main__':
    unittest.main()
