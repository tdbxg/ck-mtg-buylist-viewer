"""Legacy stock scopes must preserve valid old quotes without weakening identity gates."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BOOT = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes={};
function node(id){return nodes[id] ||= {value:'',checked:false,listeners:{},addEventListener(type,fn){this.listeners[type]=fn;}};}
const context={document:{querySelector:node},localStorage:{getItem:()=>null},Date,Set,Map,URL};
const source=fs.readFileSync('hareruya-opportunities.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('let timer;'))+`
 globalThis.configure=(rows,meta={},direction='forward',scope='live')=>{
   state.data={meta:{usdJpy:150,usdCny:7,fxAt:'2020-01-01T00:00:00Z',fxValid:false,...meta},items:[],reverseItems:[]};
   state.catalog=rows.map(r=>({...r,_search:searchText(r)}));
   state.catalogMap=new Map(state.catalog.map(r=>[r.key,r]));state.direction=direction;state.scope=scope;
 };
 globalThis.formatDate=date;
 globalThis.captureDownload=()=>{download=(rows,name)=>{globalThis.downloaded={rows,name};};};
`,context);
const base={key:'sample',productId:'1',name:'Sample',set:'SLD',collectorNumber:'1',finish:'foil',language:'EN',condition:'NM',
 matchStatus:'verified',buyAvailable:true,retailVerified:true,ckRetailUsd:1,hareruyaBuyJpy:200,ckNmQty:3,
 hareruyaSaleJpy:100,hareruyaNmQty:2,ckCashUsd:2,ckBuyingQty:5,ckSku:'SKU-1',
 ckCapturedAt:'2020-01-01T00:00:00Z',hareruyaCapturedAt:'2020-01-02T00:00:00Z',saleCapturedAt:'2020-01-03T00:00:00Z',
 quoteStatus:'historical',currentComparison:false,reverseCurrent:false,reverseEligible:false,
 ckUrl:'https://www.cardkingdom.com/mtg/sample',hareruyaUrl:'https://www.hareruyamtg.com/ja/purchase/detail/1',
 hareruyaSaleUrl:'https://www.hareruyamtg.com/ja/products/detail/1'};
const keys=rows=>Array.from(rows,r=>r.key);
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class LegacyNoAgeGateTests(unittest.TestCase):
    def run_js(self, body):
        result = subprocess.run(['node', '-e', BOOT + body], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_old_missing_and_failed_quote_times_do_not_gate_full_catalog(self):
        self.run_js(r"""
const rows=[base,{...base,key:'missing',ckCapturedAt:null,hareruyaCapturedAt:null,saleCapturedAt:null},
 {...base,key:'failed',quoteStatus:'failed',saleCaptureError:'HTTP 503'}];
const original=JSON.stringify(rows);
for(const direction of ['forward','reverse']) {
 context.configure(rows,{},direction);
 assert.deepEqual(keys(context.currentItems()),['sample','missing','failed']);
 assert.deepEqual(keys(context.historicalItems()),['sample','missing','failed']);
 const missing=context.rowMarkup(rows[1]);assert(missing.includes('时间未提供'));
 const failed=context.rowMarkup(rows[2]);assert(failed.includes('最近采集失败 · 保留原报价'));
 assert(context.rowMarkup(base).includes(context.formatDate(base.ckCapturedAt)));
}
assert.equal(JSON.stringify(rows),original,'eligibility and rendering do not rewrite quote values or dates');
""")

    def test_stock_scope_and_unknown_quantities_remain_distinct(self):
        self.run_js(r"""
for(const direction of ['forward','reverse']) {
 const field=direction==='forward'?'ckNmQty':'hareruyaNmQty';
 const rows=[base,{...base,key:'zero',[field]:0},{...base,key:'unknown',[field]:null},
   {...base,key:'absent',[field]:undefined}];
 context.configure(rows,{},direction);
 assert.deepEqual(keys(context.currentItems()),['sample']);
 assert.deepEqual(keys(context.historicalItems()),['sample','zero','unknown','absent']);
 assert(context.rowMarkup(rows[1]).includes('缺货'));assert(context.rowMarkup(rows[1]).includes('0 张'));
 const unknown=context.rowMarkup(rows[2]);assert(unknown.includes('库存未知'));assert(!unknown.includes('null 张'));
 assert.equal(context.quantityText(null),'库存未知');assert.equal(context.quantityText(0),'0 张');
}
""")

    def test_reverse_requires_independent_retail_verification_and_positive_buy_capacity(self):
        self.run_js(r"""
context.configure([base],{},'reverse');
for(const inStock of [true,false]) {
 for(const retailVerified of [false,null,undefined,'true'])
   assert(!context.reverseEligible({...base,retailVerified,reverseCurrent:true},inStock));
 for(const ckBuyingQty of [0,null,undefined,-1,'3',NaN,Infinity])
   assert(!context.reverseEligible({...base,ckBuyingQty},inStock));
 assert(context.reverseEligible({...base,reverseCurrent:false,reverseEligible:false},inStock));
}
assert(!context.reverseEligible({...base,hareruyaSaleJpy:210},false),'strict 70% threshold');
assert(context.reverseEligible({...base,hareruyaSaleJpy:209.99,reverseBufferJpy:-1},false),'compute from original prices, not old flags');
""")

    def test_identity_conflicts_prices_fx_and_buy_availability_still_gate(self):
        self.run_js(r"""
for(const direction of ['forward','reverse']) {
 context.configure([base],{},direction);
 const check=direction==='forward'?context.forwardEligible:context.reverseEligible;
 for(const patch of [{matchStatus:'pending'},{language:'JP'},{condition:'EX'},
 {quoteConflict:true},{opportunityExcludedReason:'conflictingQuotes'}])
   for(const stock of [true,false]) assert(!check({...base,...patch},stock));
 for(const field of direction==='forward'?['ckRetailUsd','hareruyaBuyJpy']:['hareruyaSaleJpy','ckCashUsd'])
   for(const value of [0,-1,null,undefined,NaN,Infinity,'100'])assert(!check({...base,[field]:value},false));
 for(const usdJpy of [0,-1,null,undefined,NaN,Infinity,'150']) {
   context.configure([base],{usdJpy},direction);assert(!check(base,false));
 }
}
context.configure([base]);
assert(!context.forwardEligible({...base,buyAvailable:false},false));
assert(!context.forwardEligible({...base,ckRetailUsd:2},false),'CK retail is 100%, not a discounted value');
assert(!context.forwardEligible({...base,hareruyaBuyJpy:150},false),'equal prices are not a positive spread');
""")

    def test_fees_filters_and_all_scope_use_actual_catalog_prices(self):
        self.run_js(r"""
context.configure([base,{...base,key:'out',ckNmQty:0}],{},'forward','history');
assert.deepEqual(keys(context.filteredItems()),['sample','out']);
node('#additionalCostCny').value='3';assert.equal(context.filteredItems().length,0,'fees still remove nonpositive spreads');
node('#additionalCostCny').value='0';node('#opportunityFinish').value='etched';assert.equal(context.filteredItems().length,0);
node('#opportunityFinish').value='foil';node('#opportunitySearch').value='sample';
assert.equal(context.filteredItems().length,2);
assert.equal(context.values(base).cost,150);assert.equal(context.values(base).proceeds,200);
""")

    def test_export_keeps_original_times_prices_unknown_stock_and_scope(self):
        self.run_js(r"""
const row={...base,ckNmQty:null};
context.configure([row],{},'forward','history');context.captureDownload();
node('#exportOpportunities').listeners.click();
const [header,record]=context.downloaded.rows;
for(const [title,value] of [['范围','全部'],['买入JPY',150],['回收JPY',200],['CK NM有货',null],
 ['CK核价',row.ckCapturedAt],['晴屋售价核价',row.saleCapturedAt],['晴屋收价核价',row.hareruyaCapturedAt]])
 assert.equal(record[header.indexOf(title)],value,title);
assert.equal(record[header.indexOf('CK SKU')],row.ckSku);
""")

    def test_page_explains_stock_scope_and_retains_reverse_threshold(self):
        html = (ROOT / 'hareruya-opportunities.html').read_text()
        self.assertIn('data-scope="live" aria-pressed="true">有货 ', html)
        self.assertIn('data-scope="history" aria-pressed="false">全部价差 ', html)
        self.assertIn('不按报价日期排除', html)
        self.assertIn('70%', html)
        self.assertIn('不决定本页筛选', html)
        self.assertNotIn('有货且近期', html)
        self.assertIn('hareruya-opportunities.js?v=20261210-no-age-v1', html)


if __name__ == '__main__':
    unittest.main()
