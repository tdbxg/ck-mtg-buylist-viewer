import copy
import gzip
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hareruya_numbered_product_identity as subject
from hareruya_promo_identity import (promo_pair_evidence, revalidate_promo_evidence,
    ck_promo_evidence, ck_promo_has_set_suffix, CK_SET_SUFFIX)
from build_hareruya_opportunities import number, build_catalog
from hareruya_bulk_prints import build_proofs
import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture

with gzip.open(Path(__file__).parent / 'fixtures/hareruya_numbered_products.json.gz', 'rt') as stream:
    FIXTURE = json.load(stream)
OFFICIAL = FIXTURE['official']
BY_ID = {c['id']: c for c in OFFICIAL}
AT = '2026-12-10T11:54:58+00:00'


def promo_exact(exact, cards):
    exact = copy.deepcopy(exact)
    exact['hareruyaPromoNumberCandidates'] = {'complete': True, 'cards': [c for c in cards
        if c.get('set') == exact['set'] and number(c.get('collector_number')) == number(exact['collector_number'])]}
    return exact


class NumberedProducts(unittest.TestCase):
    def test_forty_lcc_and_twenty_two_fdn_real_pairs(self):
        self.assertEqual((len(FIXTURE['lcc']), len(FIXTURE['fdn'])), (40, 22))
        for family, cases in ((k, FIXTURE[k]) for k in ('lcc', 'fdn')):
            for case in cases:
                with self.subTest(family=family, pid=case['source']['productId']):
                    source, ck = case['source'], case['ck']; exact = BY_ID[case['officialId']]
                    original = copy.deepcopy((source, ck, exact))
                    if family == 'lcc':
                        proof = subject.numbered_product_pair_evidence(source, ck, exact, OFFICIAL)
                        self.assertIsNotNone(proof)
                        self.assertTrue(subject.revalidate_numbered_product_evidence(proof, exact, OFFICIAL, source, ck))
                        self.assertIsNone(subject.numbered_product_pair_evidence(source, ck, exact))
                    else:
                        current = promo_exact(exact, OFFICIAL)
                        proof = promo_pair_evidence(source, ck, current)
                        self.assertIsNotNone(proof)
                        self.assertEqual(proof['sourceStyle'], CK_SET_SUFFIX)
                        self.assertEqual(proof['ck']['variation'], ck['variation'])
                        self.assertTrue(revalidate_promo_evidence(proof, current))
                        self.assertIsNone(promo_pair_evidence(source, ck, exact))
                        self.assertFalse(revalidate_promo_evidence(proof, exact))
                    self.assertEqual((source, ck, exact), original)

    def test_source_grammar_and_official_product_cannot_be_generalized(self):
        case = FIXTURE['lcc'][0]; source = case['source']; ck = case['ck']; exact = BY_ID[case['officialId']]
        for changes in ({'language': 'JP'}, {'name': 'Other'}, {'collectorNumber': '102'}, {'foil': not source['foil']},
                        {'variation': source['variation'] + ' Unknown'}, {'variation': source['variation'].replace('■ボーダーレス■', '')}):
            self.assertIsNone(subject.numbered_product_pair_evidence({**source, **changes}, ck, exact, OFFICIAL))
        for suffix in ('&language[]=1', '&cardset=999', '&foilFlg[]=0', '&page=2'):
            bad = copy.deepcopy(source); bad['identityEvidence']['listingUrl'] += suffix
            self.assertIsNone(subject.numbered_product_descriptor(bad))
        for field, value in [('promo_types', []), ('border_color', 'black'), ('frame_effects', []),
                             ('digital', None), ('oversized', True), ('finishes', ['etched']), ('set_name', 'Other')]:
            bad = {**exact, field: value}
            self.assertIsNone(subject.numbered_product_pair_evidence(source, ck, bad, [bad]))
        # An ordinary LCC item is not intercepted by this numbered-product rule.
        ordinary = {**source, 'collectorNumber': '1', 'variation': source['variation'].replace('(103)', '(1)')}
        self.assertFalse(subject.numbered_product_source_scope(ordinary))

    def test_complete_number_group_includes_different_names_and_conflicting_duplicate_ids(self):
        for family in ('lcc', 'fdn'):
            case = FIXTURE[family][0]; exact = BY_ID[case['officialId']]
            for changes in ({'id': 'rival', 'name': 'Different Card'}, {'id': 'rival', 'illustration_id': 'other'}, {'oracle_id': 'conflict'}):
                cards = OFFICIAL + [{**exact, **changes}]
                if family == 'lcc':
                    result = subject.numbered_product_pair_evidence(case['source'], case['ck'], exact, cards)
                else:
                    result = promo_pair_evidence(case['source'], case['ck'], promo_exact(exact, cards))
                self.assertIsNone(result)

    def test_current_ck_complete_labels_and_names_are_required(self):
        for family in ('lcc', 'fdn'):
            case = FIXTURE[family][0]; exact = BY_ID[case['officialId']]
            if family == 'fdn': exact = promo_exact(exact, OFFICIAL)
            for field, value in [('name', 'Other'), ('ckName', ''), ('edition', 'Other'),
                                 ('scryfallId', 'other'), ('scryfallSet', 'unknown'), ('collectorNumber', '999'),
                                 ('variation', case['ck']['variation'] + ' Extra'), ('foil', None)]:
                ck = {**case['ck'], field: value}
                proof = subject.numbered_product_pair_evidence(case['source'], ck, exact, OFFICIAL) if family == 'lcc' else promo_pair_evidence(case['source'], ck, exact)
                self.assertIsNone(proof, (family, field))
        case = FIXTURE['fdn'][0]; exact = BY_ID[case['officialId']]
        for value in ('Prerelease Foil - FIN', 'Prerelease Foil - FDN - Other', 'Prerelease Foil FDN'):
            self.assertIsNone(ck_promo_evidence({**case['ck'], 'variation': value}, exact))
        self.assertFalse(ck_promo_has_set_suffix({**case['ck'], 'variation': 'Prerelease Foil - FIN'}, {**exact, 'set': 'pfin'}))

    def test_bare_existing_promo_label_remains_compatible(self):
        for case in FIXTURE['fdn']:
            exact = BY_ID[case['officialId']]
            ck = {**case['ck'], 'variation': case['ck']['variation'].split(' - ')[0]}
            proof = promo_pair_evidence(case['source'], ck, exact)
            self.assertIsNotNone(proof)
            self.assertNotIn('sourceStyle', proof)


class NumberedProductPipeline(unittest.TestCase):
    render = pipeline_fixture.SLDStarPipelineTests.render

    def fixture(self, family='lcc', index=0, rival=None):
        ex = copy.deepcopy(FIXTURE[family][index]); source, ck = ex['source'], ex['ck']
        source.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                      saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        official = copy.deepcopy(OFFICIAL)
        if rival:
            official.append({**BY_ID[ex['officialId']], 'id': 'rival', 'name': 'Different Card'})
        hr = {'meta': {'items': 1, 'generatedAt': AT, 'jpyCny': 0.05}, 'items': [source]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'full-real-product-groups', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail, 'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official

    def test_all_sixty_two_source_identities_and_both_market_directions(self):
        for family in ('lcc', 'fdn'):
            for index in range(len(FIXTURE[family])):
                with self.subTest(family=family, index=index):
                    data, official = self.fixture(family, index)
                    saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    self.assertEqual(saved['matchStatus'], 'verified', saved)
                    routes, quotes = self.render(data, official)
                    self.assertEqual(len(routes), 2)
                    self.assertTrue(all(q['verified'] for q in quotes))
                    field = 'numberedProductEvidence' if family == 'lcc' else 'promoEvidence'
                    self.assertTrue(all(r['sale'].get(field) and r['buy'].get(field) for r in routes))
                    forward = next(r for r in routes if r['sale']['store'] == 'ck')
                    self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity'], forward['sale']['capturedAt']), (20, 3, AT))

    def test_missing_proofs_and_canonical_backfill_do_not_restore_unverified_quotes(self):
        for family in ('lcc', 'fdn'):
            for canonical in (False, True):
                data, official = self.fixture(family)
                saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                saved.pop('numberedProductEvidence' if family == 'lcc' else 'promoEvidence')
                if canonical:
                    source = data['hareruya_prices_light.json.gz']['items'][0]
                    source.update(set=saved['set'], collectorNumber=saved['collectorNumber'])
                if family == 'lcc':
                    with self.assertRaisesRegex(ValueError, 'Numbered-product source/runtime mismatch'):
                        self.render(data, official)
                else:
                    routes, quotes = self.render(data, official)
                    self.assertEqual(routes, [])
                    self.assertFalse(any(q['verified'] for q in quotes))

    def test_bulk_and_cloud_current_complete_number_groups(self):
        for family in ('lcc', 'fdn'):
            data, _ = self.fixture(family, rival=True)
            self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'], 'verified')
            data, official = self.fixture(family)
            exact = BY_ID[FIXTURE[family][0]['officialId']]
            for change in ({'id': 'rival', 'name': 'Different Card'}, {'id': 'rival', 'illustration_id': 'other'}):
                routes, quotes = self.render(data, official + [{**exact, **change}])
                self.assertEqual(routes, [])
                self.assertFalse(any(q['verified'] for q in quotes))

    def test_every_ck_same_sid_or_original_number_rival_still_blocks_both_routes(self):
        for family in ('lcc', 'fdn'):
            for changes in ({'scryfallId': 'other', 'variation': 'Unknown'},
                            {'scryfallSet': 'other', 'collectorNumber': '999'},
                            {'name': 'Other', 'ckName': 'Other'}, {'variation': '999 - Unknown'}):
                with self.subTest(family=family, changes=changes):
                    data, official = self.fixture(family)
                    rival = {**data['data.json.gz']['cards'][0], 'sku': 'conflicting-sku', **changes}
                    data['data.json.gz']['cards'].append(rival)
                    routes, _ = self.render(data, official)
                    self.assertEqual(routes, [])
                    hr = data['hareruya_prices_light.json.gz']; retail = data['hareruya_ck_retail.json.gz']
                    retail['cards'].append(copy.deepcopy(rival))
                    resolutions, identities = build_proofs(iter(official), hr, AT, 'full-groups', AT)
                    catalog = build_catalog(hr, retail, data['hareruya_ck_fx.json'], identities, {}, AT, resolutions)
                    self.assertNotEqual(catalog['items'][0]['matchStatus'], 'verified')

    def test_recent_wrong_ck_identity_cannot_overwrite_prices_or_timestamps(self):
        for family in ('lcc', 'fdn'):
            for field, value in [('name', 'Other'), ('ckName', ''), ('variation', 'Unknown'), ('edition', 'Other')]:
                data, official = self.fixture(family)
                recent = data['hareruya_ck_retail.json.gz']
                recent['meta']['capturedAt'] = '2026-12-10T12:00:00+00:00'
                recent['cards'][0].update(conditions={'nm_price': 22, 'nm_qty': 8}, cashUsd=120, **{field: value})
                routes, _ = self.render(data, official)
                forward = next(r for r in routes if r['sale']['store'] == 'ck')
                reverse = next(r for r in routes if r['sale']['store'] == 'hareruya')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity'], forward['sale']['capturedAt']), (20, 3, AT))
                self.assertEqual(reverse['buy']['originalPrice'], 100)


if __name__ == '__main__':
    unittest.main()
