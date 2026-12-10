import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CKHareruyaReferenceTests(unittest.TestCase):
    def node(self, script):
        if not shutil.which('node'):
            self.skipTest('Node.js unavailable')
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_verified_physical_print_price_and_retail_spread(self):
        self.node(FIXTURE + r"""
const index = api.buildIndex(catalog(), meta);
const q = api.quote(index, ck, {now});
assert.equal(q.priceJpy, 2000);
assert.equal(q.priceCny, 100);
assert.equal(q.spreadCny, 20); // 2000 JPY - CK retail 10 USD, not CK cash 3 USD.
assert.equal(q.current, true);
assert.equal(q.url, item.hareruyaUrl);
assert.equal(api.date(q.capturedAt), '2026/12/10 20:00:00');
assert.equal(api.quote(index, {...ck, retailUsd:0}).spreadCny, null);
""")

    def test_no_name_or_foil_or_sku_fallback(self):
        self.node(FIXTURE + r"""
const index = api.buildIndex(catalog(), meta);
for (const changed of [{sku:'OTHER'}, {scryfallId:'different'}, {foil:true}, {variation:'etched'}]) {
  assert.equal(api.quote(index, {...ck,...changed},{now}).priceJpy,null);
}
for (const changes of [{language:'JP'}, {condition:'SP'}, {matchStatus:'ambiguousPrint'},
                        {treatmentEvidence:null}, {finish:'etched'}]) {
  assert.equal(api.quote(api.buildIndex(catalog([{...item,...changes}]),meta),ck,{now}).priceJpy,null);
}
""")

    def test_historical_and_failed_quotes_keep_original_values_and_time(self):
        self.node(FIXTURE + r"""
for (const changes of [{quoteStatus:'historical'}, {quoteStatus:'failed'},
                       {hareruyaCapturedAt:'2026-12-01T12:00:00Z'}, {buyAvailable:false}]) {
  const row={...item,...changes};
  const q=api.quote(api.buildIndex(catalog([row]),meta),ck,{now});
  assert.equal(q.priceJpy,2000); assert.equal(q.spreadCny,20);
  assert.equal(q.current,false); assert.match(q.status,/历史|停收|待更新/);
  assert.equal(q.capturedAt,row.hareruyaCapturedAt);
}
const q=api.quote(api.buildIndex(catalog(),meta),ck,{now,cached:true});
assert.equal(q.current,false); assert.match(q.status,/缓存/);
""")

    def test_ambiguous_products_do_not_pick_the_highest_price(self):
        self.node(FIXTURE + r"""
const conflict={...item, productId:'2', key:'2|EN', hareruyaBuyJpy:999999,
 hareruyaUrl:'https://www.hareruyamtg.com/ja/purchase/detail/2?lang=EN'};
const q=api.quote(api.buildIndex(catalog([item,conflict]),{...meta,screenedEnglish:2}),ck,{now});
assert.equal(q.priceJpy,null); assert.match(q.status,/多条|冲突/);
const duplicate=api.quote(api.buildIndex(catalog([item,{...item}]),{...meta,screenedEnglish:2}),ck,{now});
assert.equal(duplicate.priceJpy,2000);
""")

    def test_fx_and_price_missing_never_become_zero_or_new(self):
        self.node(FIXTURE + r"""
const index=api.buildIndex(catalog(),{...meta,usdJpy:0});
const q=api.quote(index,ck,{now});
assert.equal(q.priceJpy,2000); assert.equal(q.priceCny,null); assert.equal(q.spreadCny,null);
for (const value of [null,undefined,'',0,-10,Infinity,NaN]) {
  const result=api.quote(api.buildIndex(catalog([{...item,hareruyaBuyJpy:value}]),meta),ck,{now});
  assert.equal(result.priceJpy,null); assert.equal(result.spreadCny,null);
}
const oldfx=api.quote(api.buildIndex(catalog(),{...meta,fxAt:'2026-11-01T00:00:00Z'}),ck,{now});
assert.equal(oldfx.priceJpy,2000); assert.equal(oldfx.current,false);
assert.match(oldfx.fxStatus,/汇率待更新/);
""")

    def test_batch_mismatch_and_untrusted_urls_rejected(self):
        self.node(FIXTURE + r"""
assert.throws(()=>api.buildIndex({...catalog(),meta:{generatedAt:'old'}},meta));
assert.throws(()=>api.buildIndex(catalog(),{...meta,screenedEnglish:2}));
for (const url of ['javascript:alert(1)','https://evil.test/1',
 'https://www.hareruyamtg.com/ja/purchase/detail/2?lang=EN',
 'https://www.hareruyamtg.com/ja/purchase/detail/1?lang=JP']) {
 const q=api.quote(api.buildIndex(catalog([{...item,hareruyaUrl:url}]),meta),ck,{now});
 assert.equal(q.priceJpy,null);
}
""")

    def test_special_treatment_requires_the_published_proof(self):
        self.node(FIXTURE + r"""
const etched={...item,finish:'etched',treatmentEvidence:{...item.treatmentEvidence,
 treatment:'etched',officialFinish:'etched',ckVariation:'Foil Etched'}};
const card={...ck,foil:true,variation:'Foil Etched'};
const index=api.buildIndex(catalog([etched]),meta);
assert.equal(api.quote(index,card,{now}).priceJpy,2000);
assert.equal(api.quote(index,{...card,variation:'Normal Foil'},{now}).priceJpy,null);
const bad={...etched,treatmentEvidence:{...etched.treatmentEvidence,ckSku:'OTHER'}};
assert.equal(api.quote(api.buildIndex(catalog([bad]),meta),card,{now}).priceJpy,null);
""")

    def test_main_page_removes_europe_and_loads_hareruya_without_blocking_ck(self):
        source = (ROOT / 'app.js').read_text()
        html = (ROOT / 'index.html').read_text()
        self.assertTrue('欧洲' not in source, 'Main script still shows Europe reference')
        self.assertTrue('欧洲' not in html, 'Main page still shows Europe reference')
        self.assertNotIn('loadCardmarketData', source)
        self.assertNotIn('euDesc', html)
        self.assertIn('晴屋回收', source)
        self.assertIn('hareruyaDesc', html)
        self.assertIn('CkHareruya.quote', source)
        self.assertIn('./ck-hareruya.js?', html)
        self.assertIn('loadHareruyaData();', source)
        self.assertNotIn('await loadHareruyaData()', source)

    def test_loading_is_single_flight_and_failure_preserves_last_good_batch(self):
        self.node(FIXTURE + r"""
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('app.js','utf8');
vm.runInThisContext('let hareruyaPromise=null;\n'+source.match(/function loadHareruyaData\([^]*?\n\}/)[0]);
global.state={hareruya:null,data:null};global.CkHareruya=api;
(async()=>{
 let resolve,calls=0;
 global.JapanCache={load:async url=>{calls++; if(url.endsWith('.json'))return new Promise(r=>resolve=r);return catalog();},read:async()=>null};
 const first=loadHareruyaData();assert.equal(first,loadHareruyaData());assert.equal(calls,1);
 resolve({meta});await first;assert.equal(calls,2);assert.equal(state.hareruyaStatus,'loaded');
 const saved=state.hareruya;
 JapanCache.load=async()=>{throw Error('offline')};
 await loadHareruyaData();assert.equal(state.hareruya,saved);assert.equal(state.hareruyaStatus,'cached');
 state.hareruya=null;await loadHareruyaData();assert.equal(state.hareruyaStatus,'failed');
 JapanCache.read=async url=>url.endsWith('.json')?{meta}:catalog();
 await loadHareruyaData();assert.equal(state.hareruyaStatus,'cached');
 assert.equal(api.quote(state.hareruya,ck,{now,cached:true}).capturedAt,item.hareruyaCapturedAt);
 JapanCache.load=async url=>url.endsWith('.json')?{meta}:{...catalog(),meta:{generatedAt:'different'}};
 const retained=state.hareruya;await loadHareruyaData();assert.equal(state.hareruya,retained);
 assert.equal(state.hareruyaStatus,'cached');
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    def test_unknown_prices_sort_after_negative_spreads(self):
        self.node(r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('app.js','utf8');
vm.runInThisContext(source.match(/function applySort\([^]*?\n\}/)[0]);
global.valueRatio=()=>null;global.state={sort:'hareruyaSpreadDesc'};
global.hareruyaView=row=>row.quote;
const rows=[{sku:'unknown',quote:{spreadCny:null}}, {sku:'negative',quote:{spreadCny:-10}},
 {sku:'positive',quote:{spreadCny:20}}];
assert.deepEqual(applySort(rows).map(r=>r.sku),['positive','negative','unknown']);
""")


FIXTURE = r"""
const assert=require('node:assert/strict');
const api=require('./ck-hareruya.js');
const now=Date.parse('2026-12-10T13:00:00Z');
const meta={generatedAt:'2026-12-10T12:30:00Z',usdJpy:160,usdCny:8,
 fxAt:'2026-12-10T00:00:00Z',screenedEnglish:1,maxAgeHours:{hareruya:24,fx:72},
 catalog:{path:'hareruya_opportunity_catalog.json.gz'}};
const ck={sku:'TEST-001',scryfallId:'physical-print',foil:false,variation:'',retailUsd:10,cashUsd:3};
const item={key:'1|EN',productId:'1',ckSku:ck.sku,scryfallId:ck.scryfallId,
 language:'EN',condition:'NM',matchStatus:'verified',finish:'nonfoil',
 buyAvailable:true,quoteStatus:'current',hareruyaBuyJpy:2000,
 hareruyaCapturedAt:'2026-12-10T12:00:00Z',
 hareruyaUrl:'https://www.hareruyamtg.com/ja/purchase/detail/1?lang=EN',
 treatmentEvidence:{ckSku:ck.sku,scryfallId:ck.scryfallId,ckVariation:'',
 treatment:'nonfoil',officialFinish:'nonfoil',evidenceBasis:'explicitBothSourcesAndOfficialPhysicalPrint'}};
function catalog(rows=[item]){return {meta:{generatedAt:meta.generatedAt},items:rows};}
"""
