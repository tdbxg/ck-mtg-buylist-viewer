import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import hareruya_sld_product_identity as helper

FIXTURE = json.loads((ROOT / 'tests/fixtures/hareruya_sld_product_real.json').read_text())


class PinnedSLDTests(unittest.TestCase):
    def test_real_twenty_source_bindings_nineteen_observed_ck_skus(self):
        count = 0
        for item in FIXTURE['records']:
            before = copy.deepcopy(item)
            proofs = helper.build_sld_exact_proofs(item['officialGroup'])
            self.assertEqual(len(proofs), 1)
            proof = next(iter(proofs.values()))
            self.assertEqual(helper.sld_exact_source_evidence(item['source'], proof)['finish'], item['finish'])
            for ck in item['ck']:
                evidence = helper.sld_exact_pair_evidence(item['source'], ck, proof)
                self.assertTrue(evidence)
                self.assertTrue(helper.revalidate_sld_exact_evidence(evidence, proof, item['source'], ck))
                self.assertFalse(helper.revalidate_sld_exact_evidence(evidence, proof))
                count += 1
            self.assertEqual(item, before)
        self.assertEqual(count, 19)
        self.assertEqual([r['productId'] for r in FIXTURE['records'] if not r['ck']], ['189853'])

    def test_all_source_fields_and_styles_must_remain_bound(self):
        for item in FIXTURE['records']:
            proof = next(iter(helper.build_sld_exact_proofs(item['officialGroup']).values()))
            for field in helper.sld_exact_source_fields(proof):
                with self.subTest(pid=item['productId'], field=field):
                    row = copy.deepcopy(item['source'])
                    row[field] = not row[field] if type(row.get(field)) is bool else 'contradictory'
                    self.assertIsNone(helper.sld_exact_source_evidence(row, proof))
            for marker in (' Cosmic', ' Silver', '【シリアル】', '■未知の処理■'):
                row = {**item['source'], 'variation': item['source']['variation'] + marker}
                self.assertIsNone(helper.sld_exact_source_evidence(row, proof))

    def test_complete_current_official_number_group_and_physical_fields(self):
        for item in FIXTURE['records']:
            exact = item['officialGroup'][0]
            for field in ('name', 'lang', 'collector_number', 'oracle_id', 'illustration_id', 'frame',
                          'border_color', 'full_art', 'textless', 'digital', 'oversized', 'finishes',
                          'layout', 'type_line', 'promo_types', 'frame_effects'):
                mutated = copy.deepcopy(exact)
                mutated[field] = 'unknown' if not isinstance(mutated.get(field), list) else ['unknown']
                self.assertNotIn(exact['id'], helper.build_sld_exact_proofs([mutated]))
            for suffix in ('', 'a', '★', '-unknown'):
                rival = {**exact, 'id': 'rival', 'name': 'Different name',
                         'collector_number': exact['collector_number'] + suffix}
                self.assertNotIn(exact['id'], helper.build_sld_exact_proofs([exact, rival]))
            self.assertNotIn(exact['id'], helper.build_sld_exact_proofs([]))

    def test_current_ck_finish_identity_and_unknown_competitors(self):
        for item in FIXTURE['records']:
            if not item['ck']:
                continue
            proofs = helper.build_sld_exact_proofs(item['officialGroup'])
            sid, proof = next(iter(proofs.items()))
            ck = item['ck'][0]
            self.assertEqual(helper.sld_exact_ck_claims(ck, proofs), [(sid, 'target')])
            for field in ('scryfallId', 'scryfallSet', 'collectorNumber', 'name', 'ckName', 'edition', 'variation', 'foil'):
                mutated = {**ck, field: not ck[field] if type(ck.get(field)) is bool else 'unknown'}
                self.assertFalse(helper.ck_sld_exact_matches(mutated, proof))
                self.assertEqual(helper.sld_exact_ck_claims(mutated, proofs), [(sid, 'unknown')])
            for suffix in (' - Signed', ' - Serialized', ' - Cosmic', ' - Silver'):
                self.assertFalse(helper.ck_sld_exact_matches({**ck, 'variation': ck['variation'] + suffix}, proof))

    def test_deadpool_normal_and_foil_are_distinct_quotes_on_same_sid(self):
        rows = {r['productId']: r for r in FIXTURE['records']}
        nonfoil, foil = rows['189847'], rows['189852']
        proof = next(iter(helper.build_sld_exact_proofs(nonfoil['officialGroup']).values()))
        self.assertIsNone(helper.sld_exact_pair_evidence(nonfoil['source'], foil['ck'][0], proof))
        self.assertIsNone(helper.sld_exact_pair_evidence(foil['source'], nonfoil['ck'][0], proof))
        self.assertEqual(helper.sld_product_number('IFIYW-01'), 'IFIYW-1')
        self.assertNotEqual(helper.sld_product_number('IFIYW-01'), helper.sld_product_number('1'))
        self.assertEqual(helper.sld_product_number('IFIYW-1a'), '')

    def test_old_twenty_three_proofs_are_byte_equivalent(self):
        from hareruya_sld_exact_identity import build_sld_exact_proofs, sld_exact_pair_evidence
        old = json.loads((ROOT/'tests/fixtures/hareruya_sld_exact_real.json').read_text())
        for item in old['records']:
            original = build_sld_exact_proofs(item['officialGroup'])
            current = helper.build_sld_exact_proofs(item['officialGroup'])
            self.assertEqual(current, original)
            proof = next(iter(original.values()))
            self.assertEqual(helper.sld_exact_pair_evidence(item['source'], item['ck'], proof),
                             sld_exact_pair_evidence(item['source'], item['ck'], proof))


if __name__ == '__main__':
    unittest.main()
