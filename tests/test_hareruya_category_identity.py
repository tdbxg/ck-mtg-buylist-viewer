import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_category_identity import (category_descriptor, category_number,
    category_resolution_key, resolve_hareruya_category, category_pair_evidence,
    revalidate_category_evidence, ck_category_key, ck_category_finish,
    build_category_set_names, with_category_set_name)

AT = '2026-12-10T04:56:33+00:00'


class CategoryIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads((Path(__file__).parent / 'fixtures' /
                                   'hareruya_category_real.json').read_text())

    def fixture(self, product):
        return copy.deepcopy(next(x for x in self.fixtures if x['row']['productId'] == product))

    def proof(self, f):
        return category_pair_evidence(f['row'], f['ck'], f['official'], f['candidates'])

    def test_actual_snapshot_products_preserve_every_source_and_quote_field(self):
        for original in self.fixtures:
            with self.subTest(product=original['row']['productId']):
                f = copy.deepcopy(original)
                f['row'].update(buy={'EN': 300}, buyCapturedAt='2026-12-05T10:37:08+00:00')
                before = copy.deepcopy(f)
                evidence = self.proof(f)
                self.assertIsNotNone(evidence)
                self.assertTrue(revalidate_category_evidence(evidence, f['official'], f['candidates'],
                                                            row=f['row'], card=f['ck']))
                desc = category_descriptor(f['row'])
                entry = {category_resolution_key(f['row']): {'complete': True, 'checkedAt': AT,
                                                             'cards': f['candidates']}}
                result, reason = resolve_hareruya_category(f['row'], entry, AT)
                self.assertEqual(reason, '')
                self.assertEqual(result, ck_category_key(f['ck'], f['official']))
                self.assertEqual(result[2], desc['finish'])
                self.assertEqual(f, before)

    def test_full_current_group_is_required_not_one_saved_official_projection(self):
        f = self.fixture('99626')
        evidence = self.proof(f)
        self.assertIsNone(category_pair_evidence(f['row'], f['ck'], f['official']))
        self.assertFalse(revalidate_category_evidence(evidence, f['official']))
        rival = {**f['official'], 'id': 'different-physical-print', 'illustration_id': 'other-art'}
        self.assertIsNone(category_pair_evidence(f['row'], f['ck'], f['official'], f['candidates'] + [rival]))
        self.assertFalse(revalidate_category_evidence(evidence, f['official'], f['candidates'] + [rival]))

    def test_ce_and_ie_never_become_each_other_alpha_or_beta(self):
        for product in ('20113', '21187'):
            f = self.fixture(product)
            for wrong_set in ('lea', 'leb', 'ced' if f['official']['set'] == 'cei' else 'cei'):
                exact = {**f['official'], 'set': wrong_set}
                card = {**f['ck'], 'scryfallSet': wrong_set}
                self.assertIsNone(category_pair_evidence(f['row'], card, exact, [exact]))
            for change in ({'variation': ''}, {'edition': 'Collectors Ed Intl' if product == '20113' else 'Collectors Ed'},
                           {'foil': True}, {'ckName': 'White Knight'}):
                self.assertIsNone(category_pair_evidence(f['row'], {**f['ck'], **change}, f['official'], f['candidates']))

    def test_missing_number_requires_unique_physical_print_not_unique_price(self):
        f = self.fixture('20113')
        rival = {**f['official'], 'id': 'other-illustration', 'collector_number': '999'}
        self.assertIsNone(category_pair_evidence(f['row'], f['ck'], f['official'], [f['official'], rival]))
        for collector in ('999', '1a'):
            self.assertIsNone(category_pair_evidence({**f['row'], 'collectorNumber': collector},
                                                     f['ck'], f['official'], f['candidates']))

    def test_pw_prefix_is_preserved_and_cannot_be_joined_to_original_edition(self):
        f = self.fixture('99626')
        self.assertEqual(category_number('DST-0091', 'plst'), 'dst-91')
        self.assertEqual(category_number('DST-0091', 'dst'), '')
        self.assertEqual(ck_category_key(f['ck'], f['official']), ('plst', 'dst-91', 'nonfoil'))
        exact = {**f['official'], 'set': 'dst', 'collector_number': '91'}
        ck = {**f['ck'], 'scryfallSet': 'dst', 'collectorNumber': '91', 'edition': 'Darksteel'}
        self.assertIsNone(category_pair_evidence(f['row'], ck, exact, [exact]))
        for change in ({'collectorNumber': '91'}, {'collectorNumber': 'MRD-91'},
                       {'edition': 'Darksteel'}, {'variation': 'Foil - Cosmic'}, {'foil': True}):
            self.assertIsNone(category_pair_evidence(f['row'], {**f['ck'], **change}, f['official'], f['candidates']))

    def test_pw_full_string_source_set_name_is_required_for_every_extra_word(self):
        f = self.fixture('99626')
        name = f['official']['categoryOriginalSetName']
        self.assertEqual(ck_category_finish({**f['ck'], 'variation': name}, f['official']), 'nonfoil')
        for variation in (name + ' - Unknown Finish', 'Unknown Finish', 'Signed Special',
                          'Unknown - Non-Foil', 'Foil - Quantum', 'Dark Steel',
                          name + ' - Serial', 'Some ' + name):
            self.assertIsNone(ck_category_finish({**f['ck'], 'variation': variation}, f['official']))
        missing = {k: v for k, v in f['official'].items() if k != 'categoryOriginalSetName'}
        self.assertIsNone(ck_category_finish({**f['ck'], 'variation': name}, missing))
        self.assertEqual(ck_category_finish({**f['ck'], 'variation': ''}, missing), 'nonfoil')
        source = [{'set': 'dst', 'set_name': 'Darksteel'}, {'set': 'dst', 'set_name': 'Darksteel'}]
        names = build_category_set_names(source)
        self.assertEqual(with_category_set_name(missing, names)['categoryOriginalSetName'], 'Darksteel')
        ambiguous = build_category_set_names(source + [{'set': 'dst', 'set_name': 'Wrong Edition'}])
        self.assertNotIn('categoryOriginalSetName', with_category_set_name(f['official'], ambiguous))
        self.assertFalse(revalidate_category_evidence(self.proof(f), missing, [missing]))

    def test_playtest_symbol_and_exact_product_type_suffix_are_not_generic_aliases(self):
        for product in ('79848', '79813', '101836'):
            f = self.fixture(product)
            self.assertIsNotNone(self.proof(f))
            inverse = 'No PW Symbol - Not Tournament Legal' if f['official']['set'] == 'cmb1' else 'PW Symbol - Not Tournament Legal'
            self.assertIsNone(category_pair_evidence(f['row'], {**f['ck'], 'variation': inverse}, f['official'], f['candidates']))
            self.assertIsNone(category_pair_evidence(f['row'], {**f['ck'], 'ckName': f['official']['name'] + ' - Signed Test Card'}, f['official'], f['candidates']))
            self.assertIsNone(category_pair_evidence(f['row'], f['ck'], {**f['official'], 'promo_types': []},
                                                    [{**f['official'], 'promo_types': []}]))
            changed = {**f['row'], 'variation': f['row']['variation'].replace('エンブレムあり', 'エンブレムなし')}
            if changed != f['row']:
                self.assertIsNone(category_pair_evidence(changed, f['ck'], f['official'], f['candidates']))

    def test_mb2_collector_conflict_stays_rejected(self):
        f = self.fixture('79833')
        row = {**f['row'], 'name': 'Mox Poison(Play Test Card)', 'collectorNumber': '369',
               'variation': '【EN】(369)■エンブレムなし■《Mox Poison(Play Test Card)》[Mystery Booster Playtest Cards] 茶R'}
        exact = {**f['official'], 'id': '543ce1cc-5918-40bf-921c-855268d51356', 'set': 'mb2',
                 'name': 'Mox Poison', 'collector_number': '608'}
        ck = {**f['ck'], 'name': 'Mox Poison', 'ckName': 'Mox Poison', 'scryfallId': exact['id'],
              'scryfallSet': 'mb2', 'collectorNumber': '608', 'edition': 'Mystery Booster 2',
              'variation': 'Not Tournament Legal'}
        self.assertIsNone(category_pair_evidence(row, ck, exact, [exact]))

    def test_dbl_name_faces_number_range_and_finish_are_independent_dimensions(self):
        f = self.fixture('107404')
        self.assertIsNotNone(self.proof(f))
        for changes in ({'name': 'Other Card'}, {'collectorNumber': '105'}, {'foil': True},
                        {'set': 'DBL-VOW'}, {'variation': f['row']['variation'].replace('(104)', '(371)')}):
            self.assertIsNone(category_pair_evidence({**f['row'], **changes}, f['ck'], f['official'], f['candidates']))
        self.assertIsNone(ck_category_finish({**f['ck'], 'variation': 'Silver Screen Foil', 'foil': True}, f['official']))
        self.assertIsNone(category_pair_evidence(f['row'], f['ck'], {**f['official'], 'card_faces': []},
                                                [{**f['official'], 'card_faces': []}]))

    def test_current_source_and_saved_proof_changes_do_not_use_ordinary_fallback(self):
        f = self.fixture('99626')
        evidence = self.proof(f)
        for field, value in (('productId', 'different'), ('name', 'Other Card'), ('set', 'DST'),
                             ('collectorNumber', '92'), ('language', 'JP'), ('foil', True)):
            self.assertFalse(revalidate_category_evidence(evidence, f['official'], f['candidates'],
                              row={**f['row'], field: value}, card=f['ck']))
        bad = copy.deepcopy(evidence)
        bad['official']['collector_number'] = 'DST-92'
        self.assertFalse(revalidate_category_evidence(bad, f['official'], f['candidates']))
        for marker in ('■プロモスタンプ付■', '■Unknown■', ' Signed', '【JP】'):
            self.assertIsNone(category_descriptor({**f['row'], 'variation': f['row']['variation'] + marker}))

    def test_stale_incomplete_or_ambiguous_resolution_is_not_complete(self):
        f = self.fixture('20113')
        key = category_resolution_key(f['row'])
        for entry in ({}, {'complete': False, 'checkedAt': AT, 'cards': f['candidates']},
                      {'complete': True, 'checkedAt': '2026-11-01T00:00:00+00:00', 'cards': f['candidates']}):
            self.assertEqual(resolve_hareruya_category(f['row'], {key: entry}, AT)[1], 'identityMissing')
        rival = {**f['official'], 'id': 'another', 'collector_number': '99'}
        self.assertEqual(resolve_hareruya_category(f['row'], {key: {'complete': True, 'checkedAt': AT,
                             'cards': f['candidates'] + [rival]}}, AT)[1], 'ambiguousPrint')


if __name__ == '__main__':
    unittest.main()
