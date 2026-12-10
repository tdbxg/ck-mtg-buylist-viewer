"""Old CK foil IDs must follow the catalog's proven foil-only star split."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hareruya_bulk_prints import build_proofs, build_ck_foil_split_proofs, repair_ck_foil_split
from build_hareruya_opportunities import compact_retail, build_catalog, build_feed, hareruya_identity, ck_identity_index

AT = '2026-12-09T22:16:11+00:00'
SOURCE = 'https://data.scryfall.io/default-cards/default-cards-20261208220741.jsonl.gz'


class CKFoilSplitTests(unittest.TestCase):
    def setUp(self):
        self.old = {'id': '9bd991b2-8c18-4c5f-9b70-461012fee61e',
            'oracle_id': 'd5ad26cc-2bdb-46b7-b8bf-dd099d5fa09b', 'name': 'Adarkar Wastes',
            'lang': 'en', 'set': '7ed', 'collector_number': '325', 'finishes': ['nonfoil'],
            'promo_types': [], 'illustration_id': '1b3845b2-2bac-4cfe-a0c5-6e9f4bd1edb8',
            'frame': '1997', 'oversized': False}
        self.new = {**self.old, 'id': 'ae0e5ea0-46f5-4a6c-8fa7-f851c97cb075',
            'collector_number': '325★', 'finishes': ['foil']}
        self.h = {'items': [{'productId': '1101', 'language': 'EN', 'name': 'Adarkar Wastes',
            'set': '7ED', 'collectorNumber': '', 'foil': True,
            'variation': '【EN】【Foil】《アダーカー荒原/Adarkar Wastes》[7ED] 土地R',
            'buy': {'EN': 110000}, 'buyCapturedAt': AT, 'buyStatus': 'available'}]}
        self.metadata = {'cards': [{'sku': 'F7ED-325', 'scryfallId': self.old['id'],
            'scryfallSet': '7ed', 'collectorNumber': '325', 'name': 'Adarkar Wastes'}]}
        self.raw = {'meta': {'base_url': 'https://www.cardkingdom.com/', 'created_at': '2026-12-09 14:11:38'},
            'data': [{'sku': 'F7ED-325', 'scryfall_id': self.old['id'], 'is_foil': True,
                'condition_values': {'nm_price': '1699.99', 'nm_qty': 0, 'ex_price': '1359.99', 'ex_qty': 5},
                'price_buy': '765.00', 'qty_buying': 2, 'edition': '7th Edition',
                'variation': '', 'name': 'Adarkar Wastes', 'url': 'mtg/7th-edition/adarkar-wastes-foil'}]}

    def proofs(self, cards=None):
        return build_proofs(iter(cards or [self.old, self.new]), self.h, AT, SOURCE, AT)

    def test_actual_star_split_reaches_catalog_without_changing_source_quotes(self):
        original = copy.deepcopy((self.raw, self.metadata))
        proofs, ids = self.proofs()
        identity = hareruya_identity(self.h['items'][0], proofs, AT)[0]
        self.assertEqual(identity, ('7ed', '325*', 'foil'))
        retail = compact_retail(self.raw, self.metadata, {identity}, AT, identities=ids)
        self.assertEqual(len(retail['cards']), 1)
        row = retail['cards'][0]
        self.assertEqual(row['scryfallId'], self.new['id'])
        self.assertEqual(row['collectorNumber'], '325★')
        self.assertEqual(row['sourceScryfallId'], self.old['id'])
        self.assertEqual(row['sourceCollectorNumber'], '325')
        self.assertEqual(row['conditions'], self.raw['data'][0]['condition_values'])
        self.assertEqual((row['sku'], row['cashUsd'], row['qtyBuying']), ('F7ED-325', 765.0, 2))
        self.assertEqual(retail['meta']['capturedAt'], AT)
        self.assertEqual((self.raw, self.metadata), original)
        catalog = build_catalog(self.h, retail, {'base_code':'USD','rates':{'JPY':160.661847},'sourceAt':AT}, ids, {}, AT, proofs)
        self.assertEqual(catalog['items'][0]['matchStatus'], 'verified')
        self.assertEqual(catalog['items'][0]['ckSourceIdentity']['scryfallId'], self.old['id'])
        self.assertEqual(catalog['items'][0]['ckRetailUsd'], 1699.99)

    def test_saved_unmapped_retail_is_repaired_at_the_real_index_boundary(self):
        _, ids = self.proofs()
        retail = compact_retail(self.raw, self.metadata, {('7ed', '325', 'foil')}, AT)
        old = copy.deepcopy(retail)
        indexed = ck_identity_index(retail['cards'], ids)
        self.assertIn(('7ed', '325*', 'foil'), indexed)
        self.assertEqual(indexed[('7ed', '325*', 'foil')][0]['sku'], 'F7ED-325')
        self.assertEqual(retail, old)

    def test_current_feed_keeps_source_identity_and_quote_evidence(self):
        proofs, ids = self.proofs()
        # Synthetic price and stock exercise the positive fresh-feed branch.
        raw = copy.deepcopy(self.raw)
        raw['data'][0]['condition_values'].update(nm_price='100.00', nm_qty=3)
        self.h['items'][0]['source'] = 'hareruya-purchase-api'
        retail = compact_retail(raw, self.metadata, {('7ed', '325*', 'foil')}, AT, identities=ids)
        feed = build_feed(self.h, retail, {'base_code':'USD','rates':{'JPY':160.661847},'sourceAt':AT},
                          ids, {}, AT, resolutions=proofs)
        self.assertEqual(len(feed['items']), 1)
        row = feed['items'][0]
        self.assertEqual(row['ckSourceIdentity']['scryfallId'], self.old['id'])
        self.assertEqual(row['ckIdentityRepairEvidence']['targetIdentity']['id'], self.new['id'])
        self.assertEqual((row['ckRetailUsd'], row['ckNmQty'], row['ckCapturedAt']), (100.0, 3, AT))

    def test_unique_ordinary_foil_star_relation_requires_every_official_field(self):
        for changes in ({'lang':'ja'}, {'set':'8ed'}, {'name':'Other Card'},
                        {'oracle_id':'different'}, {'oracle_id':None},
                        {'illustration_id':'different'}, {'illustration_id':None}, {'frame':'2003'},
                        {'collector_number':'325a'}, {'collector_number':'326★'},
                        {'finishes':['foil','nonfoil']}, {'finishes':['etched']},
                        {'promo_types':['etched']}, {'oversized':True}):
            with self.subTest(changes=changes):
                self.assertEqual(build_ck_foil_split_proofs([self.old,{**self.new,**changes}]), {})
        self.assertEqual(build_ck_foil_split_proofs([{**self.old,'finishes':['foil','nonfoil']},self.new]), {})
        self.assertEqual(build_ck_foil_split_proofs([self.old,self.new,{**self.new,'id':'rival'}]), {})
        self.assertEqual(build_ck_foil_split_proofs([self.old,{**self.old,'id':'rival'},self.new]), {})

    def test_source_ck_identity_and_finish_cannot_conflict_with_the_proof(self):
        proofs = build_ck_foil_split_proofs([self.old,self.new],SOURCE,AT)
        base = {**self.metadata['cards'][0], 'foil': True, 'variation':'', 'edition':'7th Edition'}
        for changes in ({'scryfallId':'unknown'}, {'scryfallSet':'8ed'}, {'collectorNumber':'326'},
                        {'name':'Other'}, {'ckName':'Other'}, {'foil':False},
                        {'variation':'Surge Foil'}, {'variation':'Foil Etched'},
                        {'variation':'326 - Foil'}, {'variation':'Japanese'}, {'edition':'Japanese 7th Edition'}):
            with self.subTest(changes=changes):
                card = {**base,**changes}
                self.assertIs(repair_ck_foil_split(card,proofs),card)
        fixed = repair_ck_foil_split(base,proofs)
        self.assertIs(repair_ck_foil_split(fixed,proofs),fixed)
        damaged = copy.deepcopy(proofs)
        damaged[self.old['id']]['targetIdentity']['oracle_id']='different'
        self.assertIs(repair_ck_foil_split(base,damaged),base)

    def test_truncated_catalog_never_emits_partial_mapping(self):
        def truncated():
            yield self.old
            yield self.new
            raise ValueError('truncated catalog')
        with self.assertRaisesRegex(ValueError,'truncated catalog'):
            build_ck_foil_split_proofs(truncated())

    def test_explicit_ck_collector_suffix_must_belong_to_proven_split(self):
        proofs = build_ck_foil_split_proofs([self.old, self.new], SOURCE, AT)
        base = {**self.metadata['cards'][0], 'foil': True, 'edition': '7th Edition'}
        for collector in ('325a', '325b', '325A', '325ab', '326', '326★'):
            with self.subTest(rejected=collector):
                card = {**base, 'variation': collector + ' - Foil'}
                self.assertIs(repair_ck_foil_split(card, proofs), card)
        for collector in ('325', '325★', '325*'):
            with self.subTest(accepted=collector):
                card = {**base, 'variation': collector + ' - Foil'}
                self.assertEqual(repair_ck_foil_split(card, proofs)['scryfallId'], self.new['id'])


if __name__ == '__main__':
    unittest.main()
