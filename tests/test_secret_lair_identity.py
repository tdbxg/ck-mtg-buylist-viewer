import copy
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from secret_lair_identity import (embedded_print, incompatible_promo,
                                  printed_name_aliases, with_secret_lair_aliases,
                                  official_variation_aliases, strip_official_variation_names)


class SecretLairIdentityTests(unittest.TestCase):
    def setUp(self):
        self.ub = {'id': 'sld-rick', 'oracle_id': 'same-card', 'set': 'sld',
                   'collector_number': '143', 'lang': 'en',
                   'name': "Greymond, Avacyn's Stalwart", 'printed_name': 'Rick, Steadfast Leader',
                   'finishes': ['nonfoil'], 'scryfall_uri': 'https://scryfall.com/card/sld/143'}
        self.uw = {**self.ub, 'id': 'slx-greymond', 'set': 'slx', 'collector_number': '18'}
        self.uw.pop('printed_name')

    def test_exact_printed_english_name_and_pair(self):
        names = printed_name_aliases(self.ub)
        self.assertIn('Rick, Steadfast Leader', names)
        self.assertIn("Greymond, Avacyn's Stalwart // Rick, Steadfast Leader", names)
        self.assertEqual(printed_name_aliases({**self.ub, 'lang': 'ja'}), [])

    def test_same_oracle_pair_does_not_change_physical_print(self):
        originals = copy.deepcopy([self.uw, self.ub])
        result = list(with_secret_lair_aliases(originals))
        card = next(r for r in result if r['set'] == 'slx')
        self.assertEqual((card['set'], card['collector_number'], card['id'], card['finishes']),
                         ('slx', '18', 'slx-greymond', ['nonfoil']))
        self.assertIn("Greymond, Avacyn's Stalwart // Rick, Steadfast Leader", printed_name_aliases(card))
        self.assertNotIn('Rick, Steadfast Leader', printed_name_aliases(card))
        self.assertEqual(originals, [self.uw, self.ub])

    def test_oracle_or_canonical_or_language_conflict_never_makes_alias(self):
        for change in ({'oracle_id': 'other'}, {'name': 'Wrong Name'}, {'lang': 'ja'}, {'set': 'slp'}):
            result = list(with_secret_lair_aliases([self.uw, {**self.ub, **change}]))
            self.assertEqual(printed_name_aliases(result[0]), [])

    def test_family_codes_remain_distinct(self):
        rows = [{**self.uw, 'set': code} for code in ('slp', 'slz', 'slc', 'slu', 'sld')]
        result = list(with_secret_lair_aliases([*rows, self.ub]))
        self.assertEqual([r['set'] for r in result[:5]], ['slp', 'slz', 'slc', 'slu', 'sld'])
        self.assertTrue(all(not r.get('secretLairAliasEvidence') for r in result[:5]))

    def test_bounded_nonfamily_target_requires_same_oracle_proof_and_keeps_print(self):
        source = {**self.ub, 'name': 'Baldin, Century Herdmaster', 'printed_name': 'E. Honda, Sumo Champion'}
        target = {**self.uw, 'id': 'tdc-baldin', 'set': 'tdc', 'collector_number': '110',
                  'name': source['name'], 'finishes': ['nonfoil']}
        self.assertEqual(printed_name_aliases(list(with_secret_lair_aliases([source, target]))[0]), [])
        rows = list(with_secret_lair_aliases([source, target], alias_targets={('tdc', target['name'])}))
        proven = next(row for row in rows if row['set'] == 'tdc')
        self.assertIn('Baldin, Century Herdmaster // E. Honda, Sumo Champion', printed_name_aliases(proven))
        self.assertNotIn('E. Honda, Sumo Champion', printed_name_aliases(proven))
        self.assertEqual((proven['id'], proven['set'], proven['collector_number'], proven['finishes']),
                         ('tdc-baldin', 'tdc', '110', ['nonfoil']))
        self.assertEqual(printed_name_aliases({**proven, 'id': 'wrong-print'}), [])
        self.assertEqual(printed_name_aliases({**proven, 'set': 'wrong-set'}), [])
        self.assertEqual(printed_name_aliases({**proven, 'oracle_id': 'wrong-oracle'}), [])

    def test_only_requested_nonfamily_records_are_buffered(self):
        def stream():
            yield {'id': 'other', 'set': 'abc', 'name': 'Other'}
            raise RuntimeError('later records not consumed yet')
        iterator = with_secret_lair_aliases(stream(), alias_targets={('tdc', 'Baldin')})
        self.assertEqual(next(iterator)['id'], 'other')
        with self.assertRaises(RuntimeError): next(iterator)

    def test_double_face_alias_requires_every_ordered_face(self):
        source = {**self.ub, 'name': 'Casal Front // Casal Back', 'printed_name': None,
                  'card_faces': [{'name': 'Casal Front', 'printed_name': 'Doric Front'},
                                 {'name': 'Casal Back', 'printed_name': 'Doric Back'}]}
        target = {**self.uw, 'name': source['name']}
        result = list(with_secret_lair_aliases([source, target]))
        self.assertIn('Doric Front // Doric Back', printed_name_aliases(result[0]))
        self.assertIn('Casal Front // Casal Back // Doric Front // Doric Back', printed_name_aliases(result[1]))
        self.assertNotIn('Casal Front // Casal Back // Doric Back // Doric Front', printed_name_aliases(result[1]))
        incomplete = {**source, 'card_faces': [source['card_faces'][0], {'name': 'Casal Back'}]}
        self.assertEqual(printed_name_aliases(incomplete), [])
        self.assertEqual(printed_name_aliases(list(with_secret_lair_aliases([incomplete, target]))[1]), [])

    def test_all_official_face_flavors_preserve_order_and_both_canonical_faces(self):
        card = {**self.ub, 'name': 'Front // Back', 'printed_name': None,
                'card_faces': [{'name': 'Front', 'flavor_name': 'Flavor Front'},
                               {'name': 'Back', 'flavor_name': 'Flavor Back'}]}
        names = printed_name_aliases(card)
        self.assertIn('Flavor Front // Flavor Back // Front // Back', names)
        self.assertNotIn('Flavor Front // Flavor Back // Front', names)
        self.assertNotIn('Flavor Back // Flavor Front // Front // Back', names)
        self.assertNotIn('Flavor Front // Unknown // Front // Back', names)

    def test_reversible_same_name_card_keeps_both_printed_flavors(self):
        card = {**self.ub, 'name': 'Birds of Paradise // Birds of Paradise', 'printed_name': None,
                'card_faces': [{'name': 'Birds of Paradise', 'flavor_name': 'African Swallow'},
                               {'name': 'Birds of Paradise', 'flavor_name': 'European Swallow'}]}
        names = printed_name_aliases(card)
        self.assertIn('African Swallow // European Swallow // Birds of Paradise', names)
        self.assertNotIn('African Swallow // Wrong Swallow // Birds of Paradise', names)

    def test_embedded_reprint_set_is_explicit_and_keeps_source_fields(self):
        row = {'set': 'SLD', 'variation': '【EN】【Foil】(NCC-382)《稲妻のすね当て/Lightning Greaves》[SLD]',
               'collectorNumber': '', 'buyCapturedAt': 'original-time', 'buy': {'EN': 1234}}
        before = copy.deepcopy(row)
        self.assertEqual(embedded_print(row), ('ncc', '382'))
        self.assertEqual(row, before)
        self.assertIsNone(embedded_print({**row, 'set': 'SLP'}))

    def test_embedded_number_conflicts_fail(self):
        base = {'set': 'SLD', 'variation': '【EN】(NCC-382)《Example》[SLD]', 'collectorNumber': ''}
        for change in ({'collectorNumber': '383'}, {'variation': '【EN】(NCC-382)(CMM-3)《Example》[SLD]'},
                       {'variation': '【EN】(NCC-382)(123)《Example》[SLD]'},
                       {'variation': '【EN】(SLP-382)《Example》[SLD]'}, {'variation': '【EN】(NCC-382)《Example》[SLP]'}):
            with self.assertRaises(ValueError): embedded_print({**base, **change})
        self.assertIsNone(embedded_print({**base, 'variation': '【EN】《Example (NCC-382)》[SLD]'}))
        self.assertEqual(embedded_print({**base, 'collectorNumber': '0382'}), ('ncc', '382'))

    def test_nonfoil_treatment_only_exceptions(self):
        pattern = re.compile('galaxy|surge|serial|signed|prerelease', re.I)
        card = {**self.ub, 'finishes': ['nonfoil', 'foil'], 'promo_types': ['galaxyfoil']}
        self.assertFalse(incompatible_promo(card, 'nonfoil', pattern))
        self.assertTrue(incompatible_promo(card, 'foil', pattern))
        for change in ({'promo_types': ['serialized']}, {'promo_types': ['signed']},
                       {'promo_types': ['prerelease']}, {'finishes': ['foil']}, {'set': 'other'}, {'lang': 'ja'}):
            self.assertTrue(incompatible_promo({**card, **change}, 'nonfoil', pattern))

    def test_variation_aliases_only_use_exact_english_printed_fields(self):
        card = {**self.ub, 'name': 'Canonical Galaxy', 'flavor_name': 'Stampeding Brutes',
                'printed_name': 'Galaxy Sword', 'card_faces': [{'name': 'Canonical Stamp',
                    'printed_name': 'Official Face', 'flavor_name': 'Official Flavor'}],
                'secretLairAliasEvidence': [{'printedName': 'Unrelated Alias'}]}
        self.assertEqual(set(official_variation_aliases(card)),
                         {'Stampeding Brutes', 'Galaxy Sword', 'Official Face', 'Official Flavor'})
        self.assertEqual(official_variation_aliases({**card, 'lang': 'ja'}), [])
        self.assertEqual(official_variation_aliases(None), [])

    def test_variation_alias_mask_preserves_real_treatment_and_word_boundaries(self):
        from build_hareruya_opportunities import SPECIAL
        aliases = ['Galaxy Sword', 'Stampeding Brutes']
        for variation in ('2817 - Galaxy Sword - Foil', '2370 - Stampeding Brutes - Non-Foil'):
            self.assertFalse(SPECIAL.search(strip_official_variation_names(variation, aliases)))
        for variation in ('2817 - Galaxy Sword - Galaxy Foil', '2370 - Stampeding Brutes - Foil Stamped',
                          '2370 - Stampeding Brutes - Serialized', '2817 - SuperGalaxy Sword - Foil',
                          '2817 - Galaxy Swordsmith - Foil'):
            self.assertTrue(SPECIAL.search(strip_official_variation_names(variation, aliases)))
        self.assertEqual(strip_official_variation_names('Galaxy Sword Extended', ['Galaxy Sword', 'Galaxy Sword Extended']), ' ')
        self.assertEqual(strip_official_variation_names('Galaxy Sword', []), 'Galaxy Sword')


if __name__ == '__main__': unittest.main()
