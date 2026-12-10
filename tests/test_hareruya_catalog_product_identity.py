import copy
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hareruya_catalog_product_identity as subject

with gzip.open(Path(__file__).parent / 'fixtures/hareruya_catalog_products.json.gz', 'rt') as stream:
    FIXTURE = json.load(stream)
OFFICIAL = FIXTURE['official']
BY_ID = {c['id']: c for c in OFFICIAL}


class CatalogProducts(unittest.TestCase):
    def case(self, label=None, pid=None):
        case = next(c for c in FIXTURE['cases'] if (pid is None or c['productId'] == pid)
                    and (label is None or c['sourceSet'] == label))
        return copy.deepcopy(case['sourceRow']), copy.deepcopy(case['ckCandidates'][0]), copy.deepcopy(BY_ID[case['officialId']])

    def test_all_178_real_pairs_and_missing_independent_group(self):
        self.assertEqual(len(FIXTURE['cases']), 178)
        for case in FIXTURE['cases']:
            with self.subTest(pid=case['productId']):
                source, ck, exact = self.case(pid=case['productId'])
                proof = subject.catalog_product_pair_evidence(source, ck, exact, OFFICIAL)
                self.assertIsNotNone(proof)
                self.assertTrue(subject.revalidate_catalog_product_evidence(proof, exact, OFFICIAL, source, ck))
                self.assertIsNone(subject.catalog_product_pair_evidence(source, ck, exact))
                self.assertFalse(subject.revalidate_catalog_product_evidence(proof, exact))

    def test_kaalia_uses_arsenal_directory_and_cannot_use_anthology(self):
        source, ck, exact = self.case(pid='22906')
        proof = subject.catalog_product_pair_evidence(source, ck, exact, OFFICIAL)
        self.assertEqual((proof['set'], proof['collectorNumber'], exact['id']),
                         ('cm1', '9', '23ac8d69-dd92-43b2-b42b-a0ca97105f0e'))
        self.assertEqual(proof['scope']['sourceDirectory'], '112')
        self.assertIsNone(subject.catalog_product_pair_evidence(source, {**ck, 'edition': 'Commander Anthology'}, exact, OFFICIAL))
        for bad in ['CMA17', 'CM1', 'cma']:
            self.assertIsNone(subject.catalog_product_descriptor({**source, 'set': bad}))
        source['identityEvidence']['listingUrl'] = source['identityEvidence']['listingUrl'].replace('cardset=112', 'cardset=169')
        self.assertIsNone(subject.catalog_product_descriptor(source))

    def test_explicit_language_title_finish_and_listing_binding(self):
        for label in subject.BINDINGS:
            src, ck, exact = self.case(label)
            for field, value in [('name', 'Other'), ('language', 'JP'), ('foil', not src['foil']),
                                 ('variation', src['variation'] + ' Unknown'), ('collectorNumber', '999')]:
                with self.subTest(label=label, field=field):
                    self.assertIsNone(subject.catalog_product_pair_evidence({**src, field: value}, ck, exact, OFFICIAL))
            for field, value in [('title', 'Other'), ('language', 'JP'), ('kind', 'cached'),
                                 ('url', 'https://www.hareruyamtg.com/ja/purchase/detail/1?lang=EN')]:
                bad = copy.deepcopy(src); bad['identityEvidence'][field] = value
                self.assertIsNone(subject.catalog_product_descriptor(bad))
            for suffix in ('&foilFlg[]=1', '&language[]=1', '&cardset=999', '&page=2', '#bad'):
                bad = copy.deepcopy(src); bad['identityEvidence']['listingUrl'] += suffix
                self.assertIsNone(subject.catalog_product_descriptor(bad))
            bad = copy.deepcopy(src); bad.pop('identityEvidence')
            self.assertIsNone(subject.catalog_product_pair_evidence(bad, ck, exact, OFFICIAL))

    def test_current_ck_identity_and_whole_variation_are_bound(self):
        for label in subject.BINDINGS:
            src, ck, exact = self.case(label)
            for field, value in [('name', 'Other'), ('ckName', ''), ('scryfallId', 'other'),
                                 ('scryfallSet', 'cma'), ('collectorNumber', '999'), ('edition', 'Other'),
                                 ('foil', not ck['foil']), ('variation', ck['variation'] + ' Unknown'), ('variation', None)]:
                with self.subTest(label=label, field=field):
                    self.assertIsNone(subject.catalog_product_pair_evidence(src, {**ck, field: value}, exact, OFFICIAL))

    def test_all_compatible_rivals_count_before_art_validation(self):
        for label in subject.BINDINGS:
            src, ck, exact = self.case(label)
            for field, value in [('digital', None), ('illustration_id', 'other'), ('frame', 'unknown'), ('name', 'Different Name')]:
                rival = {**exact, 'id': 'rival', field: value}
                self.assertIsNone(subject.catalog_product_pair_evidence(src, ck, exact, OFFICIAL + [rival]))
            conflicting = {**exact, 'illustration_id': 'other'}
            self.assertIsNone(subject.catalog_product_pair_evidence(src, ck, exact, OFFICIAL + [conflicting]))

    def test_official_physical_metadata_and_special_treatments_fail_closed(self):
        for label in subject.BINDINGS:
            src, ck, exact = self.case(label)
            for field, value in [('digital', None), ('oversized', True), ('set_name', 'Other'), ('frame', 'unknown'),
                                 ('full_art', True), ('textless', True), ('type_line', None),
                                 ('frame_effects', ['galaxyfoil']), ('finishes', ['etched'])]:
                with self.subTest(label=label, field=field):
                    bad = {**exact, field: value}
                    self.assertIsNone(subject.catalog_product_pair_evidence(src, ck, bad, [bad]))
            bad = copy.deepcopy(src); bad['variation'] = bad['variation'].replace('【Foil】', '【サージ・Foil】') if bad['foil'] else bad['variation'] + '【Foil】'
            bad['identityEvidence']['title'] = bad['variation']
            self.assertIsNone(subject.catalog_product_descriptor(bad))

    def test_puma_prefix_is_kept_and_never_applied_to_other_sets(self):
        src, ck, exact = self.case('UBT')
        proof = subject.catalog_product_pair_evidence(src, ck, exact, OFFICIAL)
        self.assertEqual(proof['collectorNumber'], 'u1')
        self.assertEqual(subject.catalog_product_number('U1', 'puma'), 'u1')
        self.assertEqual(subject.catalog_product_number('U1', 'uma'), '')
        for wrong in ['1', '1★', 'U1a', 'X1']:
            self.assertIsNone(subject.catalog_product_pair_evidence(src, {**ck, 'collectorNumber': wrong}, exact, OFFICIAL))

    def test_ambiguous_unnumbered_basic_land_stays_ambiguous(self):
        src, ck, exact = next(self.case(pid=c['productId']) for c in FIXTURE['cases']
            if c['sourceSet'].startswith('CSP') and c['sourceRow']['name'] == 'Forest')
        self.assertTrue(subject.catalog_product_pair_evidence(src, ck, exact, OFFICIAL))
        src['variation'] = src['variation'].replace('(381)', '')
        src['collectorNumber'] = None; src['identityEvidence']['title'] = src['variation']
        self.assertIsNone(subject.unique_catalog_product_print(src, OFFICIAL))

    def test_unknown_ck_physical_claim_cannot_hide_under_wrong_sid(self):
        src, ck, exact = self.case('UBT')
        index = subject.catalog_product_physical_index(OFFICIAL)
        self.assertEqual(subject.catalog_product_conflicting_claims(ck, index), [])
        bad = {**ck, 'scryfallId': 'wrong'}
        self.assertEqual(subject.catalog_product_conflicting_claims(bad, index), [exact])

    def test_proof_keeps_source_identity_without_modifying_economics(self):
        src, ck, exact = self.case(pid='22906')
        original = copy.deepcopy((src, ck, exact, OFFICIAL))
        proof = subject.catalog_product_pair_evidence(src, ck, exact, OFFICIAL)
        self.assertEqual((src, ck, exact, OFFICIAL), original)
        self.assertNotIn('buyCapturedAt', proof['hareruya'])
        self.assertNotIn('conditions', proof['ck'])
        changed = {**src, 'buy': {'EN': 10000}, 'buyCapturedAt': '2000-01-01T00:00:00Z'}
        self.assertEqual(subject.catalog_product_pair_evidence(changed, ck, exact, OFFICIAL), proof)
        self.assertFalse(subject.revalidate_catalog_product_evidence(proof, exact, OFFICIAL, row={**src, 'name': 'Other'}, card=ck))


from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import build_catalog
from build_japan_market import require_catalog_product_evidence, restore_authoritative_titles
import test_japan_market_builder as market_fixture
import test_hareruya_sld_star_identity as pipeline_fixture

AT = '2026-12-10T11:54:58+00:00'


class CatalogProductPipeline(unittest.TestCase):
    render = pipeline_fixture.SLDStarPipelineTests.render

    def fixture(self, label='CMA', rival=False):
        source, ck, exact = CatalogProducts().case(label)
        source.update(buy={'EN': 8000}, buyCapturedAt=AT, buyStatus='available', sale={'EN': {'NM': 10}},
                      saleStock={'EN': {'NM': 2}}, retailVerified=True, saleCapturedAt=AT)
        ck.update(conditions={'nm_price': '20.00', 'nm_qty': 3}, cashUsd=100, qtyBuying=4)
        official = copy.deepcopy(OFFICIAL)
        if rival:
            official.append({**exact, 'id': 'rival', 'digital': None,
                             **({'name': 'Different Name'} if rival == 'different_name' else {})})
        hr = {'meta': {'items': 1, 'generatedAt': AT, 'jpyCny': 0.05}, 'items': [source]}
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck]}
        resolutions, identities = build_proofs(iter(official), hr, AT, 'complete-real-fixture', AT)
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        data = market_fixture.LosslessBuilderTests().fixture()
        data.update({'hareruya_prices_light.json.gz': hr, 'hareruya_opportunity_catalog.json.gz': catalog,
                     'hareruya_ck_retail.json.gz': retail,
                     'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [copy.deepcopy(ck)]},
                     'hareruya_ck_fx.json': fx})
        return data, official

    def test_every_label_source_and_both_market_directions(self):
        for label in subject.BINDINGS:
            with self.subTest(label=label):
                data, official = self.fixture(label)
                saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                self.assertEqual(saved['matchStatus'], 'verified', saved)
                self.assertEqual(saved['identityMethod'], subject.METHOD)
                routes, quotes = self.render(data, official)
                self.assertEqual(len(routes), 2)
                self.assertTrue(all(q['verified'] for q in quotes))
                for route in routes:
                    self.assertIsNotNone(route['catalogProductEvidence'])
                    self.assertTrue(all(route[side]['catalogProductEvidence'] for side in ('sale', 'buy')))
                forward = next(r for r in routes if r['sale']['store'] == 'ck')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity'], forward['sale']['capturedAt']), (20, 3, AT))
                self.assertEqual((forward['buy']['originalPrice'], forward['buy']['capturedAt']), (8000, AT))

    def test_missing_source_proof_is_publication_failure_even_after_canonical_backfill(self):
        for label in ('CMA', 'UBT', 'CSP構築済み-ICE', 'Ponies: The Galloping'):
            for canonical in (False, True):
                with self.subTest(label=label, canonical=canonical):
                    data, official = self.fixture(label)
                    saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    saved.pop('catalogProductEvidence')
                    if canonical:
                        raw = data['hareruya_prices_light.json.gz']['items'][0]
                        raw.update(set=saved['set'], collectorNumber=saved['collectorNumber'])
                    with self.assertRaisesRegex(ValueError, 'Catalog-product source/runtime mismatch'):
                        self.render(data, official)

    def test_current_ck_official_and_full_group_are_independently_rechecked(self):
        for label in ('CMA', 'UBT', 'GK1-UB', 'Guruランド', 'Ponies: The Galloping'):
            for mode in ('ck_name', 'ck_variation', 'no_official', 'rival', 'rival_name', 'saved_wrong'):
                with self.subTest(label=label, mode=mode):
                    data, official = self.fixture(label)
                    saved = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                    if mode.startswith('ck'):
                        for name in ('data.json.gz', 'hareruya_ck_retail.json.gz'):
                            data[name]['cards'][0]['ckName' if mode == 'ck_name' else 'variation'] = 'Other'
                    elif mode == 'no_official':
                        official.clear()
                    elif mode in ('rival', 'rival_name'):
                        exact = next(c for c in official if c['id'] == saved['scryfallId'])
                        official.append({**exact, 'id': 'rival', 'digital': None, 'illustration_id': 'other',
                                         **({'name': 'Different Name'} if mode == 'rival_name' else {})})
                    else:
                        saved['catalogProductEvidence']['official']['frame'] = 'other'
                    routes, quotes = self.render(data, official)
                    self.assertEqual(routes, [])
                    if not mode.startswith('ck'):
                        self.assertFalse(any(q['verified'] for q in quotes))

    def test_bulk_rival_and_recent_wrong_identity_cannot_supply_new_prices(self):
        for label in ('CMA', 'UBT', 'ウギンの運命'):
            for rival in (True, 'different_name'):
                data, _ = self.fixture(label, rival=rival)
                self.assertNotEqual(data['hareruya_opportunity_catalog.json.gz']['items'][0]['matchStatus'], 'verified')
            for field, value in [('name', 'Other'), ('ckName', ''), ('variation', 'Unknown'), ('collectorNumber', '999')]:
                data, official = self.fixture(label)
                recent = data['hareruya_ck_retail.json.gz']
                recent['meta']['capturedAt'] = '2026-12-10T12:00:00+00:00'
                recent['cards'][0].update(conditions={'nm_price': 22, 'nm_qty': 8}, cashUsd=120, **{field: value})
                routes, _ = self.render(data, official)
                forward = next(r for r in routes if r['sale']['store'] == 'ck')
                reverse = next(r for r in routes if r['sale']['store'] == 'hareruya')
                self.assertEqual((forward['sale']['originalPrice'], forward['sale']['quantity'], forward['sale']['capturedAt']), (20, 3, AT))
                self.assertEqual(reverse['buy']['originalPrice'], 100)

    def test_compact_source_evidence_requires_same_complete_current_snapshot(self):
        data, _ = self.fixture('CMA')
        full = data['hareruya_prices_light.json.gz']
        compact = copy.deepcopy(full)
        compact['items'][0].pop('identityEvidence')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'hareruya_prices.json'
            path.write_text(json.dumps(full))
            restored = restore_authoritative_titles(compact, path)
            self.assertEqual(restored['items'][0], full['items'][0])
            for field, value in [('buy', {'EN': 1}), ('saleStock', {'EN': {'NM': 99}}), ('buyCapturedAt', '2000-01-01T00:00:00Z')]:
                bad = copy.deepcopy(full); bad['items'][0][field] = value
                path.write_text(json.dumps(bad))
                self.assertNotIn('identityEvidence', restore_authoritative_titles(compact, path)['items'][0])
            path.write_text(json.dumps(full))
            contradictory = copy.deepcopy(compact)
            contradictory['items'][0]['identityEvidence'] = {'title': 'wrong'}
            self.assertEqual(restore_authoritative_titles(contradictory, path)['items'][0]['identityEvidence'], {'title': 'wrong'})
            bad = copy.deepcopy(full); bad['meta']['generatedAt'] = '2000-01-01T00:00:00Z'; path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError, 'snapshot time'):
                restore_authoritative_titles(compact, path)


if __name__ == '__main__':
    unittest.main()
