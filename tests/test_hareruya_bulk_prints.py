import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hareruya_bulk_prints import build_proofs, read_cards
from build_hareruya_opportunities import hareruya_identity, valid_print

AT = "2026-11-15T10:00:00Z"


class BulkPrintTests(unittest.TestCase):
    def card(self, sid, collector, finishes, lang="en"):
        return {"id":sid, "name":"Example", "set":"10e", "lang":lang,
                "collector_number":collector, "finishes":finishes, "promo_types":[]}

    def test_en_and_same_finish_uniqueness_are_independently_verified(self):
        h = {"items":[{"name":"Example", "language":"EN", "set":"10ED", "variation":"【EN】【Foil】《甲/Example》[10ED]"}]}
        cards = [self.card("a", "1", ["nonfoil"]), self.card("b", "1★", ["foil"]), self.card("c", "1", ["foil"], "ja")]
        resolutions, identities = build_proofs(iter(cards), h, AT, "https://data.scryfall.io/example", AT)
        self.assertEqual(hareruya_identity(h["items"][0], resolutions, AT)[0], ("10e", "1*", "foil"))
        self.assertNotIn("c", identities)
        cards.append(self.card("d", "2", ["foil"]))
        resolutions, _ = build_proofs(iter(cards), h, AT, "https://data.scryfall.io/example", AT)
        self.assertEqual(hareruya_identity(h["items"][0], resolutions, AT)[1], "ambiguousPrint")

    def test_bulk_jsonl_is_streamed_and_truncated_gzip_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cards.jsonl.gz"
            with gzip.open(path, "wt") as handle:
                handle.write(json.dumps(self.card("a", "1", ["nonfoil"])) + "\n")
                handle.write(json.dumps(self.card("b", "2", ["foil"])) + "\n")
            self.assertEqual(len(list(read_cards(path))), 2)
            path.write_bytes(path.read_bytes()[:-10])
            with self.assertRaises((EOFError, OSError)):
                list(read_cards(path))

    def test_incomplete_print_records_cannot_prove_uniqueness(self):
        h = {"items":[{"name":"Example", "language":"EN", "set":"10ED", "variation":"【EN】【Foil】《甲/Example》[10ED]"}]}
        damaged = self.card("b", "2", ["foil"])
        damaged.pop("finishes")
        with self.assertRaises(ValueError):
            build_proofs(iter([self.card("a", "1", ["foil"]), damaged]), h, AT, "https://data.scryfall.io/example", AT)

    def test_bulk_reskin_proof_matches_alias_and_rules_name_not_a_guessed_split(self):
        h = {"items":[{"name":"Alias // Example", "language":"EN", "set":"10ED", "variation":"【EN】【Foil】《甲/Alias》//《乙/Example》[10ED]"}]}
        card = {**self.card("a", "1", ["foil"]), "flavor_name":"Alias"}
        proofs, ids = build_proofs(iter([card]), h, AT, "https://data.scryfall.io/example", AT)
        self.assertIn("a", ids)
        self.assertEqual(hareruya_identity(h["items"][0], proofs, AT)[0], ("10e", "1", "foil"))

    def test_complete_split_name_can_use_bulk_uniqueness_without_guessing_faces(self):
        h = {"items": [{"name": "Hide+Seek", "language": "EN", "set": "10ED",
                         "variation": "【EN】《隠匿+探求/Hide+Seek》[10ED]"}]}
        exact = {**self.card("a", "1", ["nonfoil"]), "name": "Hide // Seek",
                 "card_faces": [{"name": "Hide"}, {"name": "Seek"}]}
        proofs, ids = build_proofs(iter([exact]), h, AT, "https://data.scryfall.io/example", AT)
        self.assertIn("a", ids)
        self.assertEqual(hareruya_identity(h["items"][0], proofs, AT)[0], ("10e", "1", "nonfoil"))
        for wrong in ("Hide+Other", "Seek+Hide", "Hide+"):
            h["items"][0].update(name=wrong, variation=f"【EN】《甲/{wrong}》[10ED]")
            proofs, _ = build_proofs(iter([exact]), h, AT, "https://data.scryfall.io/example", AT)
            self.assertEqual(hareruya_identity(h["items"][0], proofs, AT)[1], "numberMissing")

    def test_secret_lair_names_and_oracle_alias_evidence_survive_compaction(self):
        sld = {**self.card('rick', '143', ['nonfoil']), 'set': 'sld', 'oracle_id': 'same-card',
               'name': "Greymond, Avacyn's Stalwart", 'printed_name': 'Rick, Steadfast Leader'}
        slx = {**sld, 'id': 'greymond', 'set': 'slx', 'collector_number': '18'}
        slx.pop('printed_name')
        h = {'items': [{'language': 'EN', 'set': 'SLX', 'name': "Greymond, Avacyn's Stalwart // Rick, Steadfast Leader",
                        'variation': "【EN】《Greymond, Avacyn's Stalwart // Rick, Steadfast Leader》[SLX]"}]}
        proofs, ids = build_proofs(iter([slx, sld]), h, AT, 'official-bulk', AT)
        self.assertEqual(hareruya_identity(h['items'][0], proofs, AT)[0], ('slx', '18', 'nonfoil'))
        self.assertEqual(ids['greymond']['oracle_id'], 'same-card')
        self.assertEqual(ids['greymond']['secretLairAliasEvidence'][0]['sourceScryfallId'], 'rick')
        self.assertEqual(ids['greymond']['set'], 'slx')
        h['items'][0].update(name='Rick, Steadfast Leader', variation='【EN】《Rick, Steadfast Leader》[SLD]', set='SLD')
        proofs, ids = build_proofs(iter([sld]), h, AT, 'official-bulk', AT)
        self.assertEqual(ids['rick']['printed_name'], 'Rick, Steadfast Leader')
        self.assertEqual(hareruya_identity(h['items'][0], proofs, AT)[0], ('sld', '143', 'nonfoil'))

    def test_embedded_original_set_selects_the_physical_catalog_group(self):
        h = {'items': [{'name': 'Example', 'language': 'EN', 'set': 'SLD', 'collectorNumber': '',
                        'variation': '【EN】(NCC-382)《甲/Example》[SLD]'}]}
        card = {**self.card('actual', '382', ['nonfoil']), 'set': 'ncc'}
        proofs, ids = build_proofs(iter([card]), h, AT, 'official-bulk', AT)
        self.assertIn('actual', ids)
        self.assertEqual(hareruya_identity(h['items'][0], proofs, AT)[0], ('ncc', '382', 'nonfoil'))

    def test_targeted_non_secret_reprint_requires_complete_official_paired_names(self):
        sld = {**self.card('honda', '428', ['nonfoil']), 'set': 'sld', 'oracle_id': 'baldin-oracle',
               'name': 'Baldin, Century Herdmaster', 'printed_name': 'E. Honda, Sumo Champion'}
        tdc = {**sld, 'id': 'baldin-tdc', 'set': 'tdc', 'collector_number': '110'}
        tdc.pop('printed_name')
        paired = sld['name'] + ' // ' + sld['printed_name']
        row = {'language': 'EN', 'set': 'TDC', 'collectorNumber': '110', 'foil': False,
               'name': sld['name'], 'variation': f'【EN】(110)《{paired}》[TDC]'}
        candidate = {'scryfallId': tdc['id'], 'foil': False, 'variation': ''}
        for stored in (sld['name'], paired):
            with self.subTest(stored=stored):
                row['name'] = stored
                proofs, ids = build_proofs(iter([tdc, sld]), {'items': [row]}, AT, 'official-bulk', AT)
                identity, reason = hareruya_identity(row, proofs, AT)
                self.assertEqual(identity, ('tdc', '110', 'nonfoil'), reason)
                self.assertTrue(valid_print(row, candidate, identity, ids.get(tdc['id'])))
                evidence = ids[tdc['id']]['secretLairAliasEvidence'][0]
                self.assertEqual(evidence['targetSet'], 'tdc')
                self.assertEqual(evidence['sourceSet'], 'sld')
        for wrong in (paired + ' // Unknown', sld['name'] + ' // Unknown', sld['printed_name']):
            with self.subTest(wrong=wrong):
                bad = {**row, 'name': wrong, 'variation': f'【EN】(110)《{wrong}》[TDC]'}
                _, ids = build_proofs(iter([tdc, sld]), {'items': [bad]}, AT, 'official-bulk', AT)
                self.assertFalse(valid_print(bad, candidate, ('tdc', '110', 'nonfoil'), ids.get(tdc['id'])))
        for bad_sld in ({**sld, 'oracle_id': 'other-oracle'}, {**sld, 'name': 'Other Canonical'},
                        {**sld, 'set': 'slp'}):
            with self.subTest(bad_sld=bad_sld):
                _, ids = build_proofs(iter([tdc, bad_sld]), {'items': [row]}, AT, 'official-bulk', AT)
                self.assertFalse(valid_print(row, candidate, ('tdc', '110', 'nonfoil'), ids.get(tdc['id'])))
