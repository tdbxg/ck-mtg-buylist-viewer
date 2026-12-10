import contextlib
from datetime import datetime, timezone
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from japan_retail import load_snapshots, stock_state
from build_japan_market import build, write
import test_japan_market_builder as builder_tests


class RetailIntegrationTests(unittest.TestCase):
    def snapshot(self):
        now = datetime.now(timezone.utc).isoformat()
        row = {'store': 'cardrush', 'sourceProductId': 'retail1', 'name': 'Known',
               'cardRushName': '(002)既知/Known', 'rawName': '(002)既知/Known《英語》【ABC】',
               'rawSet': 'ABC', 'language': 'EN', 'condition': 'NM_RANGE', 'conditionRaw': 'NM～NM-',
               'conditionBasis': 'https://www.cardrush-mtg.jp/page/2', 'productType': 'card',
               'finish': 'nonfoil', 'foil': False, 'saleJpy': 100, 'quantity': 3,
               'stockStatus': 'in_stock', 'stockEvidence': '在庫数 3枚', 'taxIncluded': True,
               'capturedAt': now, 'sourceUrl': 'https://www.cardrush-mtg.jp/product/123',
               'sourceSha256': 'a' * 64}
        return {'meta': {'kind': 'retail', 'rowsValidated': True, 'generatedAt': now, 'coverage': 'partial'},
                'stores': [{'id': 'cardrush', 'name': 'Card Rush', 'url': 'https://www.cardrush-mtg.jp/product-list', 'status': 'partial'}],
                'items': [row]}

    def test_invalid_evidence_and_conflicting_stock_cannot_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'snapshot.json.gz'
            for patch in [{'quantity': -1}, {'quantity': True}, {'quantity': '3'},
                          {'stockStatus': 'out_of_stock'}, {'sourceSha256': ''},
                          {'sourceUrl': 'https://unrelated.example/product'}, {'capturedAt': '2026-12-05'},
                          {'conditionBasis': ''}, {'condition': None}, {'condition': 'NM', 'conditionRaw': ''},
                          {'quantityMeaning': 'buyQuota'}, {'finish': 'foil', 'foil': False}]:
                data = self.snapshot(); data['items'][0].update(patch); write(path.name, data, tmp)
                with self.subTest(patch=patch), self.assertRaises(ValueError): load_snapshots([path])
            data = self.snapshot(); data['items'].append(dict(data['items'][0])); write(path.name, data, tmp)
            with self.assertRaises(ValueError): load_snapshots([path])

    def test_availability_is_independent_of_customer_limit(self):
        self.assertEqual(stock_state({'quantity': None, 'perCustomerLimit': 4}), 'unknown')
        self.assertEqual(stock_state({'quantity': None, 'stockStatus': 'in_stock'}), 'unknown')
        self.assertEqual(stock_state({'quantity': None, 'stockStatus': 'in_stock', 'stockEvidence': '在庫あり'}), 'in_stock')
        self.assertEqual(stock_state({'quantity': 0}), 'out_of_stock')

    def test_sale_range_preserves_stock_and_warns_without_inflating_buy_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'input'; output = root / 'output'
            for name, value in builder_tests.LosslessBuilderTests().fixture().items(): write(name, value, source)
            catalog = root / 'cards.jsonl.gz'
            card = {'id': 'exact', 'name': 'Known', 'lang': 'en', 'set': 'abc', 'collector_number': '2', 'finishes': ['nonfoil']}
            catalog.write_bytes(gzip.compress((json.dumps(card)+'\n').encode()))
            retail = self.snapshot(); retail['items'].append({**retail['items'][0], 'sourceProductId': 'retail2', 'quantity': 0, 'stockStatus': 'out_of_stock', 'saleJpy': 90})
            path = root / 'retail.json.gz'; write(path.name, retail, root)
            with contextlib.redirect_stdout(io.StringIO()):
                result = build(source, output, catalog_path=catalog, retail_snapshots=[path])
            data = json.loads(gzip.decompress((output / 'japan-opportunities.json.gz').read_bytes()))
            self.assertEqual(result['meta']['validQuotes'], 6)
            self.assertIn('cardrush', result['meta']['retailSources'])
            seller = next(s for s in result['stores'] if s['id'] == 'cardrush')
            self.assertEqual(seller['retail']['quotes'], 2); self.assertEqual(seller['retail']['inStockQuotes'], 1)
            rows = [r for r in data['items'] if r['sale']['store'] == 'cardrush']
            self.assertEqual(len(rows), 2); self.assertEqual(len({r['id'] for r in rows}), 2)
            in_stock = next(r for r in rows if r['sale']['quantity'] == 3)
            self.assertEqual(in_stock['sale']['condition'], 'NM_RANGE')
            self.assertIn('销售品相为 NM～NM-，回收需验品', in_stock['reasons'])
            self.assertEqual(in_stock['status'], 'review')
            self.assertTrue(in_stock['sale']['taxIncluded'])
            self.assertNotEqual(in_stock['buy']['store'], 'cardrush')

    def test_retained_snapshot_preserves_capture_time_and_marks_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=self.snapshot(); stamp=data['items'][0]['capturedAt'];data['stores'][0]['status']='retained'
            write('retail.json.gz',data,tmp); rows,_=load_snapshots([Path(tmp)/'retail.json.gz'])
            self.assertEqual(rows[0]['capturedAt'],stamp);self.assertTrue(rows[0]['failed'])

    def test_browser_stock_retains_range_and_unknown_tax_warnings(self):
        script = r"""
const assert=require('node:assert/strict'),c=require('./market-core.js'),now=new Date().toISOString();
const sale={store:'cardrush',quantity:null,stockStatus:'in_stock',stockEvidence:'在庫あり',retailSource:true,taxIncluded:true,condition:'NM_RANGE',conditionRaw:'NM～NM-',priceJpy:100,verified:true,scryfallId:'x',language:'EN',finish:'foil',productType:'card',capturedAt:now};
const row={productType:'card',sale,buy:{...sale,store:'hareruya',condition:'NM',priceJpy:200}};
assert.equal(c.stockState(row),'in_stock');assert.equal(c.saleQuantity(row),null);
assert.equal(c.matchesStock(row,'japan_in_stock'),true);assert.equal(c.matchesStock(row,'japan_in_stock',4),false);
assert.equal(c.eligibleOpportunity(row),true);
const settings={ckPayout:70,feeCny:0,taxPercent:0},meta={jpyCny:.05,fxSourceAt:now};
assert.equal(c.calculate(row,settings,meta).inStock,true);
assert.ok(c.calculate(row,settings,meta).reasons.some(x=>x.includes('需验品')));
assert.equal(c.eligibleOpportunity({...row,sale:{...sale,condition:'PLD'}}),false);
const unknownTax={...row,sale:{...sale,condition:'NM',taxIncluded:null}};
assert.equal(c.calculate(unknownTax,settings,meta).inStock,true);
assert.ok(c.calculate(unknownTax,settings,meta).reasons.includes('售价税费需核对'));
"""
        result=subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_dynamic_seller_options_and_range_labels_are_rendered(self):
        from test_market_filters import BROWSER_HARNESS
        script = BROWSER_HARNESS.replace('populateLanguages();filter();', 'populateStores();populateLanguages();filter();') + r"""
const app=makeApp('opportunities'),now=new Date().toISOString();
const sale={store:'cardrush',quantity:3,retailSource:true,taxIncluded:true,condition:'NM_RANGE',conditionRaw:'NM～NM-',priceJpy:100,verified:true,scryfallId:'x',language:'EN',finish:'foil',productType:'card',capturedAt:now};
const row={id:'range',productType:'card',language:'EN',finish:'foil',name:'Example',sale,buy:{...sale,store:'hareruya',condition:'NM',priceJpy:200}};
app.setData([row,{...row,id:'other',sale:{...sale,store:'bigweb_online',condition:'NM'}}]);
assert.ok(app.nodes.seller.innerHTML.includes('value="cardrush"'));
assert.ok(app.nodes.seller.innerHTML.includes('value="bigweb_online"'));
assert.ok(app.nodes.results.innerHTML.includes('NM～NM- 售价'));
assert.ok(app.nodes.results.innerHTML.includes('有货 3 张'));
assert.ok(app.nodes.results.innerHTML.includes('含税售价'));
assert.ok(app.nodes.results.innerHTML.includes('回收需验品'));
"""
        result=subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__ == '__main__': unittest.main()
