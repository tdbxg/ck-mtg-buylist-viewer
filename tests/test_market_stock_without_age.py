import shutil
import subprocess
import unittest
from pathlib import Path

from test_market_filters import BROWSER_HARNESS

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class StockWithoutAgeTests(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_stock_ignores_quote_document_and_fx_age_without_changing_prices(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
const now=Date.parse('2026-12-10T00:00:00Z'),settings={feeCny:5,taxPercent:10,ckPayout:70};
const meta={jpyCny:.05,fxSourceAt:'2025-01-01T00:00:00Z'};
const base={sale:{store:'hareruya',priceJpy:1000,quantity:2,capturedAt:'2025-01-01T00:00:00Z'},
 buy:{store:'ck',priceJpy:2000,capturedAt:'2025-01-01T00:00:00Z',sourceDocumentDate:'2024-12-01'},
 reasons:['售价需重新核价','回收价需重新核价']};
const frozen=JSON.stringify(base);
for(const value of ['2025-01-01T00:00:00Z','2099-01-01T00:00:00Z',null,'invalid']){
 const row={...base,sale:{...base.sale,capturedAt:value},buy:{...base.buy,capturedAt:value}};
 const result=core.calculate(row,settings,meta,now);
 assert.equal(result.inStock,true);assert.equal(result.receive,1400);assert.equal(result.fees,200);assert.equal(result.net,200);
 assert(!result.reasons.some(r=>r.includes('需重新核价')));
 assert(result.reasons.includes('汇率需更新'),'FX observation remains informational');
}
assert.equal(JSON.stringify(base),frozen);
for(const [quantity,expected] of [[0,false],[null,false],[-1,false],['2',false],[2,true]]){
 const result=core.calculate({...base,sale:{...base.sale,quantity}},settings,meta,now);
 assert.equal(result.inStock,expected);
 if(quantity===0)assert(result.reasons.includes('当前缺货'));
 if(quantity===null)assert(result.reasons.includes('库存待确认'));
}
const failed=core.calculate({...base,sale:{...base.sale,failed:true},buy:{...base.buy,failed:true}},settings,meta,now);
assert.equal(failed.inStock,true,'recorded stock is preserved when an update fails');
assert(failed.reasons.some(r=>r.includes('售价更新异常')));assert(failed.reasons.some(r=>r.includes('回收价更新异常')));
assert.equal(core.calculate({...base,sale:{...base.sale,quantity:null,stockStatus:'in_stock',stockEvidence:{source:'page'}}},settings,meta,now).inStock,true);
""")

    def test_old_stocked_routes_stay_in_live_scope_and_csv_keeps_original_dates(self):
        self.run_js(BROWSER_HARNESS + r"""
(async()=>{
const app=makeApp('opportunities'),at='2025-01-02T03:04:05Z';
const quote={productType:'card',condition:'NM',finish:'nonfoil',scryfallId:'sid',language:'EN',verified:true,capturedAt:at,currency:'JPY'};
const route=(id,quantity,seller='ck')=>({id,name:'Old '+id,productType:'card',finish:'nonfoil',language:'EN',
 sale:{...quote,store:seller,quantity,priceJpy:100,url:'https://example.test/sale'},
 buy:{...quote,store:seller==='ck'?'hareruya':'ck',priceJpy:200,url:'https://example.test/buy',sourceDocumentDate:'2024-01-01'},
 reasons:['售价需重新核价','回收价需重新核价']});
app.setData([route('oldCK',2),route('oldJapan',3,'hareruya'),route('zero',0),route('unknown',null)]);
assert.equal(app.scopes.all.textContent,'4');assert.equal(app.scopes.live.textContent,'2');assert.equal(app.scopes.review.textContent,'2');
app.click({scope:'live'});assert.equal(app.nodes.resultCount.textContent,'2');
assert.match(app.nodes.results.innerHTML,/Old oldCK/);assert.match(app.nodes.results.innerHTML,/Old oldJapan/);
assert.doesNotMatch(app.nodes.results.innerHTML,/需重新核价|近期报价/);
assert.match(app.nodes.results.innerHTML,/记录有货/);
const csv=await app.csv();assert.equal(csv.trim().split('\r\n').length,3);assert(csv.includes(at));assert(csv.includes('记录有货'));
app.click({scope:'review'});assert.equal(app.nodes.resultCount.textContent,'2');
assert.match(app.nodes.results.innerHTML,/当前缺货/);assert.match(app.nodes.results.innerHTML,/库存待确认/);
app.nodes.clearFilters.events.click();assert.equal(app.getState().scope,'all');assert.equal(app.nodes.resultCount.textContent,'4');
const japanese=makeApp('buylist');
japanese.setData([{key:'old',name:'Old quoted card',productType:'card',finish:'nonfoil',language:'EN',quotes:[{...quote,id:'old',store:'hareruya',priceJpy:500,url:'https://example.test'}]}]);
assert.equal(japanese.nodes.resultCount.textContent,'1');assert.doesNotMatch(japanese.nodes.results.innerHTML,/需重新核价|近期报价/);
japanese.nodes.recent.checked=true;japanese.nodes.recent.events.change();
assert.equal(japanese.nodes.resultCount.textContent,'1','obsolete age control cannot silently remove historical quotes');
assert((await japanese.csv()).includes(at));
})().catch(error=>{console.error(error);process.exitCode=1;});
""")

    def test_product_copy_has_no_quote_expiry_requirement(self):
        for filename in ('opportunities.html', 'cardrush.html'):
            text = (ROOT / filename).read_text()
            self.assertNotIn('有货且近期', text)
            self.assertNotIn('仅看近期数据', text)
            self.assertNotIn('id="recent"', text)
        page = (ROOT / 'opportunities.html').read_text()
        self.assertIn('>有货 <span id="scopeLive">', page)
        self.assertIn('报价时间不限制筛选', page)
        self.assertIn('不保证实时有货', page)


if __name__ == '__main__':
    unittest.main()
