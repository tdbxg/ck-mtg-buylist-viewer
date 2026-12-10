"""The cloud join must use the same proven legacy CK foil identity repair."""
import contextlib
import copy
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import test_japan_market_builder as fixtures
from build_japan_market import build, write


class FoilSplitMarketTests(unittest.TestCase):
    def fixture(self):
        data = fixtures.LosslessBuilderTests().fixture()
        data['hareruya_prices_light.json.gz']['items'][1].update(
            name='Adarkar Wastes', set='7ED', collectorNumber='325★', foil=True,
            buy={'EN': 3000}, buyCapturedAt='2026-12-04T00:00:00Z')
        data['hareruya_opportunity_catalog.json.gz']['items'][0].update(
            name='Adarkar Wastes', set='7ed', collectorNumber='325★', finish='foil',
            scryfallId='star-foil')
        raw = {'sku': 'F7ED-325', 'scryfallId': 'old-nonfoil', 'name': 'Adarkar Wastes',
               'scryfallSet': '7ed', 'collectorNumber': '325', 'foil': True, 'variation': '',
               'conditions': {'nm_price': 10, 'nm_qty': 2},
               'ckUrl': 'https://example.test/adarkar-foil'}
        data['data.json.gz']['cards'] = [raw]
        data['hareruya_ck_retail.json.gz'] = {'meta': {'capturedAt': '2026-12-04T01:00:00Z',
            'sourceCreatedAtRaw': 'original CK timestamp'},
            'cards': [{**raw, 'conditions': {'nm_price': 12, 'nm_qty': 4}}]}
        original = {'id': 'old-nonfoil', 'name': 'Adarkar Wastes', 'oracle_id': 'same-oracle',
                    'set': '7ed', 'collector_number': '325', 'lang': 'en',
                    'finishes': ['nonfoil'], 'illustration_id': 'same-art',
                    'frame': '1997', 'layout': 'normal', 'border_color': 'white'}
        target = {**original, 'id': 'star-foil', 'collector_number': '325★',
                  'finishes': ['foil'], 'border_color': 'black'}
        return data, [original, target]

    def render(self, data, official):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in data.items(): write(name, value, root)
            path = root / 'official.jsonl.gz'
            with gzip.open(path, 'wt') as stream:
                for card in official: stream.write(json.dumps(card) + '\n')
            with contextlib.redirect_stdout(io.StringIO()): build(root, root / 'out', catalog_path=path)
            return json.loads(gzip.decompress((root/'out/japan-opportunities.json.gz').read_bytes()))['items']

    def test_legacy_foil_identity_reaches_cloud_spread_with_original_price_and_stock(self):
        data, official = self.fixture()
        before = copy.deepcopy(data)
        rows = [r for r in self.render(data, official) if r['sale']['store']=='ck' and r['buy']['store']=='hareruya']
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row['scryfallId'], row['finish']), ('star-foil', 'foil'))
        self.assertEqual((row['sale']['originalPrice'], row['sale']['quantity']), (12, 4))
        self.assertEqual(row['sale']['capturedAt'], '2026-12-04T01:00:00Z')
        self.assertEqual(row['sale']['sourceScryfallId'], 'old-nonfoil')
        self.assertTrue(row['sale']['ckIdentityRepairEvidence'])
        self.assertRegex(row['sale']['ckIdentityRepairEvidence']['source'], r'^sha256:[0-9a-f]{64}$')
        self.assertEqual(data, before)

    def test_missing_or_ambiguous_official_foil_relationship_does_not_create_cloud_spread(self):
        for mode in ('no_target', 'another_oracle', 'two_targets', 'different_art', 'ck_nonfoil'):
            with self.subTest(mode=mode):
                data, official = self.fixture()
                if mode == 'no_target': official.pop()
                elif mode == 'another_oracle': official[1]['oracle_id'] = 'other'
                elif mode == 'two_targets': official.append({**official[1], 'id':'another-foil'})
                elif mode == 'different_art': official[1]['illustration_id'] = 'other-art'
                elif mode == 'ck_nonfoil':
                    data['data.json.gz']['cards'][0]['foil'] = False
                    data['hareruya_ck_retail.json.gz']['cards'][0]['foil'] = False
                self.assertFalse([r for r in self.render(data, official) if r['sale']['store']=='ck' and r['buy']['store']=='hareruya'])

    def test_explicit_ck_suffix_is_preserved_as_a_physical_print_constraint(self):
        for collector, expected in (('325a', 0), ('325b', 0), ('325★', 1), ('325*', 1)):
            with self.subTest(collector=collector):
                data, official = self.fixture()
                for name in ('data.json.gz', 'hareruya_ck_retail.json.gz'):
                    data[name]['cards'][0]['variation'] = collector + ' - Foil'
                rows = [r for r in self.render(data, official)
                        if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']
                self.assertEqual(len(rows), expected)
                if rows:
                    self.assertEqual((rows[0]['sale']['originalPrice'], rows[0]['sale']['quantity']), (12, 4))
                    self.assertEqual(rows[0]['sale']['capturedAt'], '2026-12-04T01:00:00Z')
