"""Lossless listing and conservative spread publication regression checks."""
import contextlib
import gzip
import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path
import sys
import tempfile
import tracemalloc
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_japan_market import bigweb_indexes, build, chinese_name_index, condition, identity_references, make_offer, name_matches_identity, normalize, raw_records, resolve_bigweb, trusted_chinese_name, write
from collect_japan_shops import parse_bigmagic, resolve


class LosslessBuilderTests(unittest.TestCase):
    def test_final_market_keeps_proven_token_label_but_not_an_ordinary_card(self):
        for layout, type_line, expected in [('token', 'Token Artifact — Blood', 1),
                                            ('normal', 'Artifact — Blood', 0)]:
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as tmp:
                fixture = self.fixture()
                fixture['hareruya_prices_light.json.gz']['items'][1]['name'] = 'Blood Token'
                fixture['hareruya_opportunity_catalog.json.gz']['items'][0].update(name='Blood Token', set='sld', collectorNumber='2180')
                fixture['data.json.gz']['cards'] = [{'sku': 'SLD-2180', 'scryfallId': 'exact', 'name': 'Blood',
                    'foil': False, 'variation': '2180 - Non-Foil', 'conditions': {'nm_price': 1, 'nm_qty': 2},
                    'ckUrl': 'https://example.test/blood'}]
                root = Path(tmp)
                for name, value in fixture.items(): write(name, value, root)
                catalog = root / 'catalog.jsonl.gz'
                with gzip.open(catalog, 'wt') as handle:
                    handle.write(json.dumps({'id': 'exact', 'name': 'Blood', 'set': 'sld', 'collector_number': '2180',
                        'lang': 'en', 'finishes': ['nonfoil'], 'layout': layout, 'type_line': type_line}) + '\n')
                refs = identity_references(fixture['data.json.gz']['cards'], catalog, {'exact'})
                self.assertEqual('tokenEvidence' in refs['exact'], bool(expected))
                self.assertEqual(name_matches_identity({'scryfallId': 'exact', 'name': 'Blood Token'}, refs), bool(expected))
                with contextlib.redirect_stdout(io.StringIO()): build(root, root / 'out', catalog_path=catalog)
                with gzip.open(root / 'out/japan-opportunities.json.gz', 'rt') as handle: rows = json.load(handle)['items']
                matched = [r for r in rows if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']
                self.assertEqual(len(matched), expected)

    def test_official_alias_words_do_not_hide_real_ck_finish_markers(self):
        for variation, expected in [('Galaxy Sword', 1), ('Galaxy Sword - Foil Stamped', 0), ('Galaxy Foil', 0)]:
            with self.subTest(variation=variation), tempfile.TemporaryDirectory() as tmp:
                fixture = self.fixture()
                fixture['data.json.gz']['cards'] = [{'sku': 'SLD-2', 'scryfallId': 'exact', 'name': 'Known',
                    'foil': False, 'variation': variation, 'conditions': {'nm_price': 1, 'nm_qty': 2},
                    'ckUrl': 'https://example.test/known'}]
                fixture['hareruya_opportunity_catalog.json.gz']['items'][0]['set'] = 'sld'
                root = Path(tmp)
                for name, value in fixture.items(): write(name, value, root)
                catalog = root / 'catalog.jsonl.gz'
                with gzip.open(catalog, 'wt') as handle:
                    handle.write(json.dumps({'id': 'exact', 'oracle_id': 'known', 'name': 'Known',
                        'flavor_name': 'Galaxy Sword', 'set': 'sld', 'collector_number': '2',
                        'lang': 'en', 'finishes': ['nonfoil', 'foil']}) + '\n')
                with contextlib.redirect_stdout(io.StringIO()): build(root, root / 'out', catalog_path=catalog)
                with gzip.open(root / 'out/japan-opportunities.json.gz', 'rt') as handle:
                    rows = json.load(handle)['items']
                matched = [r for r in rows if r['sale']['store'] == 'ck' and r['buy']['store'] == 'hareruya']
                self.assertEqual(len(matched), expected)

    def test_final_market_identity_check_keeps_official_slx_dual_name(self):
        ub = {'id': 'sld-rick', 'oracle_id': 'shared-oracle', 'set': 'sld',
              'collector_number': '143', 'lang': 'en', 'name': "Greymond, Avacyn's Stalwart",
              'printed_name': 'Rick, Steadfast Leader', 'finishes': ['nonfoil']}
        uw = {**ub, 'id': 'slx-greymond', 'set': 'slx', 'collector_number': '18'}
        uw.pop('printed_name')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'default.jsonl.gz'
            with gzip.open(path, 'wt') as handle:
                for card in (uw, ub): handle.write(json.dumps(card) + '\n')
            refs = identity_references([], path, {'slx-greymond'})
        row = {'scryfallId': 'slx-greymond', 'name': "Greymond, Avacyn's Stalwart // Rick, Steadfast Leader"}
        self.assertTrue(name_matches_identity(row, refs))
        self.assertFalse(name_matches_identity({**row, 'name': 'Rick, Steadfast Leader'}, refs))
        self.assertFalse(name_matches_identity({**row, 'name': "Greymond, Avacyn's Stalwart // Unknown Card"}, refs))

    def test_non_sl_reprint_alias_requires_the_exact_official_print(self):
        source = {'id': 'sld-honda', 'oracle_id': 'baldin-oracle', 'set': 'sld',
                  'collector_number': '428', 'lang': 'en', 'name': 'Baldin, Century Herdmaster',
                  'printed_name': 'E. Honda, Sumo Champion', 'finishes': ['nonfoil']}
        target = {**source, 'id': 'tdc-baldin', 'set': 'tdc', 'collector_number': '110'}
        target.pop('printed_name')
        row = {'scryfallId': target['id'], 'set': 'TDC', 'identityResolved': True,
               'name': target['name'] + ' // ' + source['printed_name']}
        ck = [{'scryfallId': target['id'], 'name': target['name']}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'default.jsonl.gz'
            with gzip.open(path, 'wt') as handle:
                for card in (target, source): handle.write(json.dumps(card) + '\n')
            refs = identity_references(ck, path, {target['id']}, [row])
        self.assertTrue(name_matches_identity(row, refs))
        self.assertFalse(name_matches_identity({**row, 'name': source['printed_name']}, refs))
        self.assertFalse(name_matches_identity({**row, 'name': target['name'] + ' // Unknown Card'}, refs))

    def test_input_coverage_counts_are_distinct_from_matches_and_positive_routes(self):
        fixture = self.fixture()
        source_coverage = {'series':426, 'partitions':426, 'complete':False, 'languages':['EN'],
                           'completedWithin24Hours':16, 'neverCompletedPartitions':22}
        fixture['hareruya_prices_light.json.gz']['meta']['catalogCoverage'] = source_coverage
        fixture['hareruya_prices_light.json.gz']['items'].append({'productId':'2', 'name':'Known',
            'language':'JP', 'buy':{'JP':300}, 'sale':{'JP':{'NM':400}}, 'foil':False})
        fixture['data.json.gz']['cards'] = [
            {'sku':'ABC-2', 'scryfallId':'exact', 'name':'Known', 'set':'abc', 'collectorNumber':'2',
             'foil':False, 'conditions':{'nm_price':10, 'nm_qty':1}, 'ckUrl':'https://example.test/known'},
            {'sku':'MISSING-1', 'name':'Unmatched', 'foil':False}]
        with tempfile.TemporaryDirectory() as tmp:
            for name, value in fixture.items(): write(name, value, tmp)
            with contextlib.redirect_stdout(io.StringIO()): manifest = build(tmp, Path(tmp) / 'out')
        diagnostics = manifest['meta']['coverageDiagnostics']
        self.assertEqual(diagnostics, {'ckFullRows':2, 'ckMissingIdentity':1, 'hareruyaRows':4,
            'hareruyaEnglishRows':3, 'hareruyaPositiveBuyRows':3, 'hareruyaVerifiedEnglishRows':1,
            'hareruyaNmRetailRows':1, 'hareruyaCatalogCoverage':source_coverage})
        self.assertFalse(diagnostics['hareruyaCatalogCoverage']['complete'])
        self.assertNotEqual(diagnostics['hareruyaRows'], manifest['meta']['opportunities'])

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_ui_explains_input_coverage_and_counts_unique_prints_without_changing_routes(self):
        from test_market_filters import BROWSER_HARNESS
        harness = BROWSER_HARNESS.replace("querySelector:()=>({reset()", "querySelector:selector=>selector==='.resultbar .summary-note'?node('summaryNote'):({reset()")
        harness = harness.replace("globalThis.getState=", "globalThis.setCoverage=d=>{payload.meta.coverageDiagnostics=d;payload.stores.push({id:'bigweb_online',name:'BIGWEB',retail:{quotes:10,inStockQuotes:3,verifiedQuotes:6,complete:true}});renderSources();};\n globalThis.getState=")
        script = harness + r'''
const app=makeApp('opportunities'),now=new Date().toISOString();
const side={condition:'NM',productType:'card',verified:true,scryfallId:'one',language:'EN',finish:'nonfoil',capturedAt:now};
const row={id:'route1',name:'One',language:'EN',finish:'nonfoil',sale:{...side,store:'ck',priceJpy:1000,quantity:1},buy:{...side,store:'hareruya',priceJpy:1200}};
app.setData([row,{...row,id:'route2',buy:{...row.buy,store:'cardrush'}},{...row,id:'route3',finish:'foil',sale:{...row.sale,finish:'foil'},buy:{...row.buy,finish:'foil'}}]);
assert.equal(app.nodes.resultCount.textContent,'3');
assert.match(app.nodes.summaryNote.textContent,/2 个不同版本/);
assert.match(app.nodes.summaryNote.textContent,/多条跨店路线/);
app.nodes.buyer.value='hareruya';app.nodes.buyer.events.change();
assert.equal(app.nodes.resultCount.textContent,'2');assert.match(app.nodes.summaryNote.textContent,/2 个不同版本/);
app.setCoverage({ckFullRows:100,ckMissingIdentity:5,hareruyaRows:80,hareruyaEnglishRows:60,hareruyaPositiveBuyRows:70,hareruyaVerifiedEnglishRows:40,hareruyaNmRetailRows:12,hareruyaCatalogCoverage:{series:426,partitions:426,completedWithin24Hours:16,neverCompletedPartitions:22}});
const details=app.nodes.sourceDetails.innerHTML;
assert.match(details,/CK 商品 100 条/);assert.match(details,/不代表店铺全量/);
assert.match(details,/公开 NM 售价的 100%/);assert.match(details,/公开销售目录，含不同品相及缺货商品/);
assert.doesNotMatch(details,/范围：NM 单卡目录/);assert.match(details,/16 个分区在近 24 小时/);
const csv=app.csv();csv.then(text=>{assert.match(text,/1000/);}).catch(error=>{console.error(error);process.exitCode=1;});
'''
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pdf_provenance_and_customer_limit_survive_publication(self):
        row = {'id': 'pdf-p1-r1-c1', 'name': 'Chrome Mox', 'language': 'EN', 'foil': False,
               'sourceFile': 'SLZ.pdf', 'sourcePage': 1, 'sourceRow': 1, 'sourceCol': 1,
               'sourceDocumentDate': '2026-12-03', 'sourceUpdatedAtRaw': '12/03 更新版',
               'perCustomerLimit': 4}
        offer = make_offer(row, 'dorasuta_otaroad_mtg', 20000, '2026-12-04T00:00:00Z', 'https://example.test/SLZ.pdf', source=row)
        self.assertIsNone(offer['quantity'])
        for field in ('sourceFile', 'sourcePage', 'sourceRow', 'sourceCol', 'sourceDocumentDate', 'sourceUpdatedAtRaw', 'perCustomerLimit'):
            self.assertEqual(offer[field], row[field])

    def test_large_public_export_has_bounded_serialization_memory(self):
        # Repeated real-shaped quotes make output much larger than the input
        # object graph. Serializing the whole document used to exceed the
        # publisher's memory limit after BIGWEB passed 80,000 listings.
        row = {'name': '日本語のカード名' * 128, 'quotes': [{'priceJpy': 1200, 'foil': False}]}
        value = {'items': [row] * 6000}
        with tempfile.TemporaryDirectory() as tmp:
            tracemalloc.start()
            try:
                write('large.json.gz', value, tmp)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertLess(peak, 8 * 1024 * 1024)
            with gzip.open(Path(tmp) / 'large.json.gz', 'rt', encoding='utf-8') as stream:
                restored = json.load(stream)
            self.assertEqual(restored, value)

    def test_export_is_deterministic_and_preserves_previous_file_on_invalid_price(self):
        with tempfile.TemporaryDirectory() as tmp:
            value = {'items': [{'name': '晴屋 / BIGWEB', 'price': 123.5}]}
            for name in ('one.json.gz', 'two.json.gz'): write(name, value, tmp)
            previous = (Path(tmp) / 'one.json.gz').read_bytes()
            self.assertEqual(previous, (Path(tmp) / 'two.json.gz').read_bytes())
            with self.assertRaises(ValueError):
                write('one.json.gz', {'items': [value, {'price': float('nan')}]}, tmp)
            self.assertEqual(previous, (Path(tmp) / 'one.json.gz').read_bytes())

    def test_partial_bigweb_rows_are_visible_without_claiming_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in self.fixture().items(): write(name, value, root)
            snapshot = {'meta': {'snapshotId': 'partial-1', 'complete': False, 'coverage': 'verifiedPartialDirectory',
                                'rowsValidated': True, 'capturedAt': '2026-12-04T01:00:00Z', 'reportedItems': 100,
                                'observedItems': 1, 'scanFinished': False},
                        'stores': [], 'items': [{'id': 'bw1', 'sourceProductId': 'bw1', 'name': 'Original item',
                            'buyJpy': 900, 'language': 'EN', 'condition': 'NM', 'finish': 'nonfoil', 'foil': False,
                            'capturedAt': '2026-12-04T01:00:00Z', 'sourceUrl': 'https://www.bigweb.co.jp/ja/products/bw1',
                            'sourceSha256': 'a' * 64}]}
            path = root / 'partial.json.gz'; write(path.name, snapshot, root)
            with contextlib.redirect_stdout(io.StringIO()): result = build(root, root / 'out', bigweb_partial=path)
            store = next(s for s in result['stores'] if s['id'] == 'bigweb_online')
            self.assertEqual(store['displayQuotes'], 1)
            self.assertEqual(store['coverageStatus'], 'partial')
            self.assertFalse(result['meta']['bigwebComplete'])
            self.assertIsNone(result['meta']['bigwebCompletedAt'])
            self.assertEqual(store['catalogCoverage']['reportedItems'], 100)
            self.assertEqual(store['catalogItems'], 100)
            progress = root / 'progress.json'
            write(progress.name, {'retainedPreviousPartial': False, 'publishedSnapshotId': 'partial-1',
                                  'quarantineProductIds': ['bw1']}, root)
            with contextlib.redirect_stdout(io.StringIO()):
                refreshed = build(root, root / 'refresh', bigweb_partial=path, bigweb_progress=progress)
            retained_store = next(s for s in refreshed['stores'] if s['id'] == 'bigweb_online')
            self.assertEqual(retained_store['displayQuotes'], 0)
            self.assertEqual(retained_store['exclusions']['refreshQuarantined'], 1)
            write(progress.name, {'retainedPreviousPartial': True, 'publishedSnapshotId': 'different-round',
                                  'quarantineProductIds': ['bw1']}, root)
            with contextlib.redirect_stdout(io.StringIO()):
                unrelated = build(root, root / 'unrelated', bigweb_partial=path, bigweb_progress=progress)
            self.assertEqual(next(s for s in unrelated['stores'] if s['id'] == 'bigweb_online')['displayQuotes'], 1)
            with self.assertRaisesRegex(ValueError, 'completed directory snapshot'):
                build(root, root / 'rejected', bigweb_snapshot=path)
            snapshot['items'].append(dict(snapshot['items'][0])); write(path.name, snapshot, root)
            with self.assertRaisesRegex(ValueError, 'duplicated or lacks source evidence'):
                build(root, root / 'duplicate', bigweb_partial=path)
            snapshot['items'] = snapshot['items'][:1]; snapshot['items'][0].pop('sourceSha256'); write(path.name, snapshot, root)
            with self.assertRaisesRegex(ValueError, 'source evidence'):
                build(root, root / 'unproven', bigweb_partial=path)

    def fixture(self):
        return {
            'hareruya_prices_light.json.gz': {'meta': {'jpyCny': 0.05}, 'items': [
                {'productId': '1', 'name': 'Unmatched', 'language': 'EN', 'foil': None, 'buy': {'EN': 100}, 'image': 'https://source.test/one.jpg'},
                {'productId': '2', 'name': 'Known', 'language': 'EN', 'foil': False, 'buy': {'EN': 200}, 'image': 'https://source.test/two.jpg'},
                {'productId': '3', 'name': 'Zero', 'language': 'EN', 'foil': False, 'buy': {'EN': 0}},
            ]},
            'cardrush_buylist_raw.json.gz': {'meta': {}, 'items': [
                {'id': 11, 'mtg_ocha_product_id': 99, 'name': '既知/Known', 'language': '英語', 'pack_code': 'ABC', 'amount': 300, 'condition': '〔NM〕'},
                {'id': 12, 'mtg_ocha_product_id': 99, 'name': '既知/Known', 'language': '英語', 'pack_code': 'ABC', 'amount': 500, 'condition': '〔PLD〕'},
                {'id': 13, 'mtg_ocha_product_id': 100, 'name': '未知/Unknown', 'language': 'イタリア語', 'pack_code': 'ABC', 'amount': 80, 'condition': ''},
            ]},
            'cardrush_buylist_matched.json.gz': {'meta': {}, 'items': [
                {'ochaProductId': 99, 'cardRushName': '既知/Known', 'language': '英語', 'scryfallId': 'exact', 'foil': False, 'set': 'abc', 'collectorNumber': '2'},
            ]},
            'cardrush_hareruya_compare.json.gz': {'meta': {}, 'items': []},
            'hareruya_opportunity_catalog.json.gz': {'items': [
                {'productId': '2', 'name': 'Known', 'language': 'EN', 'matchStatus': 'verified', 'finish': 'nonfoil', 'scryfallId': 'exact', 'set': 'abc', 'collectorNumber': '2'},
            ]},
            'japan_shops_extra.json.gz': {'stores': [{'id': 'bigmagic', 'name': 'BM'}], 'items': [
                {'id': 'b1', 'store': 'bigmagic', 'sourceProductId': 'b1', 'name': 'Booster', 'language': 'EN', 'productType': 'sealed', 'unit': 'pack', 'buyJpy': 2000, 'matchStatus': 'sealedProduct', 'foil': None, 'finish': 'not_applicable', 'condition': 'unknown'},
            ]},
            'data.json.gz': {'meta': {'generatedAt': '2026-12-04T00:00:00Z'}, 'cards': []},
            'hareruya_ck_fx.json': {'rates': {'JPY': 150}},
        }

    def test_raw_unknown_and_condition_variants_are_preserved_once(self):
        f = self.fixture()
        rows = list(raw_records(*[f[n] for n in ('hareruya_prices_light.json.gz', 'cardrush_buylist_raw.json.gz', 'cardrush_buylist_matched.json.gz', 'cardrush_hareruya_compare.json.gz', 'hareruya_opportunity_catalog.json.gz', 'japan_shops_extra.json.gz')]))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]['foil'], None)
        self.assertEqual(rows[0]['image'], 'https://source.test/one.jpg')
        self.assertEqual({r['sourceProductId'] for r in rows if r['store'] == 'cardrush'}, {'11', '12', '13'})
        self.assertEqual([r['condition'] for r in rows if r['store'] == 'cardrush'], ['NM', 'PLD', 'NM'])
        self.assertEqual(rows[1]['scryfallId'], 'exact')

    def test_retained_shop_quotes_are_preserved_but_flagged_for_recheck(self):
        f = self.fixture()
        f['japan_shops_extra.json.gz']['stores'][0].update(status='retained', error='Source PDF changed; awaiting review')
        rows = list(raw_records(*[f[n] for n in ('hareruya_prices_light.json.gz', 'cardrush_buylist_raw.json.gz', 'cardrush_buylist_matched.json.gz', 'cardrush_hareruya_compare.json.gz', 'hareruya_opportunity_catalog.json.gz', 'japan_shops_extra.json.gz')]))
        retained = next(r for r in rows if r['store'] == 'bigmagic')
        self.assertEqual(retained['buyJpy'], 2000)
        self.assertTrue(retained['failed'])

    def test_manifest_hashes_complete_listing_and_condition_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'input'; output = root / 'output'
            for name, value in self.fixture().items(): write(name, value, source)
            old = output / 'japan-data' / ('cardrush-card-' + 'a' * 16 + '.json.gz')
            old.parent.mkdir(parents=True); old.write_bytes(b'old')
            with contextlib.redirect_stdout(io.StringIO()): manifest = build(source, output)
            self.assertFalse(old.exists())
            self.assertEqual(manifest['meta']['validQuotes'], 6)
            full = json.loads(gzip.decompress((output / 'japan-market.json.gz').read_bytes()))
            known = next(c for c in full['items'] if c['key'] == 'exact|0|EN')
            self.assertEqual(len(known['quotes']), 3)
            self.assertEqual(known['condition'], 'mixed')
            ids = []
            for shard in manifest['shards']:
                raw = (output / shard['url']).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), shard['sha256'])
                self.assertEqual(len(raw), shard['bytes'])
                items = json.loads(gzip.decompress(raw))['items']
                self.assertEqual(len(items), shard['rows'])
                quotes = [q for row in items for q in row['quotes']]
                self.assertEqual(len(quotes), shard['quotes'])
                self.assertTrue(all(q['store'] == shard['store'] and q['productType'] == shard['productType'] for q in quotes))
                ids.extend(q['id'] for q in quotes)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(len(ids), 6)

    def test_pack_not_treated_as_nonfoil_single(self):
        data = {'props': {'pageProps': {'typeId': 1, 'storePath': '/akihabara/buyinglist?id=1', 'data': [
            {'id': 5, 'rarity': 'Pack', 'name': 'Draft Booster', 'sub_name': '英語', 'series': 'ABC', 'buying_price': 1000},
            {'id': 6, 'rarity': 'Supply', 'name': 'Sleeves', 'series': '', 'buying_price': 20},
        ]}}}
        rows = parse_bigmagic('Magic The Gathering Non Foil<script id="__NEXT_DATA__">' + json.dumps(data) + '</script>')
        self.assertEqual(len(rows), 1)
        row = resolve(rows[0], {})
        self.assertEqual((row['productType'], row['unit'], row['foil'], row['matchStatus']), ('sealed', 'pack', None, 'sealedProduct'))

    def test_explicit_hareruya_packaging_is_sealed_without_changing_price(self):
        examples = [
            ('(36パック)《リミテッド・エディション アルファ ブースターBOX ●英語版》[LEA]', 'box'),
            ('(1パック)《テーロス ブースターパック ○日本語版》[THS]', 'pack'),
            ('(1パック)《マーベル コレクター・ブースター》《●英語版》[MSH]', 'pack'),
            ('《ストリクスヘイヴン Bundle》《●英語版》[SOS]', 'product'),
            ('Secret Lair Commander Deck: Hatsune Miku [SLD]', 'product'),
        ]
        for name, unit in examples:
            with self.subTest(name=name):
                row = normalize({'id': 'package', 'name': name, 'language': 'JP', 'buyJpy': 60000000, 'foil': False, 'condition': 'NM', 'scryfallId': 'wrong-single'})
                self.assertEqual((row['productType'], row['unit'], row['condition'], row['finish'], row['foil']), ('sealed', unit, 'unknown', 'unknown', None))
                self.assertEqual(row['buyJpy'], 60000000)
                self.assertNotIn('scryfallId', row)
                self.assertFalse(row['identityResolved'])
                if '英語版' in name: self.assertEqual((row['language'], row['sourceLanguage']), ('EN', 'JP'))

    def test_card_names_and_box_promo_markers_do_not_become_sealed(self):
        for name in ('Booster Tutor', "Teferi's Puzzle Box", 'テフェリーの細工箱', '【BOX特典】《Sol Ring》', '【ブースターBOX購入特典】《Sol Ring》', 'Sol Ring (Booster Box Promo)'):
            with self.subTest(name=name):
                self.assertEqual(normalize({'name': name})['productType'], 'card')

    def test_sealed_foreign_language_markers_and_starter_box_units(self):
        french = normalize({'name': '【FR】(36パック)【黒枠】《リバイズド ブースターBOX》《フランス語版》[3EDBB]', 'language': 'JP', 'buyJpy': 12345})
        self.assertEqual((french['language'], french['sourceLanguage'], french['unit'], french['buyJpy']), ('FR', 'JP', 'box', 12345))
        starter = normalize({'name': '1BOX (10スターター)《第4版 スターターパック 英語版》[4ED]', 'language': 'JP'})
        self.assertEqual((starter['productType'], starter['unit'], starter['language']), ('sealed', 'box', 'EN'))
        for marker, expected in [('ドイツ語版', 'DE'), ('イタリア語版', 'IT'), ('スペイン語版', 'ES'), ('ポルトガル語版', 'PT'), ('ロシア語版', 'RU'), ('韓国語版', 'KO'), ('中国語版', 'ZH'), ('簡体字中国語版', 'ZH-CN')]:
            with self.subTest(marker=marker):
                self.assertEqual(normalize({'name': f'ブースターBOX {marker}', 'language': 'JP'})['language'], expected)

    def test_sealed_conflicting_or_unsupported_language_is_unknown(self):
        for title in ('【FR】ブースターBOX 英語版', 'ブースターBOX ヘブライ語版'):
            row = normalize({'name': title, 'language': 'JP'})
            self.assertEqual((row['language'], row['sourceLanguage']), ('unknown', 'JP'))

    def test_packaging_language_collision_preserves_distinct_source_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); fixture = self.fixture()
            for lang in ('EN', 'JP'):
                fixture['hareruya_prices_light.json.gz']['items'].append({'productId': 'box', 'name': '(36パック)《Booster ブースターBOX ●英語版》[ABC]', 'language': lang, 'buy': {lang: 1000}, 'foil': False})
            for name, value in fixture.items(): write(name, value, root)
            with contextlib.redirect_stdout(io.StringIO()): manifest = build(root, root / 'out')
            data = json.loads(gzip.decompress((root / 'out/japan-market.json.gz').read_bytes()))
            boxes = [r for r in data['items'] if r['sourceProductId'] == 'box']
            self.assertEqual(len(boxes), 2)
            self.assertEqual({r['language'] for r in boxes}, {'EN', 'JP'})
            self.assertTrue(all(r['productType'] == 'sealed' and r['languageStatus'] == 'conflictingSourceLanguages' for r in boxes))
            self.assertEqual(len({q['id'] for r in boxes for q in r['quotes']}), 2)
            self.assertEqual(manifest['meta']['validQuotes'], 8)

    def test_bigweb_partial_identity_keeps_every_positive_quote_and_snapshot_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in self.fixture().items(): write(name, value, root)
            catalog = root / 'catalog.jsonl.gz'
            catalog.write_bytes(gzip.compress(json.dumps({'id': 'exact-bw', 'name': 'Known', 'lang': 'en', 'set': 'abc', 'collector_number': '2', 'finishes': ['foil', 'nonfoil']}).encode()))
            base = {'store': 'bigweb_online', 'name': 'Known', 'rawSet': 'ABC', 'collectorNumber': '2', 'language': 'EN', 'productType': 'card', 'finish': 'nonfoil', 'foil': False, 'condition': 'NM', 'buyJpy': 900, 'unit': 'card'}
            snapshot = {'meta': {'snapshotId': 'scan-1', 'completedAt': '2026-12-04T01:00:00Z', 'totalCatalogItems': 5, 'coverage': 'completePublicDirectory'},
                        'stores': [{'id': 'bigweb_online', 'name': 'BIGWEB'}], 'items': [
                            {**base, 'id': 'b1'}, {**base, 'id': 'b2', 'finish': 'etched', 'foil': None},
                            {**base, 'id': 'b3', 'collectorNumber': ''}, {**base, 'id': 'b4', 'buyJpy': 0}, {**base, 'id': 'b5', 'buyJpy': None}]}
            path = root / 'bigweb-complete.json.gz'; write(path.name, snapshot, root)
            with contextlib.redirect_stdout(io.StringIO()): manifest = build(root, root / 'out', path, catalog_path=catalog)
            store = next(s for s in manifest['stores'] if s['id'] == 'bigweb_online')
            self.assertEqual((store['displayQuotes'], store['verifiedQuotes'], store['catalogItems']), (3, 2, 5))
            self.assertEqual(store['snapshotId'], 'scan-1')
            self.assertEqual(store['coverageStatus'], 'snapshotComplete')
            self.assertEqual(store['exclusions']['nonPositivePrice'], 2)
            self.assertEqual(store['matchReasons'], {'verified': 2, 'specialFinish': 1})
            snapshot['meta'].pop('completedAt'); write(path.name, snapshot, root)
            with self.assertRaisesRegex(ValueError, 'completed directory snapshot'):
                build(root, root / 'out', path, catalog_path=catalog)

    def test_bigweb_numberless_unique_print_requires_exact_set_name_finish(self):
        cards = [{'id': 'one', 'name': 'Card', 'lang': 'en', 'set': 'abc', 'collector_number': '53', 'finishes': ['nonfoil', 'foil']}]
        index, unique = bigweb_indexes(cards, {})
        row = normalize({'id': 'b1', 'name': 'Card', 'rawSet': 'ABC', 'language': 'JP', 'foil': False, 'comment': '53'})
        matched = resolve_bigweb(row, index, unique)
        self.assertEqual((matched['matchStatus'], matched['scryfallId'], matched['collectorNumber']), ('verified', 'one', '53'))
        for change in ({'rawSet': 'ABC_EX'}, {'rawSet': 'XYZ'}, {'name': 'Other'}, {'finish': 'unknown'}, {'comment': '53 ※部分光沢'}, {'comment': '54'}, {'variant': '別イラスト'}):
            self.assertNotEqual(resolve_bigweb({**row, **change}, index, unique)['matchStatus'], 'verified')

    def test_bigweb_numberless_matching_counts_japanese_only_art(self):
        cards = [{'id': 'en-print', 'name': 'Karn', 'lang': 'en', 'set': 'war', 'collector_number': '1', 'finishes': ['nonfoil', 'foil']},
                 {'id': 'jp-print', 'name': 'Karn', 'lang': 'ja', 'set': 'war', 'collector_number': '1★', 'finishes': ['nonfoil', 'foil']}]
        index, unique = bigweb_indexes(cards, {})
        row = normalize({'id': 'b1', 'name': 'Karn', 'rawSet': 'WAR', 'language': 'JP', 'foil': False, 'comment': '1'})
        self.assertEqual(resolve_bigweb(row, index, unique)['matchStatus'], 'numberMissing')
        self.assertEqual(resolve_bigweb({**row, 'collectorNumber': '1'}, index, unique)['scryfallId'], 'en-print')

    def test_unknown_and_special_finishes_never_coerce_to_nonfoil(self):
        self.assertIsNone(normalize({'id': 1, 'finish': 'etched', 'foil': True})['foil'])
        self.assertEqual(normalize({'id': 1, 'foil': None})['finish'], 'unknown')
        self.assertEqual(condition('〔NM-〕'), 'PLD')
        self.assertEqual(condition('〔PR〕'), 'DAMAGED')
        self.assertEqual(condition('unspecified'), 'unknown')

    def test_chinese_display_requires_the_exact_english_name(self):
        index = chinese_name_index([
            {'scryfallId': 'wastes', 'name': 'Adarkar Wastes', 'cn': '阿达卡荒野'},
            {'scryfallId': 'armor', 'name': 'Armor of Faith', 'cn': '信念之铠'},
        ])
        self.assertEqual(trusted_chinese_name({'scryfallId': 'wastes', 'name': 'Adarkar Wastes', 'cn': '信念之铠'}, index)[0], '阿达卡荒野')
        self.assertEqual(trusted_chinese_name({'scryfallId': 'armor', 'name': 'Unknown Card', 'cn': '信念之铠'}, index)[0], '')
        # Even a reused print ID cannot transfer the other card's translation.
        self.assertEqual(trusted_chinese_name({'scryfallId': 'armor', 'name': 'Adarkar Wastes'}, index)[0], '阿达卡荒野')

    def test_polluted_source_cn_is_preserved_as_evidence_and_wrong_identity_is_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); fixture = self.fixture()
            fixture['hareruya_prices_light.json.gz']['items'][1]['cn'] = 'Wrong Chinese Name'
            fixture['hareruya_prices_light.json.gz']['items'].append({'productId': '4', 'name': 'Different Card', 'language': 'EN', 'foil': False, 'buy': {'EN': 9000}})
            fixture['hareruya_opportunity_catalog.json.gz']['items'].append({'productId': '4', 'name': 'Different Card', 'language': 'EN', 'matchStatus': 'verified', 'finish': 'nonfoil', 'scryfallId': 'exact', 'set': 'abc', 'collectorNumber': '2'})
            fixture['data.json.gz']['cards'] = [{'sku': 'ABC-2', 'scryfallId': 'exact', 'name': 'Known', 'cn': '正确中文名', 'foil': False, 'ckUrl': 'https://ck.test/exact', 'conditions': {'nm_price': 1, 'nm_qty': 1}}]
            for name, value in fixture.items(): write(name, value, root)
            with contextlib.redirect_stdout(io.StringIO()): manifest = build(root, root / 'out')
            data = json.loads(gzip.decompress((root / 'out/japan-market.json.gz').read_bytes()))
            canonical = next(r for r in data['items'] if r['key'] == 'exact|0|EN')
            self.assertEqual(canonical['cn'], '正确中文名')
            q = next(q for q in canonical['quotes'] if q['store'] == 'hareruya')
            self.assertEqual(q['sourceCn'], 'Wrong Chinese Name')
            rejected = next(r for r in data['items'] if r['sourceProductId'] == '4')
            self.assertEqual(rejected['matchStatus'], 'identityNameMismatch')
            self.assertIsNone(rejected['scryfallId'])
            self.assertEqual(rejected['quotes'][0]['priceJpy'], 9000)
            self.assertEqual(rejected['quotes'][0]['sourceScryfallId'], 'exact')
            self.assertEqual(manifest['meta']['validQuotes'], 7)
            opportunities = json.loads(gzip.decompress((root / 'out/japan-opportunities.json.gz').read_bytes()))
            self.assertTrue(all(r['buy']['sourceProductId'] != '4' for r in opportunities['items']))


if __name__ == '__main__': unittest.main()
