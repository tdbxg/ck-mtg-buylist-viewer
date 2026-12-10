import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class MarketFilterTests(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_stock_uses_sale_quantity_and_registered_store_not_buy_quota(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
for(const quantity of [undefined,null,'','0','2',NaN,Infinity,-1]){
 const row={sale:{store:'ck',quantity},buy:{store:'hareruya',quantity:999}};
 assert.equal(core.saleQuantity(row),null);
 assert.equal(core.stockState(row),'unknown');
 assert(core.matchesStock(row,'unknown'));
 assert(core.matchesStock(row,'all'));
 assert(!core.matchesStock(row,'out_of_stock'));
 assert(!core.matchesStock(row,'in_stock'));
 assert(!core.matchesStock(row,'all',1));
}
for(const quota of [null,0,999]){
 const row={sale:{store:'hareruya',quantity:2},buy:{store:'ck',quantity:quota}};
 assert(core.matchesStock(row,'japan_in_stock',2));
 assert(!core.matchesStock(row,'ck_in_stock'));
 assert(!core.matchesStock(row,'out_of_stock'));
 assert(!core.matchesStock(row,'in_stock',3));
}
const ck={sale:{store:'ck',quantity:2},buy:{store:'hareruya',quantity:0}};
assert(core.matchesStock(ck,'ck_in_stock'));
assert(!core.matchesStock(ck,'japan_in_stock'));
assert(core.matchesStock({...ck,sale:{...ck.sale,quantity:0}},'out_of_stock'));
for(const store of ['not-a-japan-shop',undefined,null,'']){
 assert(!core.matchesStock({sale:{store,quantity:3}},'japan_in_stock',0,[{},null,{id:'hareruya'}]));
}
assert(core.matchesStock({sale:{store:'dorasuta_otaroad_mtg',quantity:3}},'japan_in_stock'));
assert(core.matchesStock({sale:{store:'new_shop',quantity:3}},'japan_in_stock',0,[{id:'new_shop'}]));
""")

    def test_stock_and_language_filters_keep_original_prices_without_age_gate(self):
        self.run_js(r"""
const assert=require('node:assert/strict'),core=require('./market-core.js');
const now=Date.parse('2026-12-04T00:00:00Z'),settings={feeCny:5,taxPercent:10,ckPayout:70};
const meta={jpyCny:.05,fxSourceAt:'2026-12-03T23:00:00Z'};
const row={language:'EN',sale:{store:'hareruya',priceJpy:1000,quantity:2,language:'JA',capturedAt:'2026-12-03T23:00:00Z'},buy:{store:'ck',priceJpy:2000,quantity:100,capturedAt:'2026-12-03T23:00:00Z'}};
const calculated=r=>({...r,calculation:core.calculate(r,settings,meta,now)});
const current=calculated(row);
assert.equal(current.calculation.receive,1400);assert.equal(current.calculation.net,200);
assert(core.matchesOpportunityFilters(current,{stockFilter:'in_stock',minStock:2,language:'JP',minPercent:16,maxCost:1000}));
assert(!core.matchesOpportunityFilters(current,{language:'EN'}));
assert(!core.matchesOpportunityFilters(current,{minPercent:17}));
assert(!core.matchesOpportunityFilters(current,{maxCost:999}));
assert(!core.matchesOpportunityFilters(current,{maxCost:0}));
assert(core.matchesOpportunityFilters(current,{maxCost:''}));
for(const patch of [{capturedAt:'2026-10-01T00:00:00Z'},{failed:true},{sourceDocumentDate:'2026-11-13'}]){
 const old=calculated({...row,buy:{...row.buy,...patch}});
 assert(old.calculation.inStock);
 assert.equal(old.calculation.net,current.calculation.net,'age and update failure do not rewrite observed prices');
 if(patch.failed)assert(old.calculation.reasons.some(reason=>reason.includes('回收价更新异常')));
 else assert(!old.calculation.reasons.some(reason=>reason.includes('需重新核价')));
 assert(core.matchesOpportunityFilters(old,{stockFilter:'in_stock',minStock:2}),'stock is independent of quote freshness');
}
const unknown=calculated({...row,sale:{...row.sale,quantity:null}});
assert(!unknown.calculation.inStock);assert(unknown.calculation.reasons.includes('库存待确认'));
const unavailable=calculated({...row,sale:{...row.sale,quantity:0}});
assert(!unavailable.calculation.inStock);assert(unavailable.calculation.reasons.includes('当前缺货'));
const reverse=calculated({...row,sale:{...row.sale,store:'ck'},buy:{...row.buy,store:'hareruya'}});
assert.equal(reverse.calculation.receive,2000,'CK retail price is not discounted by CK buylist payout');
const oldFx={...current,calculation:core.calculate(row,settings,{...meta,fxSourceAt:'2026-11-01T00:00:00Z'},now)};
assert(oldFx.calculation.inStock);assert(oldFx.calculation.reasons.includes('汇率需更新'));assert(core.matchesOpportunityFilters(oldFx,{stockFilter:'in_stock'}));
""")

    def test_filter_counts_pagination_preferences_and_full_filtered_csv(self):
        self.run_js(BROWSER_HARNESS + r"""
(async()=>{
 const app=makeApp('opportunities');
 const now=new Date().toISOString(),old='2026-01-01T00:00:00Z';
 const side={condition:'NM',productType:'card',verified:true,scryfallId:'one',language:'EN',finish:'nonfoil',capturedAt:now};
 const rows=Array.from({length:61},(_,i)=>({id:'r'+i,name:'Card '+i,set:'SLZ',language:'EN',finish:'nonfoil',sale:{...side,store:i%2?'hareruya':'ck',quantity:i===0?null:i===1?0:2,priceJpy:1000},buy:{...side,store:i%2?'ck':'cardrush',quantity:999,priceJpy:2000},reasons:[]}));
 rows[2].sale.capturedAt=old;
 app.setData(rows);assert.equal(app.nodes.resultCount.textContent,'61');
 assert.equal(app.articleCount(),60);assert.equal(app.scopes.all.textContent,'61');
 app.click({page:'next'});assert.equal(app.articleCount(),1);
 app.nodes.pageSize.value='120';app.nodes.pageSize.events.change();
 assert.equal(app.articleCount(),61);assert.equal(app.getState().page,1);
 assert.equal(JSON.parse(app.saved['mtg-japan-display-v1']).pageSize,120);
 app.nodes.density.value='comfortable';app.nodes.density.events.change();
 assert.equal(app.body.dataset.density,'comfortable');
 let csv=await app.csv();assert.equal(csv.trim().split('\r\n').length,62,'export includes every filtered result');
 app.nodes.stockFilter.value='in_stock';app.nodes.stockFilter.events.change();
 assert.equal(app.nodes.resultCount.textContent,'59');assert.equal(app.scopes.all.textContent,'59');
 assert.equal(app.scopes.review.textContent,'0');assert.equal(app.scopes.live.textContent,'59');
 app.click({scope:'review'});assert.equal(app.nodes.resultCount.textContent,'0');
 app.click({scope:'live'});assert.equal(app.nodes.resultCount.textContent,'59');
 assert.match(app.nodes.results.innerHTML,/Card 2</);assert.doesNotMatch(app.nodes.results.innerHTML,/售价需重新核价/);
 app.watch(['r2','r4']);app.nodes.watched.checked=true;app.nodes.watched.events.change();
 assert.equal(app.scopes.all.textContent,'2');assert.equal(app.scopes.live.textContent,'2');assert.equal(app.scopes.review.textContent,'0');
 app.click({scope:'all'});assert.equal(app.nodes.resultCount.textContent,'2');
 csv=await app.csv();assert.equal(csv.trim().split('\r\n').length,3);
 app.nodes.clearFilters.events.click();
 assert.equal(app.getState().scope,'all');assert.equal(app.nodes.resultCount.textContent,'61');
 assert.equal(app.nodes.pageSize.value,'120');assert.equal(app.nodes.density.value,'comfortable');
 assert.equal(app.fetches(),0,'display and stock controls never reload immutable quote shards');
 const reload=makeApp('opportunities',app.saved);assert.equal(reload.nodes.pageSize.value,'120');assert.equal(reload.body.dataset.density,'comfortable');
 const denied=makeApp('opportunities',{},true);assert.equal(denied.nodes.pageSize.value,'60');
 denied.nodes.pageSize.value='240';denied.nodes.pageSize.events.change();assert.equal(denied.nodes.pageSize.value,'240');
 const invalid=makeApp('opportunities',{'mtg-japan-display-v1':'{"pageSize":1,"density":"injected"}'});assert.equal(invalid.nodes.pageSize.value,'60');assert.equal(invalid.body.dataset.density,'compact');
 const japan=makeApp('japan');
 const quote={store:'cardrush',condition:'NM',finish:'nonfoil',priceJpy:100,verified:true,capturedAt:now};
 japan.setData([{key:'one',name:'One',language:'EN',finish:'nonfoil',quotes:[quote,{...quote,store:'hareruya'}]},{key:'two',name:'Two',language:'EN',finish:'nonfoil',quotes:[quote,{...quote,store:'hareruya'}]}]);
 assert.equal(japan.nodes.resultCount.textContent,'2');
 assert.equal((await japan.csv()).trim().split('\r\n').length,5,'two printing rows can contain four exported shop quotes');
})().catch(error=>{console.error(error);process.exitCode=1;});
""")


BROWSER_HARNESS = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function makeApp(mode,saved={},denyStorage=false){
 const nodes={},defaults={stockFilter:'all',minStock:'0',minPercent:'0',minimum:'0',feeCny:'0',taxPercent:'0',ckPayout:'100',pageSize:'60',density:'compact'};
 let blob,fetches=0;
 const node=id=>nodes[id]||=(function(){const e={id,value:defaults[id]||'',checked:false,innerHTML:'',textContent:'',dataset:{},options:[],events:{},classList:{toggle(){},add(){},remove(){}},addEventListener:(name,fn)=>e.events[name]=fn,setAttribute(){},querySelector:tag=>node(id+'-'+tag),querySelectorAll:()=>[],scrollIntoView(){}};return e;})();
 const controls=['buyer','seller','stockFilter','minStock','minPercent','maxCost','minimum','language','finish','sort','watched','condition','verified','recent','multiple','feeCny','taxPercent','ckPayout'].map(node);
 const tabs=['all','live','review'].map(scope=>({dataset:{scope},setAttribute(){}}));
 const pagers=['prev','next'].map(page=>({dataset:{page},disabled:false}));
 const body={dataset:{mode}};
 const document={body,getElementById:node,querySelectorAll:selector=>selector==='[data-scope]'?tabs:selector==='[data-page]'?pagers:selector==='[data-page-label]'?[node('pageLabel')]:selector.startsWith('.workspace ')?controls:selector.startsWith('.cost-grid ')?['feeCny','taxPercent','ckPayout','minStock','minPercent','maxCost'].map(node):[],querySelector:()=>({reset(){for(const e of controls){e.value=defaults[e.id]||'';e.checked=false;}node('search').value='';}}),addEventListener:(name,fn)=>document[name]=fn,createElement:()=>({click(){}})};
 const context={document,MarketCore:require('./market-core.js'),localStorage:{getItem:key=>{if(denyStorage)throw Error('denied');return saved[key]||null;},setItem:(key,value)=>{if(denyStorage)throw Error('denied');saved[key]=value;}},Date,Set,WeakMap,Blob,URL:{createObjectURL:value=>(blob=value,'blob:test'),revokeObjectURL(){}},setTimeout:()=>{},clearTimeout(){},JapanCache:{load(){fetches++;throw Error('Unexpected network');}},console};
 let source=fs.readFileSync('japan-market.js','utf8');
 source=source.slice(0,source.lastIndexOf('  load();'))+`
 globalThis.setData = items => {payload={items,stores:[{id:'hareruya',name:'晴屋'},{id:'cardrush',name:'Card Rush'}],meta:{generatedAt:new Date().toISOString(),fxSourceAt:new Date().toISOString(),jpyCny:.05,usdJpy:150}};activeProgress.complete=true;populateLanguages();filter();};
 globalThis.getState=()=>({page,scope,display});
 globalThis.watch=ids=>{watched=new Set(ids);};
})();`;
 vm.runInNewContext(source,context);
 return {...context,nodes,body,saved,scopes:{all:node('scopeAll'),live:node('scopeLive'),review:node('scopeReview')},fetches:()=>fetches,articleCount:()=>(node('results').innerHTML.match(/<article /g)||[]).length,click:dataset=>document.click({target:{closest:selector=>selector==='[data-scope]'&&dataset.scope?{dataset}:selector==='[data-page]'&&dataset.page?{dataset}:null}}),csv:async()=>{node('export').events.click();return await blob.text();}};
}
"""
