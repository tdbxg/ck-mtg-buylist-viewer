import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_hareruya_opportunities import build_feed, hareruya_identity, ck_key, compact_retail
from hareruya_bulk_prints import build_proofs

AT = '2026-12-10T10:00:00+00:00'


class SpecialAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.row = {'productId': '10', 'language': 'EN', 'name': 'Example', 'set': 'SLD',
                    'collectorNumber': '1', 'variation': '【EN】【エッチング・Foil】(1)《Example》[SLD]',
                    'foil': True, 'buy': {'EN': 1000}, 'buyCapturedAt': AT, 'captureError': ''}
        self.ck = {'sku': 'FESLD-1', 'scryfallId': 'sid', 'scryfallSet': 'sld', 'collectorNumber': '1',
                   'foil': True, 'name': 'Example', 'variation': '1 - Foil Etched', 'edition': 'Secret Lair',
                   'conditions': {'nm_price': '5', 'nm_qty': 2}, 'ckUrl': 'https://www.cardkingdom.com/mtg/example'}
        self.exact = {'id': 'sid', 'lang': 'en', 'set': 'sld', 'collector_number': '1', 'name': 'Example',
                      'finishes': ['nonfoil', 'foil', 'etched'], 'promo_types': []}
        self.fx = {'sourceAt': AT, 'base_code': 'USD', 'rates': {'JPY': 100}}

    def feed(self, rows=None, cards=None, at=AT):
        return build_feed({'meta': {'generatedAt': AT}, 'items': rows or [self.row]},
                          {'meta': {'capturedAt': AT}, 'cards': cards or [self.ck]},
                          self.fx, {'sid': self.exact}, {}, at)

    def test_etched_and_ordinary_same_sid_remain_separate_without_price_selection(self):
        ordinary = {**self.row, 'productId': '11', 'variation': '【EN】【Foil】(1)《Example》[SLD]'}
        ordinary_ck = {**self.ck, 'sku': 'FSLD-1', 'variation': '1 - Foil'}
        before = copy.deepcopy((self.row, ordinary, self.ck, ordinary_ck))
        feed = self.feed([self.row, ordinary], [ordinary_ck, self.ck])
        self.assertEqual({(r['finish'], r['ckSku']) for r in feed['items']}, {('etched', 'FESLD-1'), ('foil', 'FSLD-1')})
        self.assertEqual(ck_key(ordinary_ck), ('sld', '1', 'foil'))
        self.assertEqual(ck_key({**ordinary_ck, 'foil': False, 'variation': '1 - Non-Foil'}), ('sld', '1', 'nonfoil'))
        self.assertEqual((self.row, ordinary, self.ck, ordinary_ck), before)
        for row in feed['catalog']['items']:
            self.assertEqual(row['matchStatus'], 'verified')
            self.assertEqual(row['treatmentEvidence']['treatment'], row['finish'])
            self.assertEqual(row['treatmentEvidence']['evidenceBasis'], 'explicitBothSourcesAndOfficialPhysicalPrint')

    def test_two_same_treatment_prices_stay_ambiguous_even_if_one_out_of_stock(self):
        duplicate = {**self.ck, 'sku': 'other', 'conditions': {'nm_price': '50', 'nm_qty': 0}}
        feed = self.feed(cards=[self.ck, duplicate])
        self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'ambiguousCK')
        self.assertFalse(feed['items'])

    def test_special_requires_both_explicit_sources_and_official_base_finish(self):
        self.ck['variation'] = '1 - Foil'
        self.assertFalse(self.feed()['items'])
        self.ck['variation'] = '1 - Foil Etched'
        self.exact['finishes'] = ['nonfoil', 'foil']
        self.assertEqual(self.feed()['catalog']['items'][0]['matchStatus'], 'identityMismatch')
        self.exact['finishes'].append('etched')
        self.row['variation'] = '【EN】【Foil】(1)《Example》[SLD]'
        self.assertFalse(self.feed()['items'])

    def test_textured_explicit_both_sources_and_generic_official_foil_are_sufficient(self):
        self.row['variation'] = '【EN】【テクスチャー・Foil】(1)《Example》[SLD]'
        self.ck['variation'] = '1 - Textured Foil'
        self.exact['finishes'] = ['foil']
        result = self.feed()['catalog']['items'][0]
        self.assertEqual(result['matchStatus'], 'verified')
        self.assertEqual(result['finish'], 'texturedfoil')
        self.assertEqual(result['treatmentEvidence']['officialPromoTypes'], [])
        self.exact['promo_types'] = ['halofoil']
        self.assertEqual(self.feed()['catalog']['items'][0]['matchStatus'], 'identityMismatch')

    def test_unknown_multitype_signed_or_numbered_remain_unmatched(self):
        for marker in ('1 - Halo Foil - Surge Foil', '1 - Foil Etched - Signed', '1 - Quantum Foil', '1 - Foil Etched 12/500'):
            self.ck['variation'] = marker
            self.assertFalse(self.feed()['items'], marker)

    def test_unresolved_ck_treatment_cannot_create_false_uniqueness(self):
        for marker in ('1 - Quantum Foil', '1 - Halo Foil - Surge Foil'):
            unknown = {**self.ck, 'sku': 'unknown', 'variation': marker,
                       'conditions': {'nm_price': '0.01', 'nm_qty': 0}}
            feed = self.feed(cards=[self.ck, unknown])
            self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'ambiguousCK')
            self.assertFalse(feed['items'])
        # Explicitly different treatment cannot poison the etched candidate.
        other = {**self.ck, 'sku': 'ordinary', 'variation': '1 - Foil'}
        self.assertEqual(self.feed(cards=[self.ck, other])['catalog']['items'][0]['matchStatus'], 'verified')
        conflicting = {**self.ck, 'sku': 'conflicting', 'foil': False, 'variation': '1 - Halo Foil'}
        self.assertEqual(self.feed(cards=[self.ck, conflicting])['catalog']['items'][0]['matchStatus'], 'ambiguousCK')
        self.row['variation'] = '【EN】【Foil】(1)《Example》[SLD]'
        self.assertEqual(self.feed(cards=[other, conflicting])['catalog']['items'][0]['matchStatus'], 'ambiguousCK')

    def test_explicit_etched_can_refine_legacy_false_only_with_official_etched(self):
        self.ck['foil'] = False
        ordinary = {**self.ck, 'sku': 'ordinary', 'foil': True, 'variation': '1 - Foil'}
        feed = self.feed(cards=[self.ck, ordinary])
        self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'verified')
        self.assertEqual(feed['catalog']['items'][0]['finish'], 'etched')
        self.assertFalse(self.ck['foil'])
        self.exact['finishes'] = ['nonfoil', 'foil']
        self.assertFalse(self.feed(cards=[self.ck, ordinary])['items'])

    def test_anchored_wrong_ck_variation_number_does_not_poison_correct_print(self):
        wrong = {**self.ck, 'sku': 'wrong', 'variation': '0477 - Scroll Showcase - Silver Foil'}
        feed = self.feed(cards=[self.ck, wrong])
        self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'verified')
        self.assertEqual(feed['catalog']['items'][0]['ckSku'], self.ck['sku'])
        wrong['variation'] = 'Unknown Silver Foil'
        self.assertEqual(self.feed(cards=[self.ck, wrong])['catalog']['items'][0]['matchStatus'], 'ambiguousCK')

    def test_gleaming_gold_source_and_quote_stay_distinct_from_ordinary_foil(self):
        self.row['variation'] = '【EN】【Foil】(1)■きらめく黄金■《Example》(ヘッドライナー)[SLD]'
        self.ck['variation'] = '1 - Borderless Gleaming Gold Foil'
        self.exact['promo_types'] = ['gleaminggold', 'headliner']
        feed = self.feed()
        self.assertEqual(feed['catalog']['items'][0]['finish'], 'gleaminggold')
        self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'verified')
        self.assertEqual(feed['catalog']['items'][0]['treatmentEvidence']['officialFinish'], 'foil')
        self.ck['variation'] = '1 - Foil'
        self.assertFalse(self.feed()['items'])

    def test_bulk_resolution_preserves_etched_and_does_not_change_source_quote(self):
        self.row['collectorNumber'] = ''
        self.row['variation'] = '【EN】【エッチング・Foil】《Example》[SLD]'
        original = copy.deepcopy(self.row)
        proofs, _ = build_proofs(iter([self.exact]), {'items': [self.row]}, AT, 'official-bulk', AT)
        self.assertEqual(hareruya_identity(self.row, proofs, AT)[0], ('sld', '1', 'etched'))
        self.assertEqual(self.row, original)

    def test_historical_special_quote_keeps_original_time_and_stays_off_live_board(self):
        self.row['buyCapturedAt'] = '2026-12-05T10:00:00+00:00'
        feed = self.feed()
        self.assertFalse(feed['items'])
        self.assertEqual(feed['catalog']['items'][0]['matchStatus'], 'verified')
        self.assertEqual(feed['catalog']['items'][0]['quoteStatus'], 'historical')
        self.assertEqual(feed['catalog']['items'][0]['hareruyaCapturedAt'], self.row['buyCapturedAt'])

    def test_english_title_special_legacy_name_repair_retains_original(self):
        self.row['name'] = self.row['variation']
        original = copy.deepcopy(self.row)
        result = self.feed()['catalog']['items'][0]
        self.assertEqual(result['name'], 'Example')
        self.assertEqual(result['matchStatus'], 'verified')
        self.assertEqual(result['sourceName'], original['name'])
        self.assertEqual(self.row, original)
