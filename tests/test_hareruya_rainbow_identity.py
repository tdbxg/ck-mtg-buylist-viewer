import copy
import contextlib
import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_rainbow_identity import (build_rainbow_split_proofs, hareruya_rainbow_evidence,
    ck_rainbow_source_matches, ck_rainbow_pair_matches, revalidate_hareruya_rainbow_evidence)
from hareruya_bulk_prints import build_proofs, build_ck_foil_split_proofs, repair_ck_foil_split
from build_hareruya_opportunities import (hareruya_identity, compact_retail, build_catalog, build_feed)
import build_japan_market as market

AT = '2026-12-10T03:56:46+00:00'


class RainbowSplitTests(unittest.TestCase):
    def setUp(self):
        self.old = {'id': 'f6151f39-966e-4af6-a20a-d761781abed9', 'set': 'sld', 'collector_number': '1640',
            'name': 'Aether Vial', 'lang': 'en', 'oracle_id': 'fc148e1e-dff0-448e-9f16-625341754356',
            'illustration_id': 'cffb2273-21ac-4dd5-8994-925447c453fe', 'frame': '2015',
            'border_color': 'borderless', 'frame_effects': [], 'full_art': False, 'textless': False,
            'finishes': ['nonfoil'], 'promo_types': ['poster'], 'oversized': False}
        self.target = {**self.old, 'id': '641c238d-e14a-41cc-bb5c-ad3993406d4b', 'collector_number': '1640★',
                       'finishes': ['foil'], 'promo_types': ['rainbowfoil', 'poster']}
        self.row = {'productId': '159119', 'name': 'Aether Vial', 'language': 'EN', 'set': 'SLD',
            'collectorNumber': '1640', 'foil': True, 'variation': '【EN】【Foil】(1640)《霊気の薬瓶/Aether Vial》[SLD] 茶',
            'buy': {'EN': 2000}, 'buyCapturedAt': '2026-12-05T18:57:30+00:00', 'buyStatus': 'available'}
        self.ck = {'sku': 'FSLD-1640', 'name': 'Aether Vial', 'ckName': 'Aether Vial', 'scryfallId': self.old['id'],
            'scryfallSet': 'sld', 'collectorNumber': '1640', 'foil': True, 'variation': '1640 - Foil', 'edition': 'Secret Lair',
            'conditions': {'nm_price': '11.99', 'nm_qty': 1}, 'cashUsd': 5.0, 'qtyBuying': 3,
            'ckUrl': 'https://www.cardkingdom.com/mtg/secret-lair/aether-vial-1640-foil'}

    def proof(self, cards=None):
        return build_ck_foil_split_proofs(cards or [self.old, self.target], 'fixed-source', AT).get(self.old['id'])

    def pipeline(self, rows=None, ck=None):
        hr = {'items': rows or [self.row]}
        resolutions, identities = build_proofs(iter([self.old, self.target]), hr, AT, 'fixed-source', AT)
        retail = {'meta': {'capturedAt': AT}, 'cards': [ck or self.ck]}
        fx = {'base_code': 'USD', 'sourceAt': AT, 'rates': {'JPY': 161.117008}}
        catalog = build_catalog(hr, retail, fx, identities, {}, AT, resolutions)
        feed = build_feed(hr, retail, fx, identities, {}, AT, resolutions=resolutions)
        return catalog, feed, resolutions, identities

    def test_actual_two_shop_split_preserves_quotes_and_historical_times(self):
        before = copy.deepcopy((self.row, self.ck, self.old, self.target))
        catalog, feed, resolutions, _ = self.pipeline()
        self.assertEqual(hareruya_identity(self.row, resolutions, AT), (('sld', '1640*', 'foil'), ''))
        row = catalog['items'][0]
        self.assertEqual((row['matchStatus'], row['scryfallId'], row['collectorNumber']), ('verified', self.target['id'], '1640★'))
        self.assertEqual((row['ckRetailUsd'], row['ckNmQty'], row['ckCapturedAt']), (11.99, 1, AT))
        self.assertEqual((row['hareruyaBuyJpy'], row['hareruyaCapturedAt']), (2000, self.row['buyCapturedAt']))
        self.assertEqual(row['quoteStatus'], 'historical')
        self.assertEqual(row['ckSourceIdentity']['scryfallId'], self.old['id'])
        self.assertEqual(row['hareruyaIdentityRepairEvidence']['sourceRow']['collectorNumber'], '1640')
        self.assertEqual(feed['items'], [])
        self.assertEqual((self.row, self.ck, self.old, self.target), before)

    def test_requested_retail_keeps_old_ck_sku_and_fresh_feed_keeps_both_proofs(self):
        current = {**self.row, 'buyCapturedAt': AT}  # Synthetic freshness branch.
        hr = {'items': [current]}
        resolutions, identities = build_proofs(iter([self.old, self.target]), hr, AT, 'fixed-source', AT)
        identity = hareruya_identity(current, resolutions, AT)[0]
        raw = {'meta': {'base_url': 'https://www.cardkingdom.com/', 'created_at': '2026-12-09 19:10:58'},
               'data': [{'sku': self.ck['sku'], 'name': self.ck['ckName'], 'scryfall_id': self.old['id'],
                         'is_foil': True, 'condition_values': self.ck['conditions'], 'edition': self.ck['edition'],
                         'variation': self.ck['variation'], 'url': self.ck['ckUrl'], 'price_buy': 5.0, 'qty_buying': 3}]}
        before = copy.deepcopy(raw)
        retail = compact_retail(raw, {'cards': [self.ck]}, {identity}, AT, identities=identities)
        self.assertEqual(len(retail['cards']), 1)
        self.assertEqual(retail['cards'][0]['sku'], self.ck['sku'])
        self.assertEqual(retail['cards'][0]['conditions'], self.ck['conditions'])
        feed = build_feed(hr, retail, {'base_code': 'USD', 'sourceAt': AT, 'rates': {'JPY': 161.117008}},
                          identities, {}, AT, resolutions=resolutions)
        self.assertEqual(len(feed['items']), 1)
        self.assertIn('hareruyaIdentityRepairEvidence', feed['items'][0])
        self.assertIn('ckIdentityRepairEvidence', feed['items'][0])
        self.assertEqual(raw, before)

    def test_unique_collector_rivals_are_counted_before_artwork_filtering(self):
        for changes in ({'illustration_id': 'other-art'}, {'oracle_id': 'other-oracle'}, {'frame': '1997'},
                        {'promo_types': ['silverfoil']}, {'finishes': ['foil', 'nonfoil']}):
            rival = {**self.target, **changes, 'id': 'rival'}
            self.assertEqual(build_rainbow_split_proofs([self.old, self.target, rival]), {})
            rival = {**self.old, **changes, 'id': 'rival'}
            self.assertEqual(build_rainbow_split_proofs([self.old, self.target, rival]), {})
        def truncated():
            yield self.old
            yield self.target
            raise ValueError('truncated')
        with self.assertRaises(ValueError):
            build_ck_foil_split_proofs(truncated())

    def test_only_allowlisted_shared_tags_and_exact_rainbow_difference(self):
        for tag in ('cosmicfoil', 'silverfoil', 'surgefoil', 'serial', 'stamped', 'prerelease', 'sldbonus'):
            old = {**self.old, 'promo_types': ['poster', tag]}
            target = {**self.target, 'promo_types': ['poster', tag, 'rainbowfoil']}
            self.assertEqual(build_rainbow_split_proofs([old, target]), {})
        for changes in ({'set': 'slz'}, {'lang': 'ja'}, {'illustration_id': 'other'}, {'oracle_id': 'other'},
                        {'frame': '1997'}, {'collector_number': '1640a'}, {'collector_number': '1641★'},
                        {'promo_types': ['rainbowfoil']}, {'promo_types': ['poster', 'doublerainbowfoil']},
                        {'promo_types': ['poster', 'rainbowfoil', 'silverfoil']}):
            self.assertEqual(build_rainbow_split_proofs([self.old, {**self.target, **changes}]), {})

    def test_ck_requires_explicit_finish_and_rejects_unknown_words_on_either_side(self):
        proof = self.proof()
        for variation in ('', '1640 - Foil - Cosmic', '1640 - Foil - Silver', '1640 - Cosmic Foil',
                          '1640 - Surge Foil', '1640 - Unknown Name - Foil', '1640a - Foil', '1641 - Foil'):
            self.assertFalse(ck_rainbow_source_matches({**self.ck, 'variation': variation}, proof))
            self.assertIs(repair_ck_foil_split(card := {**self.ck, 'variation': variation}, {self.old['id']: proof}), card)
        for variation in ('Foil', '1640 - Foil', '1640★ - Rainbow Foil', '1640 - Traditional Foil'):
            self.assertTrue(ck_rainbow_source_matches({**self.ck, 'variation': variation}, proof))
        self.assertFalse(ck_rainbow_source_matches({**self.ck, 'foil': False}, proof))
        self.assertFalse(ck_rainbow_source_matches({**self.ck, 'edition': 'Japanese Secret Lair'}, proof))

    def test_physical_style_fields_must_exist_and_agree(self):
        for field, value in (('border_color', 'black'), ('frame_effects', ['showcase']),
                             ('full_art', True), ('textless', True)):
            self.assertEqual(build_rainbow_split_proofs([self.old, {**self.target, field: value}]), {})
        for field in ('border_color', 'full_art', 'textless'):
            self.assertEqual(build_rainbow_split_proofs([{k: v for k, v in c.items() if k != field}
                                                       for c in (self.old, self.target)]), {})
        self.assertIsNotNone(hareruya_rainbow_evidence({**self.row,
            'variation': self.row['variation'] + '■ボーダーレス■'}, self.proof()))
        for marker in ('■ショーケース■', '■フルアート■'):
            self.assertIsNone(hareruya_rainbow_evidence({**self.row,
                'variation': self.row['variation'] + marker}, self.proof()))

    def test_optional_tag_fields_have_identical_source_and_cloud_evidence(self):
        old = {k: v for k, v in self.old.items() if k not in ('promo_types', 'frame_effects')}
        target = {k: v for k, v in self.target.items() if k != 'frame_effects'}
        target['promo_types'] = ['rainbowfoil']
        cloud = build_rainbow_split_proofs([old, target], 'cloud-hash', AT)[old['id']]
        projected = build_rainbow_split_proofs([{**old, 'promo_types': [], 'frame_effects': []},
                                               {**target, 'frame_effects': []}], 'source-url', AT)[old['id']]
        evidence = hareruya_rainbow_evidence(self.row, projected)
        self.assertTrue(revalidate_hareruya_rainbow_evidence(evidence, cloud))
        self.assertEqual(cloud['sourceIdentity']['promo_types'], [])
        self.assertEqual(cloud['sourceIdentity']['frame_effects'], [])

    def test_only_exact_sid_printed_alias_can_appear_between_ck_number_and_finish(self):
        old = {**self.old, 'printed_name': 'Vault Boy, Cap Collector'}
        target = {**self.target, 'printed_name': 'Vault Boy, Cap Collector'}
        proof = self.proof([old, target])
        self.assertTrue(ck_rainbow_source_matches({**self.ck, 'variation': '1640 - Vault Boy, Cap Collector - Foil'}, proof))
        self.assertFalse(ck_rainbow_source_matches({**self.ck, 'variation': '1640 - Another Reskin - Foil'}, proof))
        self.assertFalse(ck_rainbow_source_matches({**self.ck, 'variation': '1640 - Vault Boy, Cap Collector - Foil - Cosmic'}, proof))

    def test_hr_full_title_number_and_explicit_surface_are_required(self):
        proof = self.proof()
        for changes in ({'language': 'JP'}, {'foil': False}, {'set': 'SLZ'}, {'collectorNumber': ''},
                        {'collectorNumber': '1641'}, {'name': 'Another Card'}):
            self.assertIsNone(hareruya_rainbow_evidence({**self.row, **changes}, proof))
        for title in (self.row['variation'].replace('(1640)', ''), self.row['variation'].replace('【Foil】', ''),
                      self.row['variation'] + ' Cosmic', self.row['variation'] + ' Silver',
                      self.row['variation'] + '■未知工艺■', self.row['variation'].replace('【Foil】', '【サージ・Foil】')):
            self.assertIsNone(hareruya_rainbow_evidence({**self.row, 'variation': title}, proof))

    def test_direct_target_ck_sid_still_requires_strict_explicit_ordinary_finish(self):
        direct = {**self.ck, 'scryfallId': self.target['id'], 'collectorNumber': '1640★'}
        self.assertTrue(ck_rainbow_pair_matches(direct, self.proof()))
        catalog, _, _, _ = self.pipeline(ck=direct)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        for variation in ('1640 - Foil - Cosmic', '1640 - Foil - Silver', ''):
            bad = {**direct, 'variation': variation}
            self.assertFalse(ck_rainbow_pair_matches(bad, self.proof()))
            self.assertEqual(self.pipeline(ck=bad)[0]['items'][0]['matchStatus'], 'identityMismatch')
            self.assertIsNone(market.ck_finish_from_reference(bad, {'rainbowSplitProof': self.proof()}))

    def test_hr_numeric_and_explicit_star_rows_are_not_silently_merged(self):
        rival = {**self.row, 'productId': 'rival', 'collectorNumber': '1640★',
                 'variation': self.row['variation'].replace('(1640)', '(1640★)'), 'buy': {'EN': 9000}}
        catalog, feed, _, _ = self.pipeline(rows=[self.row, rival])
        self.assertEqual({r['matchStatus'] for r in catalog['items']}, {'ambiguousHareruya'})
        self.assertEqual(feed['items'], [])

    def test_market_rebinds_current_source_and_independent_complete_proof(self):
        catalog, _, _, _ = self.pipeline()
        evidence = catalog['items'][0]
        proof = self.proof()
        references = {self.target['id']: {'rainbowSplitProof': proof}}
        self.assertTrue(market.current_rainbow_source_matches(self.row, evidence))
        self.assertTrue(market.treatment_matches_identity(evidence, references))
        self.assertFalse(market.treatment_matches_identity(evidence, {}))
        for changes in ({'collectorNumber': '1641'}, {'foil': False}, {'name': 'Other'}, {'productId': 'Other'},
                        {'variation': self.row['variation'] + ' Cosmic'}):
            self.assertFalse(market.current_rainbow_source_matches({**self.row, **changes}, evidence))
        no_proof = {k: v for k, v in evidence.items() if k not in ('hareruyaIdentityRepairEvidence', 'ckIdentityRepairEvidence')}
        self.assertTrue(market.rainbow_source_evidence_required(self.row, no_proof))
        records = list(market.raw_records({'items': [self.row]}, {'items': []}, {'items': []}, {'items': []},
                       {'items': [no_proof]}, {'items': []}))
        self.assertFalse(records[0].get('identityResolved'))
        # Deleting evidence and changing the saved number back to N must not
        # let the target SID bypass the final independent official gate.
        no_proof['collectorNumber'] = '1640'
        records = list(market.raw_records({'items': [self.row]}, {'items': []}, {'items': []}, {'items': []},
                       {'items': [no_proof]}, {'items': []}))
        refs = {self.target['id']: {'rainbowPrint': self.target}}
        self.assertFalse(market.treatment_matches_identity(records[0], refs))
        explicit_star = {**records[0], 'collectorNumber': '1640★',
                         'variation': self.row['variation'].replace('(1640)', '(1640★)')}
        self.assertTrue(market.treatment_matches_identity(explicit_star, refs))
        altered = copy.deepcopy(evidence['hareruyaIdentityRepairEvidence'])
        altered['sourceRow']['collectorNumber'] = '1641'
        self.assertFalse(revalidate_hareruya_rainbow_evidence(altered, proof))

    def test_real_market_both_directions_cannot_bypass_missing_source_proof(self):
        catalog, _, _, _ = self.pipeline()
        for case, expected in (('proven', 2), ('missing', 0), ('rewritten-number', 0), ('native-star', 2),
                               ('direct-ck-cosmic', 0), ('official-rival', 0)):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                # Synthetic retail quote solely exercises the reverse route;
                # source buy/CK retail quote retain the real regression values.
                row = {**self.row, 'retailVerified': True, 'sale': {'EN': {'NM': 1}},
                       'saleStock': {'EN': {'NM': 1}}, 'saleCapturedAt': AT}
                proof = copy.deepcopy(catalog['items'][0]); ck = copy.deepcopy(self.ck)
                if case in ('missing', 'rewritten-number', 'native-star'):
                    proof.pop('hareruyaIdentityRepairEvidence'); proof.pop('ckIdentityRepairEvidence')
                if case == 'rewritten-number': proof['collectorNumber'] = '1640'
                if case == 'native-star':
                    row.update(collectorNumber='1640★', variation=row['variation'].replace('(1640)', '(1640★)'))
                    proof['hareruyaVariation'] = row['variation']
                if case == 'direct-ck-cosmic':
                    ck.update(scryfallId=self.target['id'], collectorNumber='1640★', variation='1640 - Foil - Cosmic')
                official = [self.old, self.target]
                if case == 'official-rival': official += [{**self.target, 'id': 'rival', 'illustration_id': 'different-art'}]
                empty = {'meta': {}, 'items': []}
                fixtures = {
                    'hareruya_prices_light.json.gz': {'meta': {'jpyCny': .041479}, 'items': [row]},
                    'cardrush_buylist_raw.json.gz': empty, 'cardrush_buylist_matched.json.gz': empty,
                    'cardrush_hareruya_compare.json.gz': empty,
                    'hareruya_opportunity_catalog.json.gz': {'items': [proof]},
                    'japan_shops_extra.json.gz': {'stores': [], 'items': []},
                    'data.json.gz': {'meta': {'generatedAt': AT}, 'cards': [ck]},
                    'hareruya_ck_retail.json.gz': {'meta': {'capturedAt': AT}, 'cards': [ck]},
                    'hareruya_ck_fx.json': {'rates': {'JPY': 161.117008}}}
                root = Path(tmp)
                for filename, data in fixtures.items(): market.write(filename, data, root)
                path = root / 'official.jsonl.gz'
                with gzip.open(path, 'wt') as handle:
                    for card in official: handle.write(json.dumps(card) + '\n')
                with contextlib.redirect_stdout(io.StringIO()): market.build(root, root / 'out', catalog_path=path)
                with gzip.open(root / 'out/japan-opportunities.json.gz', 'rt') as handle:
                    routes = json.load(handle)['items']
                self.assertEqual(len(routes), expected)
                for route in routes:
                    self.assertEqual(route['collectorNumber'], '1640★')


if __name__ == '__main__':
    unittest.main()
