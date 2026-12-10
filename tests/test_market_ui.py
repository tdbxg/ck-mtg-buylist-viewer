import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MarketUITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_promo_badges_preserve_finish_in_buylist_and_opportunity_cards(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const core=require('./market-core.js'),nodes={};
const document={body:{dataset:{}},getElementById:id=>(nodes[id] ||= {value:'',innerHTML:'',textContent:''})};
const context={document,MarketCore:core,localStorage:{getItem:()=>null},Date,Set,WeakMap};
const source=fs.readFileSync('japan-market.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('  function sourceInterrupted('))+`
 globalThis.buyCard = buyCard;
 globalThis.routeCard = row => {payload={meta:{jpyCny:.05}};return routeCard(row);};
})();`,context);
const quote={id:'hareruya:1',store:'hareruya',condition:'NM',finish:'foil',verified:true,priceJpy:900,capturedAt:'2026-12-10T00:00:00Z',url:'https://example.test/quote'};
const base={key:'print|foil|EN',id:'route1',name:'Example Card',set:'pfin',collectorNumber:'1s',productType:'card',language:'EN',finish:'foil',condition:'NM',quotes:[quote]};
const sale={...quote,store:'ck',quantity:1,priceJpy:500,currency:'JPY'};
const route={...base,sale,buy:quote,calculation:{net:400,percent:80,inStock:false,reasons:['库存待确认']}};
for(const [type,label] of [['prerelease','售前赛版'],['promopack','促销章版']]){
 for(const [finish,finishLabel] of [['foil','★ 普通闪卡'],['nonfoil','非闪']]){
  const promoEvidence={promoType:type};
  const buy=context.buyCard({...base,finish,promoEvidence,quotes:[{...quote,finish,promoEvidence}]});
  const opp=context.routeCard({...route,finish,promoEvidence,sale:{...sale,finish,promoEvidence},buy:{...quote,finish,promoEvidence}});
  for(const html of [buy,opp]){
   assert.match(html,new RegExp(`class="tag promo-tag finish-special" data-promo="${type}"[^>]*>${label}</span>`));
   assert.equal((html.match(/data-promo=/g)||[]).length,1,'shared promo badge appears once');
   assert(html.includes(`class="tag finish-tag finish-${finish}">${finishLabel}</span>`),'original foil or nonfoil remains separately visible');
  }
 }
 const quoteOnly=context.buyCard({...base,quotes:[{...quote,promoEvidence:{promoType:type}}]});
 assert.match(quoteOnly,new RegExp(`data-promo="${type}"[^>]*>${label}</span>`),'quote metadata remains visible when card metadata is absent');
}
for(const promoEvidence of [undefined,{}, {promoType:'unknown'}, {promoType:'toString'}]){
 assert.doesNotMatch(context.buyCard({...base,promoEvidence,variant:'Prerelease Foil'}),/promo-tag|售前赛版|促销章版/);
 assert.doesNotMatch(context.routeCard({...route,promoEvidence}),/promo-tag|售前赛版|促销章版/);
}
const sealed=context.buyCard({...base,productType:'sealed',promoEvidence:{promoType:'prerelease'},quotes:[{...quote,promoEvidence:{promoType:'prerelease'}}]});
assert.doesNotMatch(sealed,/promo-tag|售前赛版|促销章版/,'sealed products are not tagged as promo singles');
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_fees_currency_discount_and_stock_independent_of_quote_age(self):
        script = r"""
const assert=require('node:assert/strict');
const core=require('./market-core.js');
const now=Date.parse('2026-12-04T00:00:00Z');
const row={sale:{priceJpy:1000,store:'hareruya',quantity:1,capturedAt:'2026-12-03T23:00:00Z'},buy:{priceJpy:2000,store:'ck',capturedAt:'2026-12-03T23:00:00Z'},reasons:[]};
const meta={jpyCny:.05,fxSourceAt:'2026-12-03T00:00:00Z'};
const result=core.calculate(row,{ckPayout:70,feeCny:5,taxPercent:10},meta,now);
assert.equal(result.receive,1400);assert.equal(result.fees,200);assert.equal(result.net,200);
assert.equal(result.inStock,true);
assert.equal(core.calculate({...row,buy:{...row.buy,store:'bigmagic'}},{ckPayout:70,feeCny:0,taxPercent:0},meta,now).net,1000);
assert.equal(core.calculate(row,{ckPayout:70,feeCny:0,taxPercent:0},meta,now+86400000).inStock,true);
assert.equal(core.fresh('2099-01-01T00:00:00Z',24,now),false);
const pdf={...row.buy,store:'dorasuta_otaroad_mtg',sourceDocumentDate:'2026-11-13'};
assert.equal(core.quoteFresh(pdf,24,now),false);
assert.equal(core.quoteFresh({...pdf,sourceDocumentDate:'2026-12-04'},24,now),true);
assert.equal(core.calculate({...row,buy:pdf},{ckPayout:70,feeCny:0,taxPercent:0},meta,now).inStock,true);
assert(!core.calculate({...row,buy:pdf},{ckPayout:70,feeCny:0,taxPercent:0},meta,now).reasons.some(reason=>reason.includes('需重新核价')));
assert.equal(pdf.sourceDocumentDate,'2026-11-13','old original document date is not refreshed');
assert.equal(core.search({name:'Chrome Mox',set:'slz',collectorNumber:'340'},'SLZ 340'),true);
assert.equal(core.search({name:'Chrome Mox',set:'slz',collectorNumber:'340'},'SLZ 219'),false);
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_same_origin_image_selected_and_original_fallback_is_bounded(self):
        script = r"""
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
global.window=global;global.document={currentScript:{src:'http://118.178.183.118/card-images.js'}};
const source='https://cards.scryfall.io/normal/front/8/5/85daec42-c0a4-451b-9072-cdc50488657c.jpg?1787661669';
const path='card-images/85daec42-c0a4-451b-9072-cdc50488657c-0123456789ab.jpg';
global.fetch=async()=>({ok:true,json:async()=>({images:{[source]:{path}}})});
vm.runInThisContext(fs.readFileSync('card-images.js','utf8'));
CardImages.ready.then(()=>{
 const img={dataset:{},classList:{add(){}},alt:'Chrome Mox'};CardImages.attach(img,source);
 assert.equal(img.src,'http://118.178.183.118/'+path);
 img.onerror();assert.equal(img.src,source);img.onerror();assert.match(img.alt,/加载失败/);
 assert.equal(CardImages.url(source+'1'),source+'1');
}).catch(e=>{console.error(e);process.exitCode=1});
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_partial_shards_merge_without_double_counting_and_ignore_stale_selection(self):
        script = r"""
const assert=require('node:assert/strict');
const core=require('./market-core.js');
(async()=>{
 const card={key:'print|0|EN',name:'Card',productType:'card',quotes:[{id:'store-a:1',store:'store-a',priceJpy:100}]};
 const other={...card,quotes:[{id:'store-b:2',store:'store-b',priceJpy:200}]};
 const merged=core.mergeRows([[card],[card,other]]);
 assert.equal(merged.length,1);assert.equal(merged[0].quotes.length,2);assert.equal(card.quotes.length,1);
 const sealed={...card,key:'store-a:box',productType:'sealed',quotes:[{id:'store-a:box',priceJpy:10000}]};
 const old={url:'japan-data/store-a-card-0000000000000001.json.gz'};
 const current={url:'japan-data/store-a-sealed-0000000000000002.json.gz'};
 let resolveOld,oldCalls=0,newCalls=0;
 const loader=core.createShardLoader(async shard=>{
  if(shard.url===old.url){oldCalls++;return await new Promise(resolve=>{resolveOld=resolve;});}
  newCalls++;return {items:[sealed]};
 });
 const firstUpdates=[],secondUpdates=[];
 const first=loader.load([old],state=>firstUpdates.push(state));
 await Promise.resolve();await Promise.resolve();
 await loader.load([current],state=>secondUpdates.push(state));
 resolveOld({items:[card]});await first;
 assert.equal(firstUpdates.length,1,'a late old selection must not overwrite the new view');
 assert.equal(secondUpdates.at(-1).items[0].productType,'sealed');
 assert.equal(secondUpdates.at(-1).complete,true);
 await loader.load([old],()=>{});assert.equal(oldCalls,1,'immutable shards should be reused');
 const failedUpdates=[];
 const failed=core.createShardLoader(async()=>{throw Error('offline');});
 await failed.load([current],s=>failedUpdates.push(s));
 assert.equal(failedUpdates.at(-1).complete,false);
 assert.equal(failedUpdates.at(-1).failed.length,1);
 const manifest={shards:[{...old,store:'a',productType:'card'},{...current,store:'a',productType:'sealed'}]};
 assert.deepEqual(core.selectShards(manifest,'sealed','a'),[manifest.shards[1]]);
 assert.throws(()=>core.selectShards({shards:[{store:'a',productType:'card',url:'https://other.test/private.json.gz'}]},'card'));
 assert.equal(newCalls,1);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_opportunities_require_matching_nm_single_cards_on_both_sides(self):
        script = r"""
const assert=require('node:assert/strict');
const core=require('./market-core.js');
const sale={store:'ck',verified:true,scryfallId:'one',language:'EN',finish:'foil',condition:'NM',productType:'card'};
const row={productType:'card',sale,buy:{...sale,store:'bigweb_online'}};
assert.equal(core.eligibleOpportunity(row),true);
for(const patch of [{condition:'PLD'},{condition:'unknown'},{productType:'sealed'},{language:'JP'},{finish:'etched'},{finish:'special'},{scryfallId:'two'},{verified:false},{store:'ck'}]){
 assert.equal(core.eligibleOpportunity({...row,buy:{...row.buy,...patch}}),false,JSON.stringify(patch));
}
assert.equal(core.eligibleOpportunity({...row,productType:'sealed'}),false);
assert.equal(core.eligibleOpportunity({...row,sale:{...sale,condition:'DAMAGED'}}),false);
assert.equal(core.finishOf({foil:null}),'unknown');
assert.equal(core.finishOf({finish:'not_applicable',foil:null}),'not_applicable');
assert.equal(core.search({name:'FINAL FANTASY 30 packs',rawSet:'FIN',sourceProductId:'3460951'},'FIN 3460951'),true);
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_offer_render_preserves_source_condition_and_zero_category_label(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const core=require('./market-core.js'), nodes={};
const document={body:{dataset:{}},getElementById:id=>(nodes[id] ||= {value:'',innerHTML:'',textContent:''})};
const context={document,MarketCore:core,localStorage:{getItem:()=>null},Date,Set,WeakMap};
const source=fs.readFileSync('japan-market.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('  function populateStores()'))+`
 globalThis.render = buyCard;
 globalThis.sources = (stores, type) => {payload={stores};category=type;renderSources();};
})();`,context);
const row={key:'lotus|0|EN',name:'Black Lotus',productType:'card',language:'EN',finish:'nonfoil',condition:'PLD',quotes:[
 {id:'a',store:'cardrush',condition:'PLD',conditionRaw:'NM-',finish:'nonfoil',verified:true,priceJpy:100},
 {id:'b',store:'cardrush',condition:'PLD',conditionRaw:'EX+',finish:'nonfoil',verified:true,priceJpy:90}
]};
const html=context.render(row);
assert.match(html,/PLD \/ 有磨损 · 原店 NM-/);
assert.match(html,/PLD \/ 有磨损 · 原店 EX\+/);
assert.equal((html.match(/>非闪</g)||[]).length,1,'shared finish is prominent once, not repeated in every offer');
assert.match(html,/<article class="quote-card finish-nonfoil" data-finish="nonfoil">/);
assert.match(html,/<span class="tag finish-tag finish-nonfoil">非闪<\/span>/);
assert.match(html,/<details class="quote-details"><summary>来源与品相<\/summary>/);
for (const [finish,label] of Object.entries({foil:'★ 普通闪卡',etched:'✦ 蚀刻闪',special:'✧ 特殊工艺',unknown:'闪别待核对'})) {
 const rendered=context.render({...row,finish,quotes:row.quotes.map(q=>({...q,finish}))});
 assert(rendered.includes(`data-finish="${finish}"`));
 assert(rendered.includes(`class="tag finish-tag finish-${finish}">${label}</span>`));
}
const failedQuote=context.render({...row,quotes:[{...row.quotes[0],failed:true}]});
assert.match(failedQuote,/<small class="quote-status warn">更新异常 · 需重新核价<\/small>/);
const escaped=context.render({...row,quotes:[{...row.quotes[0],conditionRaw:'<EX>'}]});
assert.match(escaped,/原店 &lt;EX&gt;/);
const visible=markup=>markup.replace(/<details\b[\s\S]*?<\/details>/g,'');
assert.match(visible(html),/<span class="tag condition-badge">原店 NM-<\/span>/);
assert.match(visible(html),/<span class="tag condition-badge">原店 EX\+<\/span>/);
assert.match(visible(escaped),/<span class="tag condition-badge">原店 &lt;EX&gt;<\/span>/);
const mixed=context.render({...row,quotes:['NM','SP','MP','HP'].map((grade,i)=>({...row.quotes[0],id:'dragon'+i,store:'dorasuta_otaroad_mtg',condition:i?'PLD':'NM',conditionRaw:grade,priceJpy:100-i*10}))});
const mixedVisible=visible(mixed);
assert.match(mixedVisible,/<span class="tag condition-badge">NM \/ 美品<\/span>/);
for(const grade of ['SP','MP','HP']) assert(mixedVisible.includes(`<span class="tag condition-badge">原店 ${grade}</span>`));
assert.equal((mixedVisible.match(/class="tag condition-badge"/g)||[]).length,4,'each grade stays visible beside its own quote');
assert.doesNotMatch(visible(context.render({...row,quotes:[{...row.quotes[0],condition:'NM',conditionRaw:'NM'}]})),/condition-badge/,'uniform exact grade needs no duplicate badge');
const pdfHtml=context.render({...row,quotes:[{...row.quotes[0],sourceFile:'SLZ.pdf',sourcePage:2,sourceDocumentDate:'2026-12-03',perCustomerLimit:4}]});
assert.match(pdfHtml,/原表 2026-12-03 · 第 2 页/);
assert.match(pdfHtml,/每人每款限 4 张 · 总需求未提供/);
context.sources([{id:'cardrush',name:'Card Rush',status:'ok',coverageStatus:'snapshotComplete',cardQuotes:100,sealedQuotes:0}],'sealed');
assert.match(nodes.sources.innerHTML,/暂无密封公开报价/);
assert.doesNotMatch(nodes.sources.innerHTML,/已纳入完整快照/);
assert.match(nodes.sources.innerHTML,/<strong>0<\/strong>/);
context.sources([{id:'dorasuta',name:'Dragon Star',cardQuotes:0,coverageStatus:'blocked',status:'blocked',error:'HTTP 403'}],'card');
assert.match(nodes.sources.innerHTML,/来源拒绝访问 · 尚未接入/);
const failed={id:'bigweb_online',name:'BIGWEB',status:'collecting',coverageStatus:'collecting',cardQuotes:0,sealedQuotes:0,progress:{error:'Duplicate source page',snapshotState:'rejected',categories:[
 {productType:'card',totalItems:110058,completedItems:200,totalPages:1101,completedPages:2},
 {productType:'sealed',totalItems:819,completedItems:100,totalPages:9,completedPages:1}
]}};
context.sources([failed],'card');
assert.match(nodes.sources.innerHTML,/采集待恢复/);
assert.match(nodes.sourceDetails.innerHTML,/200 \/ 110,058 项/);
assert.doesNotMatch(nodes.sources.innerHTML,/200 \/ 110,058 项/);
assert.doesNotMatch(nodes.sources.innerHTML,/采集中|完整快照/);
assert.match(nodes.sourceDetails.innerHTML,/采集待恢复/);
context.sources([{...failed,progress:{...failed.progress,error:null}}],'sealed');
assert.match(nodes.sources.innerHTML,/暂无密封公开报价 · 采集待恢复/);
assert.match(nodes.sourceDetails.innerHTML,/100 \/ 819 项/);
assert.doesNotMatch(nodes.sources.innerHTML,/采集中/);
context.sources([{...failed,cardQuotes:300,completedAt:'2026-12-04T00:00:00Z',progress:{...failed.progress,status:'retained'}}],'card');
assert.match(nodes.sources.innerHTML,/上次完整快照保留/);
assert.match(nodes.sources.innerHTML,/<strong>300<\/strong>/);
assert.doesNotMatch(nodes.sources.innerHTML,/采集中/);
context.sources([{id:'bigweb_online',name:'BIGWEB',cardQuotes:1900,status:'partial',coverageStatus:'partial',catalogCoverage:{observedItems:2000,reportedItems:110058,scanFinished:false}}],'card');
assert.match(nodes.sources.innerHTML,/部分已发布 · 继续采集/);
assert.match(nodes.sourceDetails.innerHTML,/2,000 项 · 来源报告 110,058 项（含密封）/);
assert.doesNotMatch(nodes.sources.innerHTML,/完整公开目录/);
context.sources([{id:'bigweb_online',name:'BIGWEB',cardQuotes:109239,status:'partial',coverageStatus:'partial',catalogCoverage:{observedItems:110057,reportedItems:110059,scanFinished:true,missingItems:2}}],'card');
assert.match(nodes.sources.innerHTML,/<small class="source-gap warn">源站少返回 2 项<\/small>/);
assert.match(nodes.sourceDetails.innerHTML,/与源站计数相差 2 项/);
assert.doesNotMatch(nodes.sources.innerHTML,/完整公开目录/);
context.sources([{id:'bigmagic_namba',name:'BIGMAGIC なんば',cardQuotes:0,coverageStatus:'officialEmpty'}],'card');
assert.match(nodes.sources.innerHTML,/官方暂未刊登报价/);
assert.match(nodes.sources.innerHTML,/<strong>0<\/strong>/);

"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_official_condition_object_uses_labels_in_render_and_csv(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const core=require('./market-core.js'), nodes={};let csvBlob;
const document={body:{dataset:{}},getElementById:id=>(nodes[id] ||= {value:'',addEventListener:(event,fn)=>nodes[id][event]=fn}),createElement:()=>({click(){}})};
const context={document,MarketCore:core,localStorage:{getItem:()=>null},Date,Set,WeakMap,Blob,setTimeout:()=>{},URL:{createObjectURL:blob=>(csvBlob=blob,'blob:test'),revokeObjectURL(){}}};
const source=fs.readFileSync('japan-market.js','utf8');
const exports=source.slice(source.indexOf("  $('export').addEventListener"),source.lastIndexOf('  applyDisplayPreferences();'));
vm.runInNewContext(source.slice(0,source.indexOf('  function populateStores()'))+exports+`
 globalThis.render = buyCard;
 globalThis.rawCondition = sourceConditionName;
 globalThis.exportRow = row => {result=[row];activeProgress.complete=true;};
})();`,context);
const row={key:'official|1|EN',name:'Official condition example',productType:'card',language:'EN',finish:'foil',condition:'NM',quotes:[
 {id:'official:1',store:'bigweb_online',condition:'NM',conditionRaw:{id:4,web:'NM Foil',name:'NM',is_active:1},finish:'foil',foil:true,verified:true,priceJpy:100}
]};
assert.equal(context.rawCondition(row.quotes[0]),'NM Foil');
assert.equal(context.rawCondition({conditionRaw:{id:1,name:'NM'}}),'NM');
assert.equal(context.rawCondition({conditionRaw:' EX+ '}),'EX+');
assert.equal(context.rawCondition({conditionRaw:{id:4,web:{unexpected:true}}}),'');
const html=context.render(row);
assert.match(html,/NM \/ 美品 · 原店 NM Foil/);assert.match(html,/>★ 普通闪卡</);
assert.doesNotMatch(html,/object Object|is_active/);
context.exportRow(row);nodes.export.click();
csvBlob.text().then(text=>{
 assert.match(text,/"普通闪卡","NM \/ 美品","NM Foil"/);
 assert.doesNotMatch(text,/object Object|is_active/);
}).catch(error=>{console.error(error);process.exitCode=1;});
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_packaging_languages_display_and_remain_selectable(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const language={value:'',options:[{value:''},{value:'EN'},{value:'JP'},{value:'unknown'}],innerHTML:''};
const context={document:{body:{dataset:{}},getElementById:()=>language},MarketCore:require('./market-core.js'),localStorage:{getItem:()=>null},Date,Set,WeakMap};
const source=fs.readFileSync('japan-market.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('  function updateStatus()'))+`
 globalThis.name = languageName;
 globalThis.match = matchesLanguage;
 globalThis.populate = items => {payload={items};populateLanguages();};
 globalThis.render = buyCard;
})();`,context);
for(const [code,label] of Object.entries({EN:'英文',JP:'日文',JA:'日文',FR:'法文',DE:'德文',IT:'意大利文',ES:'西班牙文',PT:'葡萄牙文',RU:'俄文',KO:'韩文','ZH-CN':'简体中文','ZH-TW':'繁体中文'})){
 assert.equal(context.name(code.toLowerCase()),label);
 assert(context.match({language:code.toLowerCase()},code));
}
const rows=[{language:'fr'},{language:'DE'},{language:'IT'},{language:'other'},{language:'unknown'},{language:null},{language:'xyz'},{language:'JP'}];
context.populate(rows);
assert.match(language.innerHTML,/<option value="FR">法文<\/option>/);
assert.match(language.innerHTML,/<option value="other">其他语言<\/option>/);
assert.match(language.innerHTML,/<option value="XYZ">其他语言 · XYZ<\/option>/);
assert.match(language.innerHTML,/<option value="unknown">语言待确认<\/option>/);
assert.equal(rows.filter(row=>context.match(row,'FR')).length,1);
assert.equal(rows.filter(row=>context.match(row,'JP')).length,1);
assert.equal(rows.filter(row=>context.match(row,'unknown')).length,2);
assert.equal(rows.filter(row=>context.match(row,'other')).length,1);
assert.equal(rows.filter(row=>context.match(row,'XYZ')).length,1);
assert.equal(context.name('zh_hans'),'简体中文');
const html=context.render({key:'french-box',name:'French booster box',language:'fr',productType:'sealed',unit:'box',quotes:[{store:'hareruya',priceJpy:100,unit:'box'}]});
assert.match(html,/>法文</);assert.doesNotMatch(html,/>日文</);
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
