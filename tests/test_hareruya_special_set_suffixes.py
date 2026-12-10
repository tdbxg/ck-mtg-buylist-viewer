import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_hareruya_opportunities import hareruya_identity, valid_print
from hareruya_bulk_prints import build_proofs


class SpecialSetSuffixTests(unittest.TestCase):
    def rows(self, raw='40K-SF', tag='サージ・Foil', treatment='surgefoil'):
        code = raw.split('-')[0].lower()
        row = {'productId': 'example', 'name': 'Example Card', 'set': raw,
               'collectorNumber': '002', 'language': 'EN', 'foil': True,
               'variation': f'【EN】【{tag}】(002)《Example Card》[{raw}]'}
        exact = {'id': 'example-official', 'name': 'Example Card', 'set': code,
                 'collector_number': '2', 'lang': 'en', 'finishes': ['foil'],
                 'promo_types': [treatment], 'oversized': False}
        ck = {'sku': 'example-ck', 'scryfallId': exact['id'], 'scryfallSet': code,
              'collectorNumber': '2', 'name': 'Example Card', 'foil': True,
              'variation': 'Surge Foil' if treatment == 'surgefoil' else 'Galaxy Foil'}
        return row, exact, ck

    def test_exact_supported_suffixes_keep_independent_print_proof(self):
        for args in [('40K-SF', 'サージ・Foil', 'surgefoil'), ('UNF-GF', 'ギャラクシー・Foil', 'galaxyfoil')]:
            with self.subTest(args=args):
                row, exact, ck = self.rows(*args)
                identity, reason = hareruya_identity(row)
                self.assertEqual(reason, '')
                self.assertEqual(identity, (exact['set'], '2', args[2]))
                self.assertTrue(valid_print(row, ck, identity, exact))
                for key, value in [('name', 'Another Card'), ('collector_number', '3'), ('promo_types', ['textured'])]:
                    bad = {**exact, key: value}
                    self.assertFalse(valid_print(row, ck, identity, bad))

    def test_suffix_never_overrides_missing_or_wrong_treatment(self):
        for raw, tag in [('40K-SF', 'Foil'), ('40K-SF', 'ギャラクシー・Foil'), ('UNF-GF', 'サージ・Foil')]:
            row, _, _ = self.rows(raw, tag)
            self.assertEqual(hareruya_identity(row), (None, 'identityMismatch'))
        for raw in ['LTR-SF', '40K-GF', 'UNF-SF', 'MH1-RT']:
            row, _, _ = self.rows(raw)
            self.assertEqual(hareruya_identity(row), (None, 'setUnknown'))

    def test_original_bracket_and_collector_remain_required(self):
        row, _, _ = self.rows()
        row['variation'] = row['variation'].replace('[40K-SF]', '[40K]')
        self.assertEqual(hareruya_identity(row), (None, 'identityMismatch'))
        row, _, _ = self.rows()
        row['collectorNumber'] = '3'
        self.assertEqual(hareruya_identity(row), (None, 'identityMismatch'))

    def test_bulk_includes_only_supported_suffix_and_treatment_pairs(self):
        for args in [('40K-SF', 'サージ・Foil', 'surgefoil'), ('UNF-GF', 'ギャラクシー・Foil', 'galaxyfoil')]:
            row, exact, _ = self.rows(*args)
            original = copy.deepcopy(row)
            _, identities = build_proofs(iter([exact]), {'items': [row]}, '2026-12-10T02:03:07Z', 'fixture', '2026-12-10T00:00:00Z')
            self.assertIn(exact['id'], identities)
            self.assertEqual(row, original)
            row['variation'] = row['variation'].replace(args[1], 'Foil')
            resolutions, identities = build_proofs(iter([exact]), {'items': [row]}, '2026-12-10T02:03:07Z', 'fixture', '2026-12-10T00:00:00Z')
            self.assertEqual(identities, {})
            self.assertEqual(resolutions, {})


if __name__ == '__main__':
    unittest.main()
