import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

from test_market_filters import BROWSER_HARNESS

ROOT = Path(__file__).resolve().parents[1]

SIDE = r"""
const side={verified:true,scryfallId:'one',language:'EN',finish:'nonfoil',condition:'NM',productType:'card',capturedAt:'2026-12-11T00:00:00Z'};
const route=(price=950,cost=1000)=>({id:'r'+price,name:'Fixture Card',set:'TST',collectorNumber:'1',language:'EN',finish:'nonfoil',productType:'card',sale:{...side,store:'ck',priceJpy:cost,originalPrice:10,currency:'USD',quantity:2,url:'https://example.test/ck'},buy:{...side,store:'hareruya',priceJpy:price,quantity:null,url:'https://example.test/hareruya'},reasons:[]});
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class NearPriceUITests(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_exact_95_percent_and_all_higher_quotes_are_included(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
""" + SIDE + r"""
for(const price of [950,975,1000,1200,1000000]) assert(core.eligibleCkHareruyaComparison(route(price)),price);
for(const price of [949.9999,949,0,-1,NaN,Infinity,null,'950',true]) assert(!core.eligibleCkHareruyaComparison(route(price)),String(price));
assert(core.eligibleCkHareruyaComparison(route(95,100)));
assert(!core.eligibleCkHareruyaComparison(route(94.9999,100)));
assert(!core.eligibleCkHareruyaComparison(route(95,0)));
assert(core.eligibleCkHareruyaComparison(route(95000000,100000000)));
assert(!core.eligibleCkHareruyaComparison(route(94999999.9999,100000000)));
""")

    def test_near_price_does_not_relax_identity_or_quote_type(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
""" + SIDE + r"""
const row=route();
for(const patch of [{store:'ck'},{store:'cardrush'},{language:'JP'},{verified:false},{condition:'PLD'},{scryfallId:'two'},{finish:'foil'},{productType:'sealed'},{quantity:0},{quoteConflict:true},{opportunityExcludedReason:'conflictingQuotes'}]){
 assert(!core.eligibleCkHareruyaComparison({...row,buy:{...row.buy,...patch}}),JSON.stringify(patch));
}
for(const patch of [{store:'hareruya'},{condition:'NM_RANGE'},{verified:false},{priceJpy:null},{quoteConflict:true}]){
 assert(!core.eligibleCkHareruyaComparison({...row,sale:{...row.sale,...patch}}),JSON.stringify(patch));
}
assert(!core.eligibleCkHareruyaComparison({...row,productType:'sealed'}));
assert(!core.eligibleCkHareruyaComparison({...row,sale:{...row.sale,language:'JP'},buy:{...row.buy,language:'JP'}}));
assert(core.eligibleCkHareruyaComparison({...row,sale:{...row.sale,quantity:0}}),'stock remains an independent filter');
const treatmentEvidence={treatment:'surgefoil',scryfallId:'one'};
const special={...row,foil:null,finish:'surgefoil',sale:{...row.sale,foil:null,finish:'surgefoil',treatmentEvidence},buy:{...row.buy,foil:null,finish:'surgefoil',treatmentEvidence}};
assert(core.eligibleCkHareruyaComparison(special),'explicit verified special finish does not require a boolean foil flag');
assert(!core.eligibleCkHareruyaComparison({...special,buy:{...special.buy,treatmentEvidence:{...treatmentEvidence,scryfallId:'two'}}}));
""")

    def test_fees_do_not_change_the_95_percent_quote_threshold(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
""" + SIDE + r"""
const original=route(),copy=JSON.stringify(original);
const row={...original,calculation:core.calculate(original,{feeCny:5,taxPercent:10,ckPayout:70},{jpyCny:.05,fxSourceAt:'2026-12-11T00:00:00Z'},Date.parse('2026-12-11T01:00:00Z'))};
assert.equal(row.calculation.receive,950,'CK buylist discount must not affect Hareruya receipts');
assert.equal(row.calculation.net,-250);
assert(core.eligibleCkHareruyaComparison(row));
assert(!core.matchesOpportunityFilters(row,{minPercent:0}),'original profit filter stays unchanged');
assert(core.matchesOpportunityFilters(row,{minPercent:0,ignoreMinimumPercent:true,stockFilter:'ck_in_stock',language:'EN'}));
assert(!core.matchesOpportunityFilters(row,{ignoreMinimumPercent:true,minStock:3}));
assert(!core.matchesOpportunityFilters(row,{ignoreMinimumPercent:true,maxCost:999}));
assert.equal(JSON.stringify(original),copy,'prices, capacity and source time remain unchanged');
""")

    def test_full_app_switches_separate_payloads_and_exports_signed_losses(self):
        harness = BROWSER_HARNESS.replace('const context={document,',
                                          'const context={window:{},document,')
        self.run_js(harness + SIDE + r"""
(async()=>{
 const app=makeApp('opportunities');
 const profitable=route(1200),near=route(950),flat=route(1000),below=route(949.9999);
 near.name='=Fixture';
 const other={...route(1400),id:'other',sale:{...route().sale,store:'hareruya'},buy:{...route().buy,store:'cardrush',priceJpy:1400}};
 const payload={items:[profitable,other],ckHareruyaComparisons:[profitable,near,flat,below],stores:[{id:'hareruya',name:'晴屋'},{id:'cardrush',name:'Card Rush'}],meta:{generatedAt:new Date().toISOString(),fxSourceAt:new Date().toISOString(),jpyCny:.05,usdJpy:150,ckHareruyaComparisonMinRatio:.95,ckHareruyaComparisonRows:4}};
 app.JapanCache.load=async()=>payload;
 await app.nodes.refresh.events.click();
 assert.equal(app.nodes.resultCount.textContent,'2');
 function mode(value){ app.document.click({target:{closest:selector=>selector==='button[data-comparison]'?{dataset:{comparison:value}}:null}}); }
 app.nodes.minimum.value='500';app.nodes.minPercent.value='50';
 mode('near95');
 assert.equal(app.nodes.resultCount.textContent,'3','95%, flat and all profitable matches are visible');
 assert.equal(app.nodes.sort.value,'near','near view starts with raw price closeness, not fee-dependent profit');
 assert.equal(app.nodes.seller.value,'ck');assert.equal(app.nodes.buyer.value,'hareruya');
 assert.equal(app.nodes.seller.disabled,true);assert.equal(app.nodes.buyer.disabled,true);
 assert.match(app.nodes.results.innerHTML,/95%/);
 assert.match(app.nodes.results.innerHTML,/-¥50/);assert.doesNotMatch(app.nodes.results.innerHTML,/\+¥-50|\+-¥50/);
 assert.match(app.nodes.results.innerHTML,/费用后为负/);
 app.nodes.feeCny.value='5';app.nodes.feeCny.events.input();
 assert.equal(app.nodes.resultCount.textContent,'3','cost settings display losses but do not remove raw 95% matches');
 assert.match(app.nodes.results.innerHTML,/-¥150/);
 const csv=await app.csv();
 assert.match(csv,/回收\/CK售价/);assert.match(csv,/"-150(?:\.0+)?"/);
 assert.doesNotMatch(csv,/"'-150/,'numeric losses remain numbers, not spreadsheet formula strings');
 assert.match(csv,/"'=Fixture"/,'untrusted names retain CSV formula protection');
 mode('profit');
 assert.equal(app.nodes.resultCount.textContent,'0','original minimum net and percent settings are restored');
 assert.equal(app.nodes.seller.disabled,false);assert.equal(app.nodes.buyer.disabled,false);
 app.nodes.clearFilters.events.click();assert.equal(app.nodes.resultCount.textContent,'2');
 mode('near95');app.nodes.sort.value='cost';app.nodes.sort.events.change();
 app.nodes.clearFilters.events.click();assert.equal(app.nodes.sort.value,'near');
 assert.equal(app.nodes.resultCount.textContent,'3');
 assert.equal(payload.items.length,2);assert.equal(payload.ckHareruyaComparisons.length,4);
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    def test_near_mode_does_not_claim_a_legacy_positive_only_payload_is_complete(self):
        harness = BROWSER_HARNESS.replace('const context={document,',
                                          'const context={window:{},document,')
        self.run_js(harness + SIDE + r"""
(async()=>{
 const app=makeApp('opportunities');
 app.JapanCache.load=async()=>({items:[route(1200)],stores:[],meta:{generatedAt:new Date().toISOString(),jpyCny:.05,usdJpy:150}});
 await app.nodes.refresh.events.click();
 app.document.click({target:{closest:selector=>selector==='button[data-comparison]'?{dataset:{comparison:'near95'}}:null}});
 assert.equal(app.nodes.resultCount.textContent,'0');
 assert.match(app.nodes.comparisonState.textContent,/近价批次.*待/);
 app.document.click({target:{closest:selector=>selector==='button[data-comparison]'?{dataset:{comparison:'profit'}}:null}});
 assert.equal(app.nodes.resultCount.textContent,'1','legacy profitable data remains available');
})().catch(error=>{console.error(error);process.exitCode=1});
""")


class NearPriceMarkupTests(unittest.TestCase):
    def test_views_are_explicit_and_near_view_is_the_page_default(self):
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []

            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, dict(attrs)))

        parser = Tags()
        parser.feed((ROOT / 'opportunities.html').read_text())
        body = next(attrs for tag, attrs in parser.tags if tag == 'body')
        self.assertEqual(body.get('data-comparison'), 'near95')
        modes = {attrs['data-comparison'] for tag, attrs in parser.tags
                 if tag == 'button' and 'data-comparison' in attrs}
        self.assertEqual(modes, {'near95', 'profit'})
        self.assertTrue(any(attrs.get('id') == 'comparisonState'
                            for _, attrs in parser.tags))


if __name__ == '__main__':
    unittest.main()
