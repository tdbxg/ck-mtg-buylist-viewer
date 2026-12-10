import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from print_treatments import (SUPPORTED_TREATMENTS, HARERUYA_TAGS, hareruya_treatment,
                              ck_treatment, official_treatment_supported, scryfall_finish, ck_print_number_conflict,
                              EXPLICIT_NAMED_TREATMENTS, STRICT_NAMED_TREATMENTS,
                              PRODUCT_PROVEN_TREATMENTS)


class TreatmentTests(unittest.TestCase):
    def exact(self, **updates):
        return {'id': 'sid', 'name': 'Example', 'lang': 'en', 'set': 'sld',
                'collector_number': '1', 'finishes': ['nonfoil', 'foil', 'etched'],
                'promo_types': [], **updates}

    def new_finish_case(self, treatment):
        tag, marker, promos, style = {
            'firstplacefoil': ('ファーストプレイス・Foil', 'First-Place Foil', ['firstplacefoil', 'boxtopper'], ''),
            'fracturefoil': ('フラクチャー・Foil', 'Japan Showcase Fracture Foil', ['fracturefoil', 'japanshowcase'], '■ショーケース■'),
            'manafoil': ('マナ・Foil', 'Borderless Mana Foil', ['manafoil', 'boosterfun'], '■ボーダーレス■'),
            'chocobotrackfoil': ('チョコボトラック・Foil', 'Chocobo Track Foil', ['chocobotrackfoil', 'universesbeyond', 'ffxiv'], '■ボーダーレス■'),
            'oilslick': ('オイルスリック・Foil', 'Oil Slick', ['oilslick', 'raisedfoil'], ''),
            'emblemfoil': ('ロゴ入り版・Foil', 'Emblem Foil', ['embossed', 'universesbeyond', 'boosterfun'], '■ボーダーレス■'),
            'facetfoil': ('ファセット・Foil', 'Borderless Facet Foil', ['facetfoil'], '■ボーダーレス■'),
            'dragonscalefoil': ('ドラゴンスケイル・Foil', 'Dragonscale Foil', ['dragonscalefoil', 'boosterfun'], '■ボーダーレス■'),
            'cosmicfoil': ('コズミック・Foil', 'Textless Cosmic Foil', ['cosmicfoil', 'headliner'], '■テキストレス■'),
            'singularityfoil': ('シンギュラリティ・Foil', 'Textless Singularity Foil', ['singularityfoil', 'headliner', 'poster'], '■テキストレス■'),
        }[treatment]
        exact = self.exact(set='abc', collector_number='123', finishes=['foil'],
                           promo_types=promos, digital=False, oversized=False,
                           frame_effects=['showcase'] if treatment == 'fracturefoil' else [],
                           border_color='borderless' if treatment in ('manafoil', 'chocobotrackfoil', 'facetfoil', 'emblemfoil', 'dragonscalefoil') else 'black',
                           full_art=False, textless=treatment in ('cosmicfoil', 'singularityfoil'))
        if treatment == 'emblemfoil':
            exact['set'] = 'rex'
        card = {'sku': 'example', 'name': 'Example', 'ckName': 'Example', 'foil': True,
                'scryfallId': 'sid', 'scryfallSet': exact['set'], 'collectorNumber': '123',
                'variation': '0123 - ' + marker}
        return f'【EN】【{tag}】(123){style}《Example》[ABC-BF] 青R', card, exact

    def test_new_explicit_finishes_require_current_official_identity(self):
        for treatment in sorted(EXPLICIT_NAMED_TREATMENTS):
            title, card, exact = self.new_finish_case(treatment)
            self.assertEqual(hareruya_treatment(title), treatment)
            self.assertEqual(ck_treatment(card, exact), treatment)
            self.assertTrue(official_treatment_supported(exact, treatment))
            self.assertFalse(official_treatment_supported(exact, 'foil'))
            self.assertIsNone(ck_treatment(card), treatment)
            for bad in ({**card, 'scryfallId': 'other'}, {**card, 'scryfallSet': 'other'},
                        {**card, 'collectorNumber': '124'}, {**card, 'ckName': 'Other'},
                        {**card, 'name': 'Other'}, {**card, 'foil': False},
                        {**card, 'edition': 'Japanese Variants'}, {**card, 'edition': 'Foreign'}):
                self.assertIsNone(ck_treatment(bad, exact), bad)

    def test_new_finish_unknown_extra_and_serialized_markers_do_not_disappear(self):
        for treatment in sorted(EXPLICIT_NAMED_TREATMENTS):
            title, card, exact = self.new_finish_case(treatment)
            for suffix in (' Signed', ' 12/500', ' - Quantum', ' - Surge Foil', ' - Japanese', ' - Foil'):
                self.assertIsNone(ck_treatment({**card, 'variation': card['variation'] + suffix}, exact))
            for suffix in (' Signed', ' 12/500', ' Quantum', '(シリアル入り)', '■未知■'):
                self.assertIsNone(heru := hareruya_treatment(title + suffix), (treatment, suffix, heru))
            self.assertIsNone(hareruya_treatment(title.replace('【EN】', '【JP】')))
            self.assertIsNone(hareruya_treatment(title.replace('【EN】', '【EN】【Foil】')))
            self.assertIsNone(ck_treatment({**card, 'variation': card['variation'].replace('0123', '0124')}, exact))
            for bad in ({**exact, 'promo_types': []}, {**exact, 'digital': True},
                        {**exact, 'finishes': ['nonfoil']}, {**exact, 'lang': 'ja'},
                        {**exact, 'promo_types': exact['promo_types'] + ['serialized']},
                        {**exact, 'promo_types': exact['promo_types'] + ['unknownFinish']}):
                self.assertFalse(official_treatment_supported(bad, treatment), bad)

    def test_new_finish_frame_descriptions_are_corroborated(self):
        for treatment in ('fracturefoil', 'manafoil'):
            _, card, exact = self.new_finish_case(treatment)
            bad = {**exact, 'promo_types': [treatment], 'frame_effects': [], 'border_color': 'black'}
            self.assertIsNone(ck_treatment(card, bad))
        _, card, exact = self.new_finish_case('firstplacefoil')
        self.assertIsNone(ck_treatment({**card, 'variation': card['variation'] + ' Borderless'}, exact))
        self.assertEqual(ck_treatment({**card, 'variation': card['variation'] + ' Borderless'},
                                     {**exact, 'border_color': 'borderless'}), 'firstplacefoil')

    def test_oil_slick_raised_is_one_specific_process_not_generic_raised_foil(self):
        _, card, exact = self.new_finish_case('oilslick')
        self.assertTrue(official_treatment_supported(exact, 'oilslick'))
        self.assertFalse(official_treatment_supported(exact, 'raisedfoil'))
        self.assertFalse(official_treatment_supported({**exact, 'promo_types': ['raisedfoil']}, 'oilslick'))
        self.assertIsNone(ck_treatment({**card, 'variation': 'Oil Slick Raised Foil'}, exact))

    def test_rex_emblem_is_not_an_ampersand_or_arbitrary_embossed_promo(self):
        _, card, exact = self.new_finish_case('emblemfoil')
        self.assertTrue(official_treatment_supported(exact, 'emblemfoil'))
        for bad in ({**exact, 'set': 'pafr'}, {**exact, 'promo_types': ['embossed', 'instore']},
                    {**exact, 'promo_types': ['embossed', 'serialized']}):
            self.assertFalse(official_treatment_supported(bad, 'emblemfoil'))
            self.assertIsNone(ck_treatment(card, bad))
        amp = self.exact(set='pafr', finishes=['foil'], promo_types=['embossed', 'instore'])
        self.assertTrue(official_treatment_supported(amp, 'foil'))
        self.assertFalse(official_treatment_supported(exact, 'foil'))
        self.assertEqual(STRICT_NAMED_TREATMENTS, EXPLICIT_NAMED_TREATMENTS | {'ripplefoil', 'silverfoil'})

    def test_explicit_source_tags_preserve_each_treatment(self):
        for tag, treatment in HARERUYA_TAGS.items():
            self.assertEqual(hareruya_treatment(f'【EN】【{tag}】(1)《Example》[SLD]'), treatment)
        self.assertEqual(hareruya_treatment('【EN】(1)《Halo Foil》[SLD]'), 'nonfoil')

    def test_unknown_conflicting_signed_numbered_and_non_english_reject(self):
        for title in ('【JP】【Foil】(1)《Example》[SLD]', '【EN】【JP】【Foil】《Example》[SLD]',
                      '【EN】【Quantum Foil】《Example》[SLD]', '【EN】【Foil】【エッチング・Foil】《Example》[SLD]',
                      '【EN】【エッチング・Foil】《Example》[SLD] Signed', '【EN】【Foil】《Example》[SLD] 12/500'):
            self.assertIsNone(hareruya_treatment(title), title)
        for marker in ('Foil - Foil Etched', 'Halo Foil - Surge Foil', 'Halo Foil - Halo Foil',
                       'Etched - Signed', 'Etched 12/500', 'Quantum Foil', 'Out of Sight Foil'):
            self.assertIsNone(ck_treatment({'foil': True, 'variation': marker}), marker)

    def test_ck_enumerated_markers_and_boolean_conflicts(self):
        markers = {'etched': 'Foil Etched', 'halofoil': 'Halo Foil', 'surgefoil': 'Surge Foil',
                   'galaxyfoil': 'Galaxy Foil', 'confettifoil': 'Confetti Foil', 'raisedfoil': 'Raised Foil',
                   'texturedfoil': 'Textured Foil', 'neonink': 'Neon Ink Foil', 'gilded': 'Gilded Foil',
                   'stepandcompleat': 'Step-and-compleat Foil', 'poolpartyfoil': 'Pool Party Foil',
                   'gleaminggold': 'Gleaming Gold Foil', 'ripplefoil': 'Ripple Foil', 'silverfoil': 'Silver Foil'}
        self.assertEqual(set(markers) | {'foil', 'nonfoil'} | EXPLICIT_NAMED_TREATMENTS | PRODUCT_PROVEN_TREATMENTS, set(SUPPORTED_TREATMENTS))
        for treatment, marker in markers.items():
            self.assertEqual(ck_treatment({'foil': True, 'variation': '1 - ' + marker}), treatment)
            self.assertIsNone(ck_treatment({'foil': False, 'variation': '1 - ' + marker}))
        self.assertEqual(ck_treatment({'foil': True, 'variation': '1 - Foil'}), 'foil')
        self.assertEqual(ck_treatment({'foil': False, 'variation': '1 - Non-Foil'}), 'nonfoil')
        self.assertIsNone(ck_treatment({'foil': None, 'variation': ''}))

    def test_official_finish_and_explicit_conflicting_treatment(self):
        self.assertTrue(official_treatment_supported(self.exact(), 'etched'))
        self.assertFalse(official_treatment_supported(self.exact(finishes=['nonfoil', 'foil']), 'etched'))
        special = self.exact(promo_types=['halofoil'])
        self.assertTrue(official_treatment_supported(special, 'halofoil'))
        self.assertTrue(official_treatment_supported(special, 'nonfoil'))
        self.assertFalse(official_treatment_supported(special, 'foil'))
        self.assertFalse(official_treatment_supported(special, 'galaxyfoil'))
        self.assertFalse(official_treatment_supported(self.exact(promo_types=['serialized']), 'etched'))
        self.assertFalse(official_treatment_supported(self.exact(lang='ja'), 'etched'))
        self.assertFalse(official_treatment_supported(self.exact(oversized=True), 'etched'))
        self.assertIsNone(scryfall_finish('unknown'))

    def test_official_alias_words_do_not_hide_real_additional_treatments(self):
        exact = self.exact(flavor_name='Etched Champion')
        # Actual official alias evidence may supply this literal name only for
        # the same physical SID. Extra treatment text remains significant.
        card = {'foil': True, 'scryfallId': 'sid', 'variation': 'Etched Champion - Halo Foil'}
        self.assertEqual(ck_treatment(card, exact), 'halofoil')
        self.assertIsNone(ck_treatment({**card, 'scryfallId': 'other'}, exact))
        self.assertIsNone(ck_treatment({**card, 'variation': 'Etched Champion - Halo Foil - Foil Etched'}, exact))

    def test_rainbow_metadata_is_not_double_rainbow_and_foil_flags_do_not_poison_nonfoil(self):
        exact = self.exact(promo_types=['rainbowfoil'])
        self.assertTrue(official_treatment_supported(exact, 'foil'))
        self.assertTrue(official_treatment_supported(exact, 'nonfoil'))
        self.assertFalse(official_treatment_supported(self.exact(promo_types=['doubleRainbow']), 'foil'))
        for promo in ('fracturefoil', 'manafoil', 'rainbowfoil', 'halofoil'):
            self.assertTrue(official_treatment_supported(self.exact(promo_types=[promo]), 'nonfoil'))
        self.assertFalse(official_treatment_supported(self.exact(promo_types=['manafoil', 'serialized']), 'nonfoil'))
        self.assertEqual(hareruya_treatment('【EN】【ダブルレインボウ・Foil】(1)《Example》[SLD]'), 'doublerainbowfoil')

    def test_double_rainbow_requires_external_product_proof_not_generic_foil_metadata(self):
        title = '【EN】【ダブルレインボウ・Foil】(1896)《Example》[SLD]'
        exact = self.exact(collector_number='1896', finishes=['foil'], promo_types=['rainbowfoil'])
        card = {'scryfallId': 'sid', 'foil': True, 'variation': '1896 - Foil'}
        self.assertEqual(hareruya_treatment(title), 'doublerainbowfoil')
        self.assertEqual(scryfall_finish('doublerainbowfoil'), 'foil')
        self.assertEqual(ck_treatment(card, exact), 'foil')
        for promos in ([], ['rainbowfoil'], ['doublerainbowfoil'], ['serialized', 'rainbowfoil']):
            self.assertFalse(official_treatment_supported({**exact, 'promo_types': promos}, 'doublerainbowfoil'))
        self.assertIsNone(ck_treatment({**card, 'variation': '1896 - Double Rainbow Foil'}, exact))
        for suffix in ('(シリアル入り)', ' 12/500', ' Signed', ' Unknown'):
            self.assertIsNone(hareruya_treatment(title + suffix))

    def test_out_of_sight_requires_external_product_proof_not_generic_foil_metadata(self):
        title = '【EN】【Out of Sight・Foil】(2567)《Example》[SLD]'
        exact = self.exact(collector_number='2567', finishes=['foil'], promo_types=['universesbeyond'])
        card = {'scryfallId': 'sid', 'foil': True, 'variation': '2567 - Foil'}
        self.assertEqual(hareruya_treatment(title), 'outofsightfoil')
        self.assertEqual(scryfall_finish('outofsightfoil'), 'foil')
        self.assertEqual(ck_treatment(card, exact), 'foil')
        for promos in ([], ['universesbeyond'], ['outofsightfoil'], ['serialized']):
            self.assertFalse(official_treatment_supported({**exact, 'promo_types': promos}, 'outofsightfoil'))
        self.assertIsNone(ck_treatment({**card, 'variation': '2567 - Out of Sight Foil'}, exact))
        for suffix in ('(シリアル入り)', ' 12/500', ' Signed', ' Unknown', '【Foil】'):
            self.assertIsNone(hareruya_treatment(title + suffix))

    def test_explicit_ordinary_descriptions_do_not_allow_unknown_or_extra_treatments(self):
        for marker in ('0013 - Traditional Foil', '0436 - Traditional Foil - Extended Art',
                       '0538 - Traditional Foil - Showcase'):
            self.assertEqual(ck_treatment({'foil': True, 'variation': marker}), 'foil')
        exact = self.exact(promo_types=['planeswalkerdeck'])
        card = {'scryfallId': 'sid', 'foil': True, 'variation': 'Planeswalker Deck Foil'}
        self.assertEqual(ck_treatment(card, exact), 'foil')
        self.assertIsNone(ck_treatment(card))
        self.assertIsNone(ck_treatment(card, self.exact()))
        self.assertIsNone(ck_treatment({**card, 'scryfallId': 'wrong'}, exact))
        for marker in ('Traditional Foil - Foil Etched', 'Traditional Foil - Signed',
                       'Traditional Foil - Quantum Foil', 'Traditional Foil - Halo Foil'):
            self.assertIsNone(ck_treatment({'foil': True, 'variation': marker}), marker)

    def test_official_product_descriptors_require_physical_evidence(self):
        fixtures = [('Store Championship Foil', self.exact(set='sch', promo_types=['playpromo'])),
                    ('BFZ Expeditions Foil', self.exact(set='exp', finishes=['foil'])),
                    ('OGW Expeditions Foil', self.exact(set='exp', finishes=['foil'])),
                    ('Starter Kit Foil', self.exact(promo_types=['starterdeck'])),
                    ('Starter Kit Foil', self.exact(set='acr', finishes=['foil'])),
                    ('Gen Con Foil', self.exact(promo_types=['convention'])),
                    ('Duskmourn Nightmare Bundle Promo Foil', self.exact(set='dsc', promo_types=['bundle']))]
        for marker, exact in fixtures:
            card = {'scryfallId': 'sid', 'foil': True, 'variation': marker}
            self.assertEqual(ck_treatment(card, exact), 'foil', marker)
            self.assertIsNone(ck_treatment(card, self.exact(id='other')), marker)
            self.assertIsNone(ck_treatment({**card, 'variation': marker + ' - Signed'}, exact), marker)

    def test_attraction_lights_are_not_serial_numbers_but_need_exact_light_evidence(self):
        exact = self.exact(type_line='Artifact — Attraction', attraction_lights=[2, 4, 6])
        for foil, expected in ((True, 'foil'), (False, 'nonfoil')):
            card = {'scryfallId': 'sid', 'foil': foil, 'variation': '2/4/6'}
            self.assertEqual(ck_treatment(card, exact), expected)
            for marker in ('2/6', '4/2/6', '2/4/6 - 1/500', '2/4/6 - Signed'):
                self.assertIsNone(ck_treatment({**card, 'variation': marker}, exact), marker)
            self.assertIsNone(ck_treatment(card, {**exact, 'type_line': 'Artifact'}))
            self.assertIsNone(ck_treatment(card, {**exact, 'id': 'other'}))

    def test_gleaming_gold_is_an_independent_proven_treatment(self):
        title = '【EN】【Foil】(249)■きらめく黄金■《Example》(ヘッドライナー)[HOB-BF]'
        self.assertEqual(hareruya_treatment(title), 'gleaminggold')
        exact = self.exact(promo_types=['gleaminggold', 'headliner'])
        card = {'scryfallId': 'sid', 'foil': True, 'variation': '0249 - Borderless Gleaming Gold Foil'}
        self.assertEqual(ck_treatment(card, exact), 'gleaminggold')
        self.assertTrue(official_treatment_supported(exact, 'gleaminggold'))
        self.assertFalse(official_treatment_supported(exact, 'foil'))
        self.assertFalse(official_treatment_supported(self.exact(), 'gleaminggold'))
        for suffix in (' Signed', ' 12/500'):
            self.assertIsNone(ck_treatment({**card, 'variation': card['variation'] + suffix}, exact))
            self.assertIsNone(hareruya_treatment(title + suffix))
        self.assertIsNone(hareruya_treatment(title.replace('【Foil】', '【エッチング・Foil】')))

    def test_etched_legacy_boolean_and_rainbow_classification_never_bypass_official_validation(self):
        card = {'scryfallId': 'sid', 'foil': False, 'variation': 'Foil Etched'}
        self.assertEqual(ck_treatment(card, self.exact()), 'etched')
        self.assertIsNone(ck_treatment(card))
        self.assertIsNone(ck_treatment(card, self.exact(finishes=['foil'])))
        self.assertIsNone(ck_treatment({**card, 'variation': 'Halo Foil'}, self.exact(promo_types=['halofoil'])))
        card.update(foil=True, variation='1587 - Rainbow Foil')
        exact = self.exact(finishes=['nonfoil'])
        self.assertEqual(ck_treatment(card, exact), 'foil')
        self.assertFalse(official_treatment_supported(exact, 'foil'))
        for marker in ('Double Rainbow Foil', 'Double-Rainbow Foil', 'Rainbow Foil - Foil Etched'):
            self.assertIsNone(ck_treatment({**card, 'variation': marker}, exact), marker)

    def test_only_explicit_anchored_number_conflict_excludes_a_candidate(self):
        exact = self.exact(set='ltr', collector_number='26')
        card = {'scryfallId': 'sid', 'scryfallSet': 'ltr', 'collectorNumber': '026',
                'variation': '0477 - Scroll Showcase - Silver Foil'}
        self.assertTrue(ck_print_number_conflict(card, exact))
        for variation in ('0026 - Foil', '2/6', 'Foil 477', 'Unknown', '477/500 - Foil'):
            self.assertFalse(ck_print_number_conflict({**card, 'variation': variation}, exact))
        self.assertFalse(ck_print_number_conflict(card, None))
        self.assertFalse(ck_print_number_conflict(card, {**exact, 'id': 'other'}))
        self.assertFalse(ck_print_number_conflict({**card, 'collectorNumber': '1'}, exact))

    def test_omitted_or_different_collector_suffix_never_proves_a_numeric_conflict(self):
        for collector in ('150★', '150*', '150a'):
            exact = self.exact(collector_number=collector)
            card = {'scryfallId': 'sid', 'collectorNumber': collector, 'variation': '0150 - Foil'}
            self.assertFalse(ck_print_number_conflict(card, exact), collector)
            self.assertFalse(ck_print_number_conflict({**card, 'variation': '150b - Foil'}, exact), collector)
            self.assertTrue(ck_print_number_conflict({**card, 'variation': '0151 - Foil'}, exact), collector)
