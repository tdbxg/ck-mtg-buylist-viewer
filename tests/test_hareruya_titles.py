import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_titles import title_names, repair_stored_title_names
from hareruya_capture import listing_rows, detail_metadata
from build_hareruya_opportunities import hareruya_identity
from hareruya_bulk_prints import build_proofs

AT = '2026-12-10T00:00:00+00:00'


class OfficialTitleTests(unittest.TestCase):
    def test_bilingual_and_explicit_english_only_titles(self):
        self.assertEqual(title_names('【EN】《黒蓮/Black Lotus》[2ED]', 'EN'),
                         {'name': 'Black Lotus', 'nameJa': '黒蓮'})
        self.assertEqual(title_names('【EN】《Black Lotus》[2ED]', 'EN'),
                         {'name': 'Black Lotus', 'nameJa': ''})
        self.assertEqual(title_names('【EN】《Wear // Tear》[DGM]', 'EN')['name'], 'Wear // Tear')
        self.assertEqual(title_names('【EN】《前/Front》//《Back》[SET]', 'EN'),
                         {'name': 'Front // Back', 'nameJa': ''})

    def test_unverified_languages_and_partial_titles_are_rejected(self):
        for title in ('《Black Lotus》[2ED]', '【JP】《Black Lotus》[2ED]',
                      '【EN】【JP】《Black Lotus》[2ED]', '【EN】【FR】《Black Lotus》[2ED]',
                      '【EN】《黒蓮》[2ED]', '【EN】《黒蓮/》[2ED]',
                      '【EN】《黒蓮/Black Lotus》/《Broken[2ED]'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                title_names(title, 'EN')
        self.assertEqual(title_names('【JP】《黒蓮/Black Lotus》[2ED]', 'JP')['name'], 'Black Lotus')

    def test_both_live_listing_and_detail_parse_original_single_english_title(self):
        title = '【EN】(232)《Black Lotus》[LEA]'
        listing = f'<li class="itemList"><a class="itemName" href="https://www.hareruyamtg.com/ja/purchase/detail/1?lang=EN">{title}</a><span class="itemDetail__price">￥500</span></li>'
        row = listing_rows(listing)[0]
        self.assertEqual(row['name'], 'Black Lotus')
        self.assertEqual(row['nameJa'], '')
        self.assertEqual(row['identityEvidence']['title'], title)
        html = f'<h2 class="goods_name_">{title}</h2><table id="priceTable-EN"></table>'
        detail = detail_metadata(html, 'EN')
        self.assertEqual(detail['name'], 'Black Lotus')
        self.assertEqual(detail['collectorNumber'], '232')
        with self.assertRaises(ValueError):
            detail_metadata(html.replace('【EN】', '【JP】'), 'EN')

    def legacy(self):
        title = '【EN】《Black Lotus》[2ED] 茶R'
        return {'productId': '1282', 'language': 'EN', 'name': title, 'nameJa': title,
                'variation': title, 'set': '2ED', 'collectorNumber': '', 'foil': False,
                'identityEvidence': {'title': title, 'language': 'EN', 'kind': 'officialListing', 'capturedAt': AT},
                'buy': {'EN': 500000}, 'sale': {'EN': {'NM': 700000}}, 'saleStock': {'EN': {'NM': 1}},
                'buyCapturedAt': AT, 'saleCapturedAt': AT, 'source': 'publicListing'}

    def test_legacy_repair_is_name_only_and_preserves_original_evidence(self):
        row = self.legacy(); before = copy.deepcopy(row)
        repaired = repair_stored_title_names(row)
        self.assertEqual(row, before)
        self.assertEqual(repaired['name'], 'Black Lotus')
        self.assertEqual(repaired['nameJa'], '')
        self.assertEqual(repaired['sourceName'], row['name'])
        self.assertEqual(repaired['sourceNameJa'], row['nameJa'])
        self.assertEqual({k: repaired[k] for k in row if k not in ('name', 'nameJa')},
                         {k: row[k] for k in row if k not in ('name', 'nameJa')})
        self.assertIs(repair_stored_title_names(repaired), repaired)
        compact = {k: v for k, v in row.items() if k != 'variation'}
        self.assertEqual(repair_stored_title_names(compact, row['variation'])['name'], 'Black Lotus')
        self.assertNotIn('variation', repair_stored_title_names(compact, row['variation']))

    def test_conflicting_name_language_set_number_and_source_title_are_not_repaired(self):
        variants = [{'name': 'Unrelated Card'}, {'language': 'JP'}, {'set': 'LEA'},
                    {'identityEvidence': {'title': '【EN】《Mox Pearl》[2ED]'}}]
        for changes in variants:
            row = {**self.legacy(), **changes}
            with self.subTest(changes=changes):
                self.assertIs(repair_stored_title_names(row), row)
        row = self.legacy(); row['variation'] = row['name'] = '【EN】(232)《Black Lotus》[2ED]'
        row['collectorNumber'] = '233'; row['identityEvidence'] = {}
        self.assertIs(repair_stored_title_names(row), row)

    def test_multiple_print_markers_and_stored_finish_conflict_never_upgrade(self):
        for title, collector, foil in (
            ('【EN】(232)(233)《Black Lotus》[2ED]', '232', False),
            ('【EN】(232)(232)《Black Lotus》[2ED]', '232', False),
            ('【EN】(232)《Black Lotus》[2ED][LEA]', '232', False),
            ('【EN】【Foil】(232)《Black Lotus》[2ED]', '232', False),
            ('【EN】(232)《Black Lotus》[2ED]', '232', True),
        ):
            row = {**self.legacy(), 'name': title, 'variation': title,
                   'collectorNumber': collector, 'foil': foil, 'identityEvidence': {}}
            with self.subTest(title=title, foil=foil):
                self.assertIs(repair_stored_title_names(row), row)
                self.assertIsNone(hareruya_identity(row, {}, AT)[0])
                row['name'] = 'Black Lotus'
                self.assertIsNone(hareruya_identity(row, {}, AT)[0])
        # Numbers inside the actual card name are not printing markers.
        row = {'language': 'EN', 'name': 'Example (123)', 'variation': '【EN】(232)《甲/Example (123)》[2ED]',
               'collectorNumber': '232', 'set': '2ED', 'foil': False}
        self.assertEqual(hareruya_identity(row, {}, AT)[0], ('2ed', '232', 'nonfoil'))

    def test_offline_bulk_proof_repairs_title_names_without_guessing_a_number(self):
        row = self.legacy()
        self.assertEqual(hareruya_identity(row, {}, AT)[1], 'numberMissing')
        card = {'id': 'lotus', 'name': 'Black Lotus', 'set': '2ed', 'lang': 'en',
                'collector_number': '232', 'finishes': ['nonfoil'], 'promo_types': []}
        proofs, ids = build_proofs(iter([card]), {'items': [row]}, AT, 'official-bulk', AT)
        self.assertIn('lotus', ids)
        self.assertEqual(hareruya_identity(row, proofs, AT)[0], ('2ed', '232', 'nonfoil'))
        card2 = {**card, 'id': 'different', 'collector_number': '233'}
        proofs, _ = build_proofs(iter([card, card2]), {'items': [row]}, AT, 'official-bulk', AT)
        self.assertEqual(hareruya_identity(row, proofs, AT)[1], 'ambiguousPrint')


if __name__ == '__main__':
    unittest.main()
