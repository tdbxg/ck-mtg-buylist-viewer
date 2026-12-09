import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_hareruya_opportunities import build_feed, hareruya_identity, name_key, count_candidate_identities

AT = "2026-11-15T10:00:00+00:00"
SID = "11111111-1111-4111-8111-111111111111"


class OpportunityTests(unittest.TestCase):
    def setUp(self):
        self.h = {"meta": {"generatedAt": AT}, "items": [{
            "productId": "10", "language": "EN", "name": "Example Card", "nameJa": "Example",
            "set": "MH2", "collectorNumber": "001", "variation": "【EN】(001)《Example/Example Card》[MH2]",
            "foil": False, "buy": {"EN": 1000}, "buyCapturedAt": AT, "captureError": "",
        }]}
        self.ck = {"meta": {"capturedAt": AT}, "cards": [{
            "sku": "MH2-1", "scryfallId": SID, "scryfallSet": "mh2", "collectorNumber": "1", "foil": False,
            "name": "Example Card", "ckName": "Example Card", "ckUrl": "https://www.cardkingdom.com/mtg/example",
            "edition": "Modern Horizons 2", "variation": "", "conditions": {"nm_price": "5.00", "nm_qty": 2},
            "cashUsd": 900, "retailUsd": 999, "qtyRetail": 9,
        }]}
        self.fx = {"sourceAt": AT, "base_code": "USD", "rates": {"JPY": 100, "CNY": 7}}
        self.ids = {SID: {"id": SID, "lang": "en", "name": "Example Card", "set": "mh2", "collector_number": "1",
                          "finishes": ["nonfoil", "foil"], "promo_types": None, "card_faces": None,
                          "image_uris": {"normal": "https://cards.scryfall.io/example.jpg"}}}

    def feed(self, previous=None, at=AT):
        return build_feed(self.h, self.ck, self.fx, self.ids, previous or {}, at)

    def test_uses_nm_retail_not_cash_buy_or_total_retail(self):
        row = self.feed()["items"][0]
        self.assertEqual(row["ckRetailUsd"], 5)
        self.assertEqual(row["ckNmQty"], 2)
        self.assertEqual(row["spreadJpy"], 500)
        self.assertEqual(row["condition"], "NM")

    def test_equal_or_higher_cost_is_removed(self):
        for price in ("10.00", "10.01", "11.00"):
            with self.subTest(price=price):
                self.ck["cards"][0]["conditions"]["nm_price"] = price
                feed = self.feed()
                self.assertEqual(feed["items"], [])
                self.assertEqual(feed["meta"]["excluded"]["threshold"], 1)

    def test_comparison_is_not_rounded_before_threshold(self):
        self.fx["rates"]["JPY"] = "199.999999"
        self.assertGreater(self.feed()["items"][0]["spreadJpy"], 0)
        self.fx["rates"]["JPY"] = "200"
        self.assertEqual(self.feed()["items"], [])

    def test_other_condition_stock_is_not_nm_stock(self):
        self.ck["cards"][0]["conditions"]["nm_qty"] = 0
        self.assertEqual(self.feed()["meta"]["excluded"]["nmUnavailable"], 1)

    def test_missing_nm_quote_is_not_replaced_with_generic_price(self):
        self.ck["cards"][0]["conditions"] = {}
        self.assertEqual(self.feed()["items"], [])

    def test_japanese_rows_and_foreign_ck_prints_are_excluded(self):
        self.h["items"][0]["language"] = "JP"
        self.assertEqual(self.feed()["items"], [])
        self.h["items"][0]["language"] = "EN"
        self.ids[SID]["lang"] = "ja"
        self.assertEqual(self.feed()["meta"]["excluded"]["identityMismatch"], 1)

    def test_exact_set_number_and_finish_are_required(self):
        for field, value in (("scryfallSet", "mh1"), ("collectorNumber", "2"), ("foil", True)):
            with self.subTest(field=field):
                old = self.ck["cards"][0][field]
                self.ck["cards"][0][field] = value
                self.assertEqual(self.feed()["items"], [])
                self.ck["cards"][0][field] = old

    def test_serialized_foil_is_not_regular_foil(self):
        self.h["items"][0]["variation"] = "【EN】【ダブルレインボウ・Foil】(001)《Example/Example Card》(シリアル入り)[MH2]"
        self.assertEqual(self.feed()["meta"]["excluded"]["specialFinish"], 1)

    def test_card_named_foil_is_not_automatically_a_foil(self):
        row = self.h["items"][0]
        row["variation"] = "【EN】(001)《Example/Foil》[MH2]"
        row["name"] = "Foil"
        self.assertEqual(hareruya_identity(row)[0], ("mh2", "1", "nonfoil"))

    def test_explicit_collector_does_not_override_a_conflicting_title(self):
        self.h["items"][0]["variation"] = "【EN】(001)《甲/Unrelated Card》[MH2]"
        self.assertEqual(self.feed()["items"], [])
        self.h["items"][0]["variation"] = "【EN】【JP】(001)《甲/Example Card》[MH2]"
        self.assertEqual(self.feed()["items"], [])

    def test_prerelease_stamp_with_same_base_number_is_not_a_regular_print(self):
        self.h["items"][0]["variation"] = "【EN】(001)■プレリリース■《Example/Example Card》[MH2]"
        self.assertEqual(self.feed()["meta"]["excluded"]["specialFinish"], 1)

    def test_missing_or_leftover_collector_number_is_not_guessed(self):
        row = self.h["items"][0]
        row["variation"] = "【EN】《Example/Example Card》[MH2]"
        self.assertEqual(self.feed()["items"], [])
        row["collectorNumber"] = ""
        self.assertEqual(self.feed()["meta"]["excluded"]["numberMissing"], 1)

    def test_reskin_dual_names_require_both_names_on_the_exact_print(self):
        row = self.h["items"][0]
        row.update(name="Reskinned Name // Example Card", variation="【EN】(001)《甲/Reskinned Name》//《乙/Example Card》[MH2]")
        self.ids[SID]["flavor_name"] = "Reskinned Name"
        self.assertEqual(len(self.feed()["items"]), 1)
        row.update(name="Unrelated Name // Example Card", variation="【EN】(001)《甲/Unrelated Name》//《乙/Example Card》[MH2]")
        self.assertEqual(self.feed()["items"], [])

    def test_ck_printed_alias_does_not_hide_or_invent_treatment(self):
        from build_hareruya_opportunities import build_catalog, preliminaries
        self.ids[SID]['flavor_name'] = 'Galaxy Sword'
        self.ck['cards'][0]['variation'] = '1 - Galaxy Sword - Non-Foil'
        self.assertEqual(len(self.feed()['items']), 1)
        catalog = build_catalog(self.h, self.ck, self.fx, self.ids, {}, AT)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        # Without an official exact record, the preliminary filter stays strict.
        self.assertEqual(preliminaries(self.h, self.ck, self.fx, AT)[1]['10|EN'], 'identityMismatch')
        self.ids[SID]['id'] = 'different-print'
        self.assertEqual(self.feed()['items'], [])
        self.ids[SID]['id'] = SID
        for variation in ('1 - Galaxy Sword - Galaxy Foil', '1 - Galaxy Sword - Foil Stamped'):
            self.ck['cards'][0]['variation'] = variation
            self.assertEqual(self.feed()['items'], [])
            self.assertEqual(build_catalog(self.h, self.ck, self.fx, self.ids, {}, AT)['items'][0]['matchStatus'], 'identityMismatch')

    def test_legacy_canonical_name_requires_both_quoted_title_names_on_exact_print(self):
        row = self.h['items'][0]
        row.update(variation='【EN】(001)《Reskinned Name》//《甲/Example Card》[MH2]')
        self.ids[SID]['flavor_name'] = 'Reskinned Name'
        self.assertEqual(len(self.feed()['items']), 1)
        row['variation'] = '【EN】(001)《Unrelated Name》//《甲/Example Card》[MH2]'
        self.assertEqual(self.feed()['items'], [])
        row['variation'] = '【EN】(001)《Reskinned Name》//《甲/Example Card》[MH2]'
        self.ids[SID]['set'] = 'mh1'
        self.assertEqual(self.feed()['items'], [])
        self.ids[SID]['set'] = 'mh2'
        row.update(variation='【EN】《Reskinned Name》//《甲/Example Card》[MH2]', collectorNumber='')
        from build_hareruya_opportunities import resolution_key
        proof = {resolution_key(row, 'mh2', 'nonfoil'): {'complete': True, 'checkedAt': AT, 'cards': [self.ids[SID]]}}
        self.assertEqual(hareruya_identity(row, proof, AT)[0], ('mh2', '1', 'nonfoil'))
        row['variation'] = '【EN】《Unrelated Name》//《甲/Example Card》[MH2]'
        self.assertIsNone(hareruya_identity(row, proof, AT)[0])

    def test_complete_split_names_match_only_the_exact_print(self):
        row = self.h["items"][0]
        self.ids[SID].update(name="Wear // Tear", card_faces=[{"name": "Wear"}, {"name": "Tear"}])
        self.ck["cards"][0].update(name="Wear // Tear", ckName="Wear // Tear")
        for title_name in ("Wear+Tear", "Wear ＋ Tear", "Wear // Tear"):
            with self.subTest(title_name=title_name):
                row.update(name=title_name, variation=f"【EN】(001)《摩耗+損耗/{title_name}》[MH2]")
                self.assertEqual(len(self.feed()["items"]), 1)
                for field, value in (("scryfallSet", "mh1"), ("collectorNumber", "2"), ("foil", True)):
                    old = self.ck["cards"][0][field]
                    self.ck["cards"][0][field] = value
                    self.assertEqual(self.feed()["items"], [])
                    self.ck["cards"][0][field] = old
        for title_name in ("Wear+Other", "Tear+Wear", "Wear+", "+Tear", "Wear+Tear+Other"):
            with self.subTest(invalid_name=title_name):
                row.update(name=title_name, variation=f"【EN】(001)《甲/{title_name}》[MH2]")
                self.assertEqual(self.feed()["items"], [])
        row.update(name="Wear+Tear", variation="【JP】(001)《摩耗+損耗/Wear+Tear》[MH2]")
        self.assertEqual(self.feed()["items"], [])

    def test_plus_separator_does_not_discard_faces_or_literal_modifiers(self):
        self.assertEqual(name_key("Wear+Tear"), name_key("Wear // Tear"))
        self.assertNotEqual(name_key("Wear+Tear"), name_key("WearTear"))
        self.assertNotEqual(name_key("Wear+"), name_key("Wear"))
        self.assertNotEqual(name_key("+2 Mace"), name_key("2 Mace"))

    def test_secret_lair_printed_name_keeps_physical_set_and_language(self):
        row = self.h['items'][0]
        row.update(name='Rick, Steadfast Leader', set='SLD', collectorNumber='143',
                   variation='【EN】(143)《Rick, Steadfast Leader》[SLD]')
        self.ck['cards'][0].update(scryfallSet='sld', collectorNumber='143')
        self.ids[SID].update(name="Greymond, Avacyn's Stalwart", printed_name='Rick, Steadfast Leader',
                             set='sld', collector_number='143')
        self.assertEqual(len(self.feed()['items']), 1)
        row.update(set='SLP', variation='【EN】(143)《Rick, Steadfast Leader》[SLP]')
        self.assertEqual(self.feed()['items'], [])
        row.update(set='SLD', variation='【EN】(143)《Rick, Steadfast Leader》[SLD]')
        self.ids[SID]['lang'] = 'ja'
        self.assertEqual(self.feed()['items'], [])

    def test_secret_lair_two_face_canonical_name_needs_complete_four_name_proof(self):
        from secret_lair_identity import with_secret_lair_aliases
        canonical = "Casal, Lurkwood Pathfinder // Casal, Pathbreaker Owlbear"
        printed = "Doric, Nature's Warden // Doric, Owlbear Avenger"
        source = {'id': 'sld-1241', 'set': 'sld', 'collector_number': '1241', 'lang': 'en',
                  'oracle_id': 'casal-oracle', 'name': canonical, 'finishes': ['nonfoil'],
                  'card_faces': [{'name': canonical.split(' // ')[0], 'printed_name': printed.split(' // ')[0]},
                                 {'name': canonical.split(' // ')[1], 'printed_name': printed.split(' // ')[1]}]}
        target = {**source, 'id': SID, 'set': 'slx', 'collector_number': '29',
                  'card_faces': [{'name': name} for name in canonical.split(' // ')]}
        self.ids[SID] = list(with_secret_lair_aliases([source, target]))[1]
        self.ck['cards'][0].update(scryfallSet='slx', collectorNumber='29', name=canonical)
        row = self.h['items'][0]
        row.update(name=canonical, set='SLX', collectorNumber='029')
        for title_names in (canonical + ' // ' + printed, printed + ' // ' + canonical):
            row['variation'] = f'【EN】(029)《{title_names}》[SLX]'
            self.assertEqual(len(self.feed()['items']), 1)
        for invalid in (canonical + ' // ' + printed.split(' // ')[0],
                        canonical + ' // ' + ' // '.join(reversed(printed.split(' // '))),
                        canonical + ' // ' + printed + ' // Unknown Extra Face'):
            row['variation'] = f'【EN】(029)《{invalid}》[SLX]'
            self.assertEqual(self.feed()['items'], [])
        row['variation'] = f'【EN】(029)《{canonical} // {printed}》[SLX]'
        self.ids[SID]['set'] = 'sld'
        self.assertEqual(self.feed()['items'], [])

    def test_secret_lair_nonfoil_is_not_the_special_foil_treatment(self):
        row = self.h['items'][0]
        row.update(set='SLD', variation='【EN】(001)《甲/Example Card》[SLD]')
        self.ck['cards'][0]['scryfallSet'] = 'sld'
        self.ids[SID].update(set='sld', promo_types=['galaxyfoil'])
        self.assertEqual(len(self.feed()['items']), 1)
        row.update(foil=True, variation='【EN】【Foil】(001)《甲/Example Card》[SLD]')
        self.ck['cards'][0]['foil'] = True
        self.assertEqual(self.feed()['items'], [])
        row.update(foil=False, variation='【EN】(001)《甲/Example Card》[SLD]')
        self.ck['cards'][0]['foil'] = False
        self.ids[SID]['promo_types'] = ['serialized']
        self.assertEqual(self.feed()['items'], [])

    def test_embedded_secret_lair_original_print_still_requires_exact_evidence(self):
        row = self.h['items'][0]
        row.update(set='SLD', collectorNumber='', variation='【EN】(NCC-382)《甲/Example Card》[SLD]')
        self.ck['cards'][0].update(scryfallSet='ncc', collectorNumber='382')
        self.ids[SID].update(set='ncc', collector_number='382')
        feed = self.feed()
        self.assertEqual(len(feed['items']), 1)
        self.assertEqual(feed['catalog']['items'][0]['identityMethod'], 'explicitOriginalSetCollector')
        self.assertEqual(feed['catalog']['items'][0]['embeddedPrintEvidence']['targetSet'], 'ncc')
        row['collectorNumber'] = '383'
        self.assertEqual(self.feed()['items'], [])
        row['collectorNumber'] = ''
        row['variation'] = '【EN】(NCC-382)(383)《甲/Example Card》[SLD]'
        self.assertEqual(self.feed()['items'], [])

    def test_ambiguous_ck_print_is_not_resolved_by_cheapest_price(self):
        other = copy.deepcopy(self.ck["cards"][0])
        other["sku"] = "MH2-1-special"
        other["conditions"]["nm_qty"] = 0
        self.ck["cards"].append(other)
        self.assertEqual(self.feed()["meta"]["excluded"]["ambiguousCK"], 1)

    def test_ambiguous_hareruya_products_are_not_merged(self):
        other = copy.deepcopy(self.h["items"][0])
        other["productId"] = "11"
        self.h["items"].append(other)
        self.assertEqual(self.feed()["items"], [])
        self.assertEqual(self.feed()["meta"]["excluded"]["ambiguousHareruya"], 2)

    def test_wrong_name_with_embedded_number_does_not_poison_the_real_print(self):
        row = self.h['items'][0]
        row.update(productId='111990', name='Swiftfoot Boots', set='NCC', collectorNumber='382',
                   variation='【EN】(382)《速足のブーツ/Swiftfoot Boots》[NCC]', buy={'EN': 30})
        self.ck['cards'][0].update(scryfallSet='ncc', collectorNumber='382', name='Swiftfoot Boots',
                                    conditions={'nm_price': '0.2', 'nm_qty': 1})
        self.ids[SID].update(set='ncc', collector_number='382', name='Swiftfoot Boots')
        wrong = {**copy.deepcopy(row), 'productId': '189850', 'name': 'Lightning Greaves',
                 'set': 'SLD', 'collectorNumber': '', 'buy': {'EN': 500},
                 'variation': '【EN】(NCC-382)《稲妻のすね当て/Lightning Greaves》[SLD]'}
        self.h['items'].append(wrong)
        original = copy.deepcopy(self.h)
        feed = self.feed()
        self.assertEqual([r['productId'] for r in feed['items']], ['111990'])
        catalog = {r['productId']: r for r in feed['catalog']['items']}
        self.assertEqual(catalog['111990']['matchStatus'], 'verified')
        self.assertEqual(catalog['189850']['matchStatus'], 'identityMismatch')
        self.assertEqual(self.h, original)

    def test_true_duplicate_is_not_resolved_by_price_or_freshness(self):
        other = copy.deepcopy(self.h['items'][0])
        other.update(productId='11', buy={'EN': 2000}, buyCapturedAt='2026-08-01T00:00:00Z')
        self.h['items'].append(other)
        feed = self.feed()
        self.assertEqual(feed['items'], [])
        self.assertTrue(all(r['matchStatus'] == 'ambiguousHareruya' for r in feed['catalog']['items']))

    def test_uncertain_print_proof_keeps_duplicate_counts_conservative(self):
        identity = ('mh2', '1', 'nonfoil')
        first = self.h['items'][0]
        second = {**first, 'productId': '11', 'name': 'Other Card',
                  'variation': '【EN】(001)《甲/Other Card》[MH2]'}
        parsed = [(first, identity, ''), (second, identity, '')]
        index = {identity: self.ck['cards']}
        self.assertEqual(count_candidate_identities(parsed, index, {})[identity], 2)
        wrong_proof = {SID: {**self.ids[SID], 'id': 'different'}}
        self.assertEqual(count_candidate_identities(parsed, index, wrong_proof)[identity], 2)
        self.assertEqual(count_candidate_identities(parsed, index, self.ids)[identity], 1)

    def test_an_old_ambiguous_product_does_not_bypass_identity_checks(self):
        other = copy.deepcopy(self.h["items"][0])
        other.update(productId="11", buyCapturedAt="2026-08-01T00:00:00Z")
        self.h["items"].append(other)
        self.assertEqual(self.feed()["items"], [])

    def test_identity_service_result_must_match_exact_id_name_and_version(self):
        for field, value in (("id", "other"), ("name", "Other Card"), ("set", "mh1"), ("collector_number", "2")):
            with self.subTest(field=field):
                old = self.ids[SID][field]
                self.ids[SID][field] = value
                self.assertEqual(self.feed()["items"], [])
                self.ids[SID][field] = old
        self.ids.clear()
        self.assertEqual(self.feed()["meta"]["excluded"]["identityMissing"], 1)

    def test_stale_quote_fx_and_capture_errors_are_excluded(self):
        old = "2026-11-10T10:00:00+00:00"
        self.ck["meta"]["capturedAt"] = old
        self.assertEqual(self.feed()["meta"]["excluded"]["ckStale"], 1)
        self.ck["meta"]["capturedAt"] = AT
        self.fx["sourceAt"] = old
        self.assertEqual(self.feed()["meta"]["excluded"]["fxStale"], 1)
        self.fx["sourceAt"] = AT
        self.h["items"][0]["captureError"] = "timeout"
        self.assertEqual(self.feed()["meta"]["excluded"]["hareruyaStale"], 1)

    def test_stop_buying_is_removed_without_negative_or_zero_quote(self):
        self.h["items"][0]["buy"]["EN"] = 0
        self.assertEqual(self.feed()["meta"]["excluded"]["hareruyaUnavailable"], 1)

    def test_membership_is_automatically_removed_and_readded_without_duplicate_events(self):
        first = self.feed()
        self.assertEqual(first["events"], [])
        self.ck["cards"][0]["conditions"]["nm_price"] = "10.00"
        second = self.feed(first)
        self.assertEqual(second["items"], [])
        self.assertEqual(second["events"][0]["type"], "removed")
        self.assertIn("达到或超过", second["events"][0]["reason"])
        third = self.feed(second)
        self.assertEqual(len(third["events"]), 1)
        self.ck["cards"][0]["conditions"]["nm_price"] = "5.00"
        fourth = self.feed(third)
        self.assertEqual(len(fourth["items"]), 1)
        self.assertEqual(len(fourth["events"]), 2)
        self.assertEqual(fourth["meta"]["lastRunAdded"], 1)


if __name__ == "__main__":
    unittest.main()
