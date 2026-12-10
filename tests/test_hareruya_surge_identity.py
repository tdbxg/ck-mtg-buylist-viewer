import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_surge_identity import (build_surge_split_proofs, valid_surge_proof,
    hareruya_surge_evidence, ck_surge_source_matches, ck_surge_pair_matches,
    revalidate_hareruya_surge_evidence, resolve_hareruya_surge, surge_resolution_key)


class SurgeSplitTests(unittest.TestCase):
    def setUp(self):
        data = json.loads((Path(__file__).parent / 'fixtures/hareruya_surge_split.json').read_text())
        self.old = next(c for c in data['official'] if c['finishes'] == ['nonfoil'])
        self.target = next(c for c in data['official'] if c['finishes'] == ['foil'])
        self.row, self.ck = data['source'], data['ck']
        self.at = '2026-12-10T07:00:00+00:00'
        self.proof = build_surge_split_proofs(data['official'], 'fixed-complete-catalog', self.at)[self.old['id']]

    def test_real_two_shop_product_resolves_star_without_mutating_sources(self):
        before = copy.deepcopy((self.old, self.target, self.row, self.ck))
        self.assertTrue(valid_surge_proof(self.proof))
        self.assertTrue(ck_surge_source_matches(self.ck, self.proof))
        evidence = hareruya_surge_evidence(self.row, self.proof)
        self.assertEqual((evidence['scryfallId'], evidence['finish']), (self.target['id'], 'surgefoil'))
        resolution = {surge_resolution_key(self.row): {'complete': True, 'checkedAt': self.at,
                      'cards': [self.old, self.target]}}
        self.assertEqual(resolve_hareruya_surge(self.row, resolution, self.at), (('40k', '86*', 'surgefoil'), ''))
        self.assertEqual((self.old, self.target, self.row, self.ck), before)

    def test_ordinary_foil_or_unknown_modifiers_never_inherit_surge_identity(self):
        for variation in ('', 'Foil', '86 - Foil', '86 - Surge Foil - Cosmic', '87 - Surge Foil',
                          'Surge Foil - Silver', '86a - Surge Foil', 'Surge Foil - Surge Foil'):
            self.assertFalse(ck_surge_pair_matches({**self.ck, 'variation': variation}, self.proof))
        for change in ({'foil': False}, {'scryfallSet': 'sld'}, {'collectorNumber': '87'},
                       {'name': 'Another Card'}, {'ckName': 'Another Card'}, {'sku': ''}, {'ckName': ''},
                       {'edition': 'Japanese Warhammer 40,000'}):
            self.assertFalse(ck_surge_pair_matches({**self.ck, **change}, self.proof))
        for variation in ('Surge Foil', '086 - Surge Foil', '86★ - Surge Foil'):
            self.assertTrue(ck_surge_pair_matches({**self.ck, 'variation': variation}, self.proof))

    def test_direct_target_sid_does_not_bypass_explicit_finish(self):
        ck = {**self.ck, 'scryfallId': self.target['id'], 'collectorNumber': '86★'}
        self.assertTrue(ck_surge_pair_matches(ck, self.proof))
        self.assertFalse(ck_surge_pair_matches({**ck, 'variation': 'Foil'}, self.proof))
        self.assertFalse(ck_surge_pair_matches({**ck, 'collectorNumber': '86'}, self.proof))

    def test_complete_catalog_rivals_block_even_if_name_or_art_differs(self):
        for base in (self.old, self.target):
            for changes in ({'name': 'Different'}, {'illustration_id': 'different'},
                            {'promo_types': ['surgefoil', 'serialized']}, {'frame': 'different'}):
                rival = {**base, **changes, 'id': 'rival'}
                self.assertEqual(build_surge_split_proofs([self.old, self.target, rival]), {})
        def truncated():
            yield self.old
            yield self.target
            raise ValueError('truncated')
        with self.assertRaises(ValueError):
            build_surge_split_proofs(truncated())

    def test_every_physical_field_and_exclusive_finish_must_agree(self):
        for field in ('oracle_id', 'illustration_id', 'frame', 'layout', 'type_line', 'border_color',
                      'full_art', 'textless', 'oversized', 'digital'):
            missing = {k: v for k, v in self.old.items() if k != field}
            self.assertEqual(build_surge_split_proofs([missing, self.target]), {})
        for changes in ({'set': 'sld'}, {'lang': 'ja'}, {'collector_number': '87★'},
                        {'digital': True}, {'frame_effects': ['showcase']}, {'full_art': True},
                        {'promo_types': ['surgefoil']}, {'promo_types': ['universesbeyond', 'surgefoil', 'serial']},
                        {'finishes': ['foil', 'nonfoil']}, {'illustration_id': 'other'}):
            self.assertEqual(build_surge_split_proofs([self.old, {**self.target, **changes}]), {})

    def test_full_hareruya_title_and_number_remain_bound(self):
        for changes in ({'language': 'JP'}, {'foil': False}, {'set': '40K'}, {'collectorNumber': ''},
                        {'collectorNumber': '87'}, {'name': 'Other'}):
            self.assertIsNone(hareruya_surge_evidence({**self.row, **changes}, self.proof))
        title = self.row['variation']
        for value in (title.replace('サージ・Foil', 'Foil'), title.replace('(086)', ''),
                      title.replace('[40K-SF]', '[40K]'), title + ' Cosmic', title + '■ショーケース■',
                      title.replace('(086)', '(086★)'), title + '(087)'):
            self.assertIsNone(hareruya_surge_evidence({**self.row, 'variation': value}, self.proof))

    def test_cloud_revalidates_current_physical_proof_and_source_fields(self):
        evidence = hareruya_surge_evidence(self.row, self.proof)
        cloud = build_surge_split_proofs([self.old, self.target], 'current-cloud-sha', self.at)[self.old['id']]
        self.assertTrue(revalidate_hareruya_surge_evidence(evidence, cloud))
        altered = copy.deepcopy(evidence)
        altered['sourceRow']['collectorNumber'] = '87'
        self.assertFalse(revalidate_hareruya_surge_evidence(altered, cloud))
        changed = copy.deepcopy(cloud)
        changed['targetIdentity']['illustration_id'] = 'other'
        self.assertFalse(revalidate_hareruya_surge_evidence(evidence, changed))
        self.assertFalse(revalidate_hareruya_surge_evidence(evidence, None))


if __name__ == '__main__':
    unittest.main()
