import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_sld_exact_identity import (build_sld_exact_proofs, ck_sld_exact_matches,
    sld_exact_pair_evidence, sld_exact_source_evidence, sld_exact_ck_claims,
    revalidate_sld_exact_evidence, resolve_sld_exact, sld_exact_resolution_key)

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/hareruya_sld_exact_real.json').read_text())


class SLDExactIdentityTests(unittest.TestCase):
    def proof(self, record):
        return build_sld_exact_proofs(record['officialGroup'], 'sha256:official',
                                     FIXTURE['officialSourceAt'])[record['ck']['scryfallId']]

    def test_real_23_preserve_all_source_fields_and_current_binding(self):
        self.assertEqual(len(FIXTURE['records']), 23)
        for record in FIXTURE['records']:
            with self.subTest(productId=record['productId']):
                before = copy.deepcopy(record)
                proof = self.proof(record)
                evidence = sld_exact_pair_evidence(record['source'], record['ck'], proof)
                self.assertIsNotNone(evidence)
                self.assertTrue(revalidate_sld_exact_evidence(evidence, proof, record['source'], record['ck']))
                self.assertFalse(revalidate_sld_exact_evidence(evidence, proof))
                self.assertEqual(record, before)
                self.assertEqual(evidence['ckSource']['sku'], record['ck']['sku'])
                self.assertNotIn('conditions', evidence['ckSource'])

    def test_full_number_group_counts_rivals_before_name_frame_or_finish(self):
        for record in FIXTURE['records']:
            exact = next(c for c in record['officialGroup'] if c['id'] == record['ck']['scryfallId'])
            for field, value in [('name', 'Another Card'), ('oracle_id', 'another-oracle'),
                                 ('illustration_id', 'another-art'), ('frame', '1997'),
                                 ('border_color', 'white'), ('finishes', ['nonfoil']),
                                 ('collector_number', str(int(exact['collector_number'].rstrip('★'))) + 'a')]:
                with self.subTest(pid=record['productId'], field=field):
                    rival = {**copy.deepcopy(exact), 'id': 'distinct-physical-rival', field: value}
                    self.assertNotIn(exact['id'], build_sld_exact_proofs([*record['officialGroup'], rival]))

    def test_missing_physical_fields_and_foreign_records_cannot_prove(self):
        for record in FIXTURE['records']:
            for field, value in [('oracle_id', ''), ('illustration_id', ''), ('frame', ''),
                                 ('border_color', ''), ('digital', None), ('digital', True),
                                 ('oversized', True), ('full_art', None), ('textless', None),
                                 ('lang', 'ph'), ('lang', 'es')]:
                cards = copy.deepcopy(record['officialGroup'])
                for card in cards:
                    if card['id'] == record['ck']['scryfallId']:
                        card[field] = value
                with self.subTest(pid=record['productId'], field=field, value=value):
                    self.assertNotIn(record['ck']['scryfallId'], build_sld_exact_proofs(cards))

    def test_source_title_markers_name_number_and_language_are_independent(self):
        for record in FIXTURE['records']:
            proof = self.proof(record)
            original = record['source']
            changed = [dict(original, language='JP'), dict(original, set='SLZ'),
                       dict(original, foil=False), dict(original, name='Another Card'),
                       dict(original, collectorNumber='99999'),
                       dict(original, variation=original['variation'] + ' Cosmic'),
                       dict(original, variation=original['variation'] + '■Unknown■'),
                       dict(original, variation=original['variation'].replace('【EN】', '【JP】'))]
            for index, row in enumerate(changed):
                with self.subTest(pid=record['productId'], mutation=index):
                    self.assertIsNone(sld_exact_pair_evidence(row, record['ck'], proof))

    def test_ck_exact_physical_binding_and_full_finish_grammar(self):
        for record in FIXTURE['records']:
            proof = self.proof(record)
            for field, value in [('sku', ''), ('name', 'Another Card'), ('ckName', ''),
                                 ('ckName', 'Another Card'), ('edition', 'Secret Lair: Spanish'),
                                 ('scryfallId', 'some-other-valid-id'), ('scryfallSet', 'slz'),
                                 ('collectorNumber', '99999'), ('foil', False),
                                 ('variation', record['ck']['variation'] + ' - Cosmic'),
                                 ('variation', record['ck']['variation'] + ' - Signed'),
                                 ('variation', 'Foil'), ('variation', '')]:
                with self.subTest(pid=record['productId'], field=field):
                    self.assertFalse(ck_sld_exact_matches({**record['ck'], field: value}, proof))

    def test_unknown_ck_claims_survive_wrong_sid_set_and_number_filters(self):
        for record in FIXTURE['records']:
            proof = self.proof(record)
            sid = record['ck']['scryfallId']
            proofs = {sid: proof}
            self.assertEqual(sld_exact_ck_claims(record['ck'], proofs), [(sid, 'target')])
            for mutation in ({'scryfallId': 'another-real-sid'}, {'scryfallSet': 'wrong'},
                             {'collectorNumber': '99999'}, {'variation': 'Unknown Finish'}, {'foil': False}):
                with self.subTest(pid=record['productId'], mutation=mutation):
                    self.assertEqual(sld_exact_ck_claims({**record['ck'], **mutation}, proofs), [(sid, 'unknown')])
            for card in record['allCK']:
                if card['foil'] is False:
                    self.assertEqual(sld_exact_ck_claims(card, proofs), [])
                    self.assertEqual(sld_exact_ck_claims({**card, 'variation': 'Unknown'}, proofs), [(sid, 'unknown')])

    def test_product_bound_styles_are_explicit_and_not_global_relaxation(self):
        observed = []
        for record in FIXTURE['records']:
            proof = self.proof(record)
            evidence = sld_exact_pair_evidence(record['source'], record['ck'], proof)
            if evidence['styleDifferences']:
                observed.append(record['productId'])
                self.assertTrue(evidence['styleDifferences'][0]['productEvidence']['sourceUrl'].startswith('https://'))
                self.assertEqual(evidence['styleDifferences'][0]['sourceStyle'], 'ボーダーレス')
            row = dict(record['source'], variation=record['source']['variation'] + '■ショーケース■')
            if 'showcase' not in proof['targetIdentity']['frame_effects']:
                self.assertIsNone(sld_exact_source_evidence(row, proof))
        self.assertEqual(len(observed), 7)
        for record in FIXTURE['records']:
            if record['kind'] == 'uniqueMSCHFGoldEtched':
                cards = copy.deepcopy(record['officialGroup'])
                cards[0]['collector_number'] = '9999'
                self.assertEqual(build_sld_exact_proofs(cards), {})

    def test_revalidation_requires_current_independent_records_and_no_proof_tampering(self):
        for record in FIXTURE['records']:
            proof = self.proof(record)
            evidence = sld_exact_pair_evidence(record['source'], record['ck'], proof)
            changed = copy.deepcopy(evidence)
            changed['proof']['targetIdentity']['frame'] = '1997'
            self.assertFalse(revalidate_sld_exact_evidence(changed, proof, record['source'], record['ck']))
            self.assertFalse(revalidate_sld_exact_evidence(evidence, None, record['source'], record['ck']))
            self.assertFalse(revalidate_sld_exact_evidence(evidence, proof, dict(record['source'], name='wrong'), record['ck']))
            self.assertFalse(revalidate_sld_exact_evidence(evidence, proof, record['source'], dict(record['ck'], variation='Unknown')))
            current = build_sld_exact_proofs(record['officialGroup'], 'other-independent-source', FIXTURE['officialSourceAt'])[record['ck']['scryfallId']]
            self.assertTrue(revalidate_sld_exact_evidence(evidence, current, record['source'], record['ck']))

    def test_resolution_requires_complete_fresh_group(self):
        for record in FIXTURE['records']:
            key = sld_exact_resolution_key(record['source'])
            entry = {'complete': True, 'checkedAt': FIXTURE['officialSourceAt'], 'cards': record['officialGroup']}
            result = resolve_sld_exact(record['source'], {key: entry}, '2026-12-10T11:55:06+00:00')
            self.assertEqual(result[1], '')
            self.assertEqual(result[0][1], record['ck']['collectorNumber'].lstrip('0').replace('★', '*'))
            self.assertEqual(resolve_sld_exact(record['source'], {key: {**entry, 'complete': False}}, '2026-12-10T11:55:06+00:00'), (None, 'identityMissing'))
            self.assertEqual(resolve_sld_exact(record['source'], {key: entry}, '2027-01-10T11:55:06+00:00'), (None, 'identityMissing'))


if __name__ == '__main__':
    unittest.main()
