"""Special physical treatments must never join on the old foil boolean alone."""
import contextlib
import copy
import gzip
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_japan_market import build, key, normalize, write, newer_ck_quote
from build_hareruya_frontend_payload import trim_item
import test_japan_market_builder as fixtures


class TreatmentMarketTests(unittest.TestCase):
    def test_recent_price_cannot_overwrite_another_treatment_or_collector(self):
        old = {'sku': 'FSLD-159', 'scryfallId': 'same', 'foil': True,
               'scryfallSet': 'sld', 'collectorNumber': '159', 'variation': '159 - Foil',
               'conditions': {'nm_price': 1, 'nm_qty': 2}}
        old_meta = {'generatedAt': '2026-12-09T00:00:00Z'}
        recent_meta = {'capturedAt': '2026-12-09T01:00:00Z'}
        for patch in [{'variation': '159 - Foil Etched'}, {'collectorNumber': '160'}, {'scryfallSet': 'slc'}, {'edition': 'Japanese'}]:
            newer = {**old, **patch, 'conditions': {'nm_price': 99, 'nm_qty': 9}}
            row, at, _ = newer_ck_quote(old, old_meta, newer, recent_meta)
            self.assertEqual(row['conditions'], old['conditions'])
            self.assertEqual(at, old_meta['generatedAt'])
    def fixture(self):
        data = fixtures.LosslessBuilderTests().fixture()
        title = '【EN】【エッチング・Foil】(589)《Arcane Signet》[SLD]'
        proof = {'treatment': 'etched', 'hareruyaTitle': title, 'ckSku': 'FESLD-589',
                 'ckVariation': '589 - Foil Etched', 'scryfallId': 'exact', 'officialFinish': 'etched'}
        data['hareruya_prices_light.json.gz']['items'][1].update(
            name='Arcane Signet', set='SLD', collectorNumber='589', foil=True, variation=title)
        data['hareruya_opportunity_catalog.json.gz']['items'][0].update(
            name='Arcane Signet', set='SLD', collectorNumber='589', finish='etched', treatmentEvidence=proof)
        ck = {'scryfallId': 'exact', 'name': 'Arcane Signet', 'foil': True,
              'ckUrl': 'https://example.test/signet', 'conditions': {'nm_price': 1, 'nm_qty': 2}}
        data['data.json.gz']['cards'] = [
            {**ck, 'sku': 'FESLD-589', 'variation': '589 - Foil Etched'},
            {**ck, 'sku': 'FSLD-589', 'variation': '589 - Foil', 'conditions': {'nm_price': 0.01, 'nm_qty': 99}},
        ]
        official = {'id': 'exact', 'name': 'Arcane Signet', 'set': 'sld', 'collector_number': '589',
                    'lang': 'en', 'finishes': ['nonfoil', 'foil', 'etched']}
        return data, official

    def render(self, data, official):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in data.items(): write(name, value, root)
            catalog = root / 'official.jsonl.gz'
            with gzip.open(catalog, 'wt') as f: f.write(json.dumps(official) + '\n')
            with contextlib.redirect_stdout(io.StringIO()): build(root, root / 'out', catalog_path=catalog)
            return {name: json.loads(gzip.decompress((root / 'out' / name).read_bytes()))
                    for name in ['japan-market.json.gz', 'japan-opportunities.json.gz']}

    def test_etched_and_ordinary_foil_share_sid_but_not_prices_or_stock(self):
        data, official = self.fixture()
        out = self.render(data, official)
        routes = [r for r in out['japan-opportunities.json.gz']['items'] if r['buy']['store'] == 'hareruya']
        self.assertEqual(len(routes), 1)
        route = routes[0]
        self.assertEqual(route['finish'], 'etched')
        self.assertEqual(route['sale']['sourceProductId'], 'FESLD-589')
        self.assertEqual(route['sale']['priceJpy'], 150)
        self.assertEqual(route['sale']['quantity'], 2)
        self.assertEqual(route['buy']['treatmentEvidence']['officialFinish'], 'etched')
        self.assertIn('|t:etched|', route['id'])
        self.assertEqual(key('exact', True, 'EN'), 'exact|1|EN')
        self.assertIsNone(normalize({'finish': 'etched', 'foil': True})['foil'])

    def test_explicit_etched_uses_official_evidence_despite_legacy_false_flag(self):
        data, official = self.fixture()
        data['data.json.gz']['cards'][0]['foil'] = False
        routes = self.render(data, official)['japan-opportunities.json.gz']['items']
        routes = [r for r in routes if r['buy']['store'] == 'hareruya']
        self.assertEqual(len(routes), 1)
        self.assertEqual((routes[0]['finish'], routes[0]['sale']['sourceProductId']), ('etched', 'FESLD-589'))

    def test_proven_wrong_collector_peer_does_not_poison_the_real_print(self):
        data, official = self.fixture()
        data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0],
            'sku': 'BAD-SOURCE', 'scryfallSet': 'sld', 'collectorNumber': '589', 'variation': '999 - Quantum Foil'})
        routes = self.render(data, official)['japan-opportunities.json.gz']['items']
        self.assertEqual(len([r for r in routes if r['buy']['store'] == 'hareruya']), 1)

    def test_missing_or_conflicting_special_evidence_does_not_publish_a_route(self):
        for case in ['no_etched_ck', 'no_source_proof', 'wrong_source_title', 'official_foil_only', 'wrong_official_number', 'wrong_ck_variation', 'actual_ck_other_treatment', 'duplicate_etched_ck', 'unknown_ck_peer', 'mixed_ck_peer', 'contradictory_bool_peer', 'changed_source_collector', 'changed_source_set', 'changed_proof_title_collector', 'wrong_ck_set', 'wrong_ck_collector']:
            with self.subTest(case=case):
                data, official = self.fixture()
                proof = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                if case == 'no_etched_ck': data['data.json.gz']['cards'].pop(0)
                elif case == 'no_source_proof': proof.pop('treatmentEvidence')
                elif case == 'wrong_source_title': data['hareruya_prices_light.json.gz']['items'][1]['variation'] = '【EN】【Foil】(589)《Arcane Signet》[SLD]'
                elif case == 'official_foil_only': official['finishes'] = ['foil']
                elif case == 'wrong_official_number': official['collector_number'] = '590'
                elif case == 'wrong_ck_variation': proof['treatmentEvidence']['ckVariation'] = '589 - Foil'
                elif case == 'actual_ck_other_treatment': data['data.json.gz']['cards'][0]['variation'] = '589 - Halo Foil'
                elif case == 'duplicate_etched_ck': data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0], 'sku': 'DUPLICATE', 'conditions': {'nm_price': 0.01, 'nm_qty': 99}})
                elif case in ['unknown_ck_peer', 'mixed_ck_peer']:
                    data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0], 'sku': 'UNKNOWN',
                        'variation': '589 - Quantum Foil' if case == 'unknown_ck_peer' else '589 - Foil - Foil Etched'})
                elif case == 'contradictory_bool_peer':
                    data['data.json.gz']['cards'].append({**data['data.json.gz']['cards'][0], 'sku': 'CONTRADICTORY', 'foil': False})
                elif case == 'changed_source_collector':
                    source = data['hareruya_prices_light.json.gz']['items'][1]
                    source.update(collectorNumber='590', variation=source['variation'].replace('(589)', '(590)'))
                elif case == 'changed_source_set':
                    source = data['hareruya_prices_light.json.gz']['items'][1]
                    source.update(set='SLC', variation=source['variation'].replace('[SLD]', '[SLC]'))
                elif case == 'changed_proof_title_collector':
                    evidence = proof['treatmentEvidence']
                    evidence['hareruyaTitle'] = evidence['hareruyaTitle'].replace('(589)', '(590)')
                elif case == 'wrong_ck_set': data['data.json.gz']['cards'][0]['scryfallSet'] = 'slc'
                elif case == 'wrong_ck_collector': data['data.json.gz']['cards'][0]['collectorNumber'] = '999'
                out = self.render(data, official)
                self.assertFalse([r for r in out['japan-opportunities.json.gz']['items'] if r['buy']['store'] == 'hareruya'])

    def test_hareruya_sale_requires_current_source_matching_saved_special_proof(self):
        for case in ['unchanged', 'foil', 'collector', 'set']:
            with self.subTest(case=case):
                data, official = self.fixture()
                source = data['hareruya_prices_light.json.gz']['items'][1]
                source.update(retailVerified=True, sale={'EN': {'NM': 1}},
                              saleStock={'EN': {'NM': 3}}, saleCapturedAt='2026-12-09T00:00:00Z')
                data['data.json.gz']['cards'][0].update(foil=False, cashUsd=10, qtyBuying=5)
                if case == 'foil': source['variation'] = source['variation'].replace('エッチング・Foil', 'Foil')
                elif case == 'collector': source.update(collectorNumber='590', variation=source['variation'].replace('(589)', '(590)'))
                elif case == 'set': source.update(set='SLC', variation=source['variation'].replace('[SLD]', '[SLC]'))
                routes = self.render(data, official)['japan-opportunities.json.gz']['items']
                routes = [r for r in routes if r['sale']['store'] == 'hareruya' and r['buy']['store'] == 'ck']
                self.assertEqual(len(routes), 1 if case == 'unchanged' else 0)
                if routes: self.assertEqual(routes[0]['finish'], 'etched')

    def test_actual_compact_payload_recovers_same_snapshot_title_on_both_trade_sides(self):
        for case in ['same', 'different_name', 'different_set', 'different_collector', 'different_foil',
                     'different_buy', 'different_stock', 'different_time', 'duplicate_source', 'conflicting_existing_title']:
            with self.subTest(case=case):
                data, official = self.fixture()
                row = data['hareruya_prices_light.json.gz']['items'][1]
                row.update(retailVerified=True, sale={'EN': {'NM': 1}}, saleStock={'EN': {'NM': 3}},
                           saleCapturedAt='2026-12-09T00:00:00Z')
                data['data.json.gz']['cards'][0].update(foil=False, cashUsd=10, qtyBuying=5)
                full = copy.deepcopy(data['hareruya_prices_light.json.gz'])
                full['meta']['generatedAt'] = '2026-12-09T00:00:00Z'
                light = {'meta': copy.deepcopy(full['meta']), 'items': [trim_item(r) for r in full['items']]}
                self.assertNotIn('variation', light['items'][1])
                source = full['items'][1]
                patches = {'different_name': {'name': 'Another Card'}, 'different_set': {'set': 'SLC'},
                    'different_collector': {'collectorNumber': '590'}, 'different_foil': {'foil': False},
                    'different_buy': {'buy': {'EN': 1}}, 'different_stock': {'saleStock': {'EN': {'NM': 99}}},
                    'different_time': {'saleCapturedAt': '2026-12-08T00:00:00Z'}}
                source.update(patches.get(case, {}))
                if case == 'duplicate_source': full['items'].append(copy.deepcopy(source))
                if case == 'conflicting_existing_title': light['items'][1]['variation'] = source['variation'].replace('エッチング・Foil', 'Foil')
                data['hareruya_prices.json'] = full
                data['hareruya_prices_light.json.gz'] = light
                out = self.render(data, official)
                routes = out['japan-opportunities.json.gz']['items']
                forward = [r for r in routes if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']
                reverse = [r for r in routes if r['sale']['store'] == 'hareruya' and r['buy']['store'] == 'ck']
                self.assertEqual(len(forward), 1 if case == 'same' else 0)
                self.assertEqual(len(reverse), 1 if case == 'same' else 0)

    def test_corrupt_or_mismatched_full_title_snapshot_cannot_publish_partial_recovery(self):
        from build_japan_market import restore_authoritative_titles
        data, _ = self.fixture()
        full = data['hareruya_prices_light.json.gz']
        light = {'meta': copy.deepcopy(full['meta']), 'items': [trim_item(r) for r in full['items']]}
        before = copy.deepcopy(light)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'full.json'
            path.write_text(json.dumps(full)+' invalid tail')
            with self.assertRaises(ValueError): restore_authoritative_titles(light, path)
            path.write_text(json.dumps(full))
            with self.assertRaises(ValueError): restore_authoritative_titles(light, path)
            full['meta']['generatedAt'] = 'different-source-time'
            path.write_text(json.dumps(full))
            with self.assertRaises(ValueError): restore_authoritative_titles(light, path)
        self.assertEqual(light, before)

    def test_both_explicit_halo_labels_support_missing_promo_flag_but_not_a_conflict(self):
        for promos, expected in [([], 1), (['halofoil'], 1), (['galaxyfoil'], 0)]:
            with self.subTest(promos=promos):
                data, official = self.fixture()
                title = '【EN】【ハロー・Foil】(589)《Arcane Signet》[SLD]'
                data['hareruya_prices_light.json.gz']['items'][1]['variation'] = title
                proof = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                proof['finish'] = 'halofoil'
                proof['treatmentEvidence'].update(treatment='halofoil', hareruyaTitle=title, ckVariation='589 - Halo Foil', officialFinish='foil')
                data['data.json.gz']['cards'][0]['variation'] = '589 - Halo Foil'
                official.update(finishes=['foil'], promo_types=promos)
                out = self.render(data, official)
                routes = [r for r in out['japan-opportunities.json.gz']['items'] if r['buy']['store'] == 'hareruya']
                self.assertEqual(len(routes), expected)

    def test_planeswalker_deck_ordinary_foil_keeps_official_promo_evidence_in_join(self):
        for promos, expected in [(['planeswalkerdeck'], 1), ([], 0)]:
            with self.subTest(promos=promos):
                data, official = self.fixture()
                data['hareruya_prices_light.json.gz']['items'][1]['variation'] = '【EN】【Foil】(589)《Arcane Signet》[SLD]'
                proof = data['hareruya_opportunity_catalog.json.gz']['items'][0]
                proof.update(finish='foil')
                proof.pop('treatmentEvidence')
                data['data.json.gz']['cards'] = [{**data['data.json.gz']['cards'][0], 'variation': 'Planeswalker Deck Foil'}]
                official.update(finishes=['foil'], promo_types=promos)
                out = self.render(data, official)
                routes = [r for r in out['japan-opportunities.json.gz']['items'] if r['buy']['store'] == 'hareruya']
                self.assertEqual(len(routes), expected)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_browser_requires_same_named_treatment_and_supports_group_and_exact_filters(self):
        script = r"""
const assert=require('node:assert/strict'), c=require('./market-core.js');
const q={productType:'card',condition:'NM',verified:true,scryfallId:'same',language:'EN',finish:'etched',treatmentEvidence:{treatment:'etched',scryfallId:'same'}};
const r={productType:'card',finish:'etched',sale:{...q,store:'ck'},buy:{...q,store:'hareruya'}};
assert(c.eligibleOpportunity(r));
for(const patch of [{finish:'foil'}, {finish:'halofoil'}, {treatmentEvidence:null}, {treatmentEvidence:{treatment:'etched',scryfallId:'wrong'}}]){
 assert(!c.eligibleOpportunity({...r,buy:{...r.buy,...patch}}));
}
assert(c.matchesFinish({finish:'halofoil'},'special'));
assert(c.matchesFinish({finish:'halofoil'},'halofoil'));
assert(!c.matchesFinish({finish:'halofoil'},'foil'));
assert(!c.matchesFinish({finish:'etched'},'special'));
assert(!c.matchesFinish({finish:'unknown'},'special'));
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__': unittest.main()
