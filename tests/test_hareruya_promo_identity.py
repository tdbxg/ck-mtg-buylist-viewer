import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_promo_identity import (hareruya_promo_descriptor, official_promo_type,
    promo_resolution_key, resolve_hareruya_promo, ck_promo_evidence,
    promo_pair_evidence, revalidate_promo_evidence)
from hareruya_bulk_prints import build_proofs
from build_hareruya_opportunities import (compact_retail, build_catalog, build_feed, hareruya_identity)

AT = '2026-12-10T02:03:07+00:00'


class PromoIdentityTests(unittest.TestCase):
    def setUp(self):
        self.row = {'productId': '167243', 'language': 'EN', 'name': 'Abhorrent Oculus',
                    'variation': '【EN】【Foil】(042)■プレリリース■《忌まわしき眼魔/Abhorrent Oculus》[DSK] 青R',
                    'set': 'DSK', 'collectorNumber': '042', 'foil': True}
        self.exact = {'id': 'b595b0a5-99c9-48b0-a51b-abf1754711fe', 'name': 'Abhorrent Oculus',
                      'lang': 'en', 'set': 'pdsk', 'collector_number': '42s', 'finishes': ['foil'],
                      'promo_types': ['prerelease', 'datestamped'], 'oversized': False}
        self.ck = {'sku': 'PDSK-0042A', 'scryfallId': self.exact['id'], 'name': 'Abhorrent Oculus',
                   'ckName': 'Abhorrent Oculus', 'scryfallSet': 'pdsk', 'collectorNumber': '42s',
                   'foil': True, 'variation': 'Prerelease Foil', 'edition': 'Promotional',
                   'conditions': {'nm_price': '21.99', 'nm_qty': 3}, 'ckUrl': 'https://www.cardkingdom.com/mtg/promotional/abhorrent-oculus-prerelease-foil'}

    def resolution(self, cards=None):
        return {promo_resolution_key(self.row): {'complete': True, 'checkedAt': AT,
                                                 'cards': cards or [self.exact]}}

    def test_prerelease_exact_sid_and_actual_foil_preserve_original_labels(self):
        original = copy.deepcopy((self.row, self.ck, self.exact))
        self.assertEqual(resolve_hareruya_promo(self.row, self.resolution(), AT), (('pdsk', '42s', 'foil'), ''))
        evidence = promo_pair_evidence(self.row, self.ck, self.exact)
        self.assertEqual(evidence['promoType'], 'prerelease')
        self.assertEqual(evidence['hareruya']['set'], 'DSK')
        self.assertEqual(evidence['official']['set'], 'pdsk')
        self.assertTrue(revalidate_promo_evidence(evidence, self.exact))
        self.assertEqual((self.row, self.ck, self.exact), original)

    def test_promo_pack_same_sid_keeps_foil_and_nonfoil_separate(self):
        exact = {**self.exact, 'id': '4a140142-30bd-428b-82cb-323029090c21',
                 'collector_number': '42p', 'finishes': ['nonfoil', 'foil'], 'promo_types': ['promopack', 'stamped']}
        row = {**self.row, 'set': 'Pスタンプ_DSK', 'variation': self.row['variation'].replace('■プレリリース■', '■プロモスタンプ付■').replace('[DSK]', '[Pスタンプ_DSK]')}
        ck = {**self.ck, 'scryfallId': exact['id'], 'collectorNumber': '42p', 'variation': 'Promo Pack', 'edition': 'Promo Pack'}
        for foil in (True, False):
            source = {**row, 'foil': foil, 'variation': row['variation'] if foil else row['variation'].replace('【Foil】', '')}
            product = {**ck, 'foil': foil}
            evidence = promo_pair_evidence(source, product, exact)
            self.assertEqual(evidence['finish'], 'foil' if foil else 'nonfoil')
            self.assertIsNone(promo_pair_evidence(source, {**product, 'foil': not foil}, exact))
        self.assertIsNone(promo_pair_evidence(row, ck, self.exact))
        self.assertIsNone(promo_pair_evidence(self.row, self.ck, exact))

    def test_source_requires_unique_explicit_marker_language_number_and_finish(self):
        for change in ({'language': 'JP'}, {'foil': False}, {'collectorNumber': '43'}, {'collectorNumber': ''},
                       {'set': 'Pスタンプ_DSK'}, {'name': 'Other Card'}):
            with self.subTest(change=change):
                self.assertIsNone(promo_pair_evidence({**self.row, **change}, self.ck, self.exact))
        for title in (self.row['variation'].replace('■プレリリース■', ''),
                      self.row['variation'].replace('■プレリリース■', '■プレリリース■■プレリリース■'),
                      self.row['variation'].replace('■プレリリース■', '■プレリリース■■プロモスタンプ付■'),
                      self.row['variation'].replace('(042)', ''),
                      self.row['variation'].replace('(042)', '(042)(043)'),
                      self.row['variation'].replace('【Foil】', '【サージ・Foil】'),
                      self.row['variation'].replace('【EN】', '【JP】'),
                      self.row['variation'] + ' Signed'):
            self.assertIsNone(promo_pair_evidence({**self.row, 'variation': title}, self.ck, self.exact))

    def test_official_print_and_ck_cannot_cross_to_ordinary_or_other_promotions(self):
        for changes in ({'set': 'dsk'}, {'set': 'pfin'}, {'collector_number': '42'},
                        {'collector_number': '42p'}, {'promo_types': ['promopack', 'stamped']},
                        {'promo_types': ['prerelease', 'datestamped', 'surgefoil']},
                        {'lang': 'ja'}, {'oversized': True}, {'finishes': ['nonfoil']}, {'name': 'Other Card'}):
            with self.subTest(changes=changes):
                self.assertIsNone(promo_pair_evidence(self.row, self.ck, {**self.exact, **changes}))
        for changes in ({'scryfallId': 'ordinary'}, {'scryfallSet': 'dsk'}, {'collectorNumber': '42'},
                        {'foil': False}, {'variation': 'Foil'}, {'variation': 'Promo Pack'},
                        {'variation': 'Prerelease Foil - FIN'}, {'edition': 'Japanese Promotional'},
                        {'name': 'Other Card'}, {'ckName': 'Other Card'}):
            with self.subTest(changes=changes):
                self.assertIsNone(ck_promo_evidence({**self.ck, **changes}, self.exact))

    def test_incomplete_stale_ambiguous_and_tampered_evidence_fail_closed(self):
        resolution = self.resolution([self.exact, {**self.exact, 'id': 'other-print'}])
        self.assertEqual(resolve_hareruya_promo(self.row, resolution, AT)[1], 'ambiguousPrint')
        self.assertEqual(resolve_hareruya_promo(self.row, {}, AT)[1], 'identityMissing')
        stale = self.resolution()
        stale[promo_resolution_key(self.row)]['checkedAt'] = '2026-11-01T00:00:00+00:00'
        self.assertEqual(resolve_hareruya_promo(self.row, stale, AT)[1], 'identityMissing')
        incomplete = self.resolution()
        incomplete[promo_resolution_key(self.row)]['complete'] = False
        self.assertEqual(resolve_hareruya_promo(self.row, incomplete, AT)[1], 'identityMissing')
        evidence = promo_pair_evidence(self.row, self.ck, self.exact)
        evidence['ck']['variation'] = 'Foil'
        self.assertFalse(revalidate_promo_evidence(evidence, self.exact))

    def pipeline(self, old_quote=False, additional_ck=None):
        quote_at = '2026-12-01T00:00:00+00:00' if old_quote else AT
        hr = {'items': [{**self.row, 'buy': {'EN': 5000}, 'buyCapturedAt': quote_at,
                         'buyStatus': 'available'}]}
        ordinary = {**self.exact, 'id': 'ordinary', 'set': 'dsk',
                    'collector_number': '42', 'promo_types': []}
        resolutions, identities = build_proofs(iter([ordinary, self.exact]), hr, AT, 'fixed-test-bulk', AT)
        identity = hareruya_identity(hr['items'][0], resolutions, AT)[0]
        raw = {'meta': {'base_url': 'https://www.cardkingdom.com/', 'created_at': '2026-12-09 17:11:00'},
               'data': [{'sku': self.ck['sku'], 'scryfall_id': self.exact['id'], 'name': self.ck['name'],
                         'is_foil': self.ck['foil'], 'condition_values': copy.deepcopy(self.ck['conditions']),
                         'price_buy': '12.50', 'qty_buying': 3, 'variation': self.ck['variation'],
                         'edition': self.ck['edition'], 'url': self.ck['ckUrl']}]}
        original = copy.deepcopy((hr, raw))
        retail = compact_retail(raw, {'cards': [self.ck]}, {identity}, AT, identities=identities)
        if additional_ck:
            retail['cards'].append({**retail['cards'][0], **additional_ck})
        fx = {'base_code': 'USD', 'rates': {'JPY': 160}, 'sourceAt': AT}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        feed = build_feed(hr, retail, fx, identities, {}, AT, resolutions=resolutions)
        self.assertEqual((hr, raw), original)
        return catalog, feed, identities

    def test_bulk_retail_catalog_and_fresh_feed_use_separate_promo_identity(self):
        catalog, feed, identities = self.pipeline()
        self.assertEqual(len(feed['items']), 1)
        row = catalog['items'][0]
        self.assertEqual((row['matchStatus'], row['set'], row['collectorNumber']), ('verified', 'PDSK', '42s'))
        self.assertEqual((row['ckRetailUsd'], row['ckNmQty'], row['ckCapturedAt']), (21.99, 3, AT))
        self.assertEqual(row['hareruyaCapturedAt'], AT)
        self.assertEqual(row['promoEvidence']['hareruya']['collectorNumber'], '042')
        self.assertEqual(feed['items'][0]['promoEvidence'], row['promoEvidence'])
        self.assertTrue(revalidate_promo_evidence(row['promoEvidence'], identities[self.exact['id']]))
        self.assertNotIn('ordinary', identities)

    def test_historical_quotes_stay_historical_and_unknown_ck_rival_stays_ambiguous(self):
        catalog, feed, _ = self.pipeline(old_quote=True)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(catalog['items'][0]['quoteStatus'], 'historical')
        self.assertFalse(catalog['items'][0]['currentComparison'])
        self.assertEqual(feed['items'], [])
        catalog, feed, _ = self.pipeline(additional_ck={'sku': 'uncertain-rival', 'variation': 'Prerelease Foil - Unknown'})
        self.assertEqual(catalog['items'][0]['matchStatus'], 'ambiguousCK')
        self.assertEqual(feed['items'], [])

    def test_promo_pack_pipeline_uses_p_set_for_both_actual_finishes(self):
        self.exact.update(id='4a140142-30bd-428b-82cb-323029090c21', collector_number='42p',
                          finishes=['nonfoil', 'foil'], promo_types=['promopack', 'stamped'])
        self.ck.update(scryfallId=self.exact['id'], collectorNumber='42p', variation='Promo Pack', edition='Promo Pack')
        self.row['variation'] = self.row['variation'].replace('■プレリリース■', '■プロモスタンプ付■')
        for foil in (True, False):
            self.row['foil'] = self.ck['foil'] = foil
            if not foil:
                self.row['variation'] = self.row['variation'].replace('【Foil】', '')
            catalog, feed, _ = self.pipeline()
            self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
            self.assertEqual(feed['items'][0]['promoType'], 'promopack')
            self.assertEqual(feed['items'][0]['finish'], 'foil' if foil else 'nonfoil')


if __name__ == '__main__':
    unittest.main()
