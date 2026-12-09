import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from token_print_identity import token_print_name_aliases
from build_hareruya_opportunities import build_catalog, hareruya_identity, valid_print
from hareruya_bulk_prints import build_proofs

AT = '2026-12-10T00:00:00+00:00'


class TokenPrintIdentityTests(unittest.TestCase):
    def setUp(self):
        self.card = {'id': 'exact-blood', 'name': 'Blood', 'set': 'sld', 'collector_number': '2180',
                     'lang': 'en', 'finishes': ['nonfoil', 'foil'], 'layout': 'token',
                     'type_line': 'Token Artifact — Blood', 'promo_types': []}
        self.row = {'productId': '183785', 'language': 'EN', 'name': 'Blood Token', 'set': 'SLD',
                    'collectorNumber': '2180', 'variation': '【EN】(2180)《血トークン/Blood Token》[SLD]',
                    'foil': False, 'buy': {'EN': 100}, 'buyCapturedAt': AT}
        self.ck = {'sku': 'SLD-2180', 'scryfallId': self.card['id'], 'name': 'Blood',
                   'scryfallSet': 'sld', 'collectorNumber': '2180', 'foil': False,
                   'ckUrl': 'https://www.cardkingdom.com/mtg/secret-lair/blood-token-2180',
                   'conditions': {'nm_price': 0.25, 'nm_qty': 2}, 'variation': '2180 - Non-Foil'}

    def test_only_explicit_token_evidence_adds_a_terminal_label(self):
        self.assertEqual(token_print_name_aliases(self.card), ['Blood Token'])
        for change in ({'layout': 'normal'}, {'type_line': 'Artifact — Blood'}, {'lang': 'ja'},
                       {'id': None}, {'collector_number': None}, {'set': None},
                       {'layout': 'double_faced_token', 'name': 'Blood // Food'}):
            self.assertEqual(token_print_name_aliases({**self.card, **change}), [])

    def test_bulk_retains_token_evidence_and_exact_price_identity(self):
        original = copy.deepcopy(self.row)
        resolutions, ids = build_proofs(iter([self.card]), {'items': [self.row]}, AT, 'official-bulk', AT)
        self.assertEqual(ids[self.card['id']]['layout'], 'token')
        self.assertEqual(ids[self.card['id']]['type_line'], self.card['type_line'])
        identity, reason = hareruya_identity(self.row, resolutions, AT)
        self.assertEqual((identity, reason), (('sld', '2180', 'nonfoil'), ''))
        self.assertTrue(valid_print(self.row, self.ck, identity, ids[self.card['id']]))
        catalog = build_catalog({'items': [self.row]}, {'cards': [self.ck], 'meta': {'capturedAt': AT}},
                                {'sourceAt': AT, 'base_code': 'USD', 'rates': {'JPY': 150}}, ids, {}, AT)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(catalog['items'][0]['ckRetailUsd'], 0.25)
        self.assertEqual(self.row, original)

    def test_ordinary_card_name_does_not_lose_a_token_word(self):
        ordinary = {**self.card, 'layout': 'normal', 'type_line': 'Creature — Vampire'}
        self.assertFalse(valid_print(self.row, self.ck, ('sld', '2180', 'nonfoil'), ordinary))
        self.assertEqual(token_print_name_aliases({**ordinary, 'name': 'Token Collector'}), [])
        for name in ('Blood Tokens', 'Token Blood', 'Blood Token // Unknown', 'Food Token'):
            row = {**self.row, 'name': name, 'variation': f'【EN】(2180)《{name}》[SLD]'}
            self.assertFalse(valid_print(row, self.ck, ('sld', '2180', 'nonfoil'), self.card))

    def test_token_alias_does_not_override_set_number_id_language_or_finish(self):
        for change in ({'set': 'slp'}, {'collector_number': '2181'}, {'id': 'another-print'},
                       {'lang': 'ja'}, {'finishes': ['foil']}):
            self.assertFalse(valid_print(self.row, self.ck, ('sld', '2180', 'nonfoil'), {**self.card, **change}))

    def test_token_flavor_pair_still_requires_every_official_name(self):
        exact = {**self.card, 'flavor_name': 'Official Alternate'}
        row = {**self.row, 'variation': '【EN】(2180)《Official Alternate》//《血/Blood Token》[SLD]'}
        self.assertTrue(valid_print(row, self.ck, ('sld', '2180', 'nonfoil'), exact))
        for title in ('【EN】(2180)《Unknown Alternate》//《血/Blood Token》[SLD]',
                      '【EN】(2180)《Official Alternate》//《血/Food Token》[SLD]'):
            self.assertFalse(valid_print({**row, 'variation': title}, self.ck, ('sld', '2180', 'nonfoil'), exact))

    def test_identical_reversible_token_art_requires_both_token_oracle_proofs(self):
        from token_print_identity import token_print_evidence
        face = {'name': 'Mechtitan', 'oracle_id': 'mechtitan-rules', 'layout': 'token',
                'type_line': 'Token Legendary Artifact Creature — Construct'}
        exact = {**self.card, 'name': 'Mechtitan // Mechtitan', 'layout': 'reversible_card',
                 'type_line': None, 'card_faces': [face, dict(face)]}
        self.assertEqual(token_print_name_aliases(exact), ['Mechtitan Token'])
        self.assertEqual(len(token_print_evidence(exact)['faces']), 2)
        for change in ({'oracle_id': 'another-rules-card'}, {'oracle_id': None}, {'name': 'Other'},
                       {'layout': 'normal'}, {'type_line': 'Legendary Creature — Construct'}):
            self.assertEqual(token_print_name_aliases({**exact, 'card_faces': [face, {**face, **change}]}), [])
        self.assertEqual(token_print_name_aliases({**exact, 'name': 'Mechtitan // Other'}), [])
        self.assertEqual(token_print_name_aliases({**exact, 'card_faces': [face]}), [])

    def test_missing_number_still_needs_one_exact_token_print(self):
        row = {**self.row, 'collectorNumber': '', 'variation': '【EN】《血トークン/Blood Token》[SLD]'}
        cards = [self.card, {**self.card, 'id': 'second-blood', 'collector_number': '2181'}]
        proofs, _ = build_proofs(iter(cards), {'items': [row]}, AT, 'official-bulk', AT)
        self.assertEqual(hareruya_identity(row, proofs, AT)[1], 'ambiguousPrint')

    def test_whole_ascii_name_with_japanese_token_label_needs_official_token_proof(self):
        from hareruya_titles import title_names, repair_stored_title_names
        title = '【EN】(2180)《Bloodトークン》[SLD]'
        self.assertEqual(title_names(title, 'EN')['name'], 'Blood Token')
        row = {**self.row, 'name': title, 'variation': title}
        before = copy.deepcopy(row)
        repaired = repair_stored_title_names(row)
        self.assertEqual(repaired['name'], 'Blood Token')
        self.assertEqual(repaired['variation'], title)
        self.assertEqual(repaired['sourceName'], title)
        self.assertEqual(row, before)
        self.assertTrue(valid_print(row, self.ck, ('sld', '2180', 'nonfoil'), self.card))
        # A real non-token whose name happens to end in Token cannot receive
        # this explicitly token-labelled shop quote, even if strings match.
        ordinary = {**self.card, 'name': 'Blood Token', 'layout': 'normal', 'type_line': 'Artifact'}
        self.assertFalse(valid_print(row, self.ck, ('sld', '2180', 'nonfoil'), ordinary))
        for changed in ({'lang': 'ja'}, {'set': 'slp'}, {'collector_number': '2181'}, {'finishes': ['foil']}):
            self.assertFalse(valid_print(row, self.ck, ('sld', '2180', 'nonfoil'), {**self.card, **changed}))

    def test_japanese_token_label_is_not_general_japanese_name_normalization(self):
        from hareruya_titles import title_names
        for title in ('【EN】《血トークン》[SLD]', '【EN】《Blood日本語トークン》[SLD]',
                      '【EN】《Bloodトークン注記》[SLD]', '【JP】《Bloodトークン》[SLD]',
                      '《Bloodトークン》[SLD]', '【EN】《血/Bloodトークン》[SLD]',
                      '【EN】《123トークン》[SLD]', '【EN】《Blood Token》//《未知トークン》[SLD]'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                title_names(title, 'EN')


if __name__ == '__main__': unittest.main()
