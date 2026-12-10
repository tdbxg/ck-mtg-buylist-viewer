import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NewFinishUITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_new_finishes_survive_eligibility_and_render_distinct_labels(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const core=require('./market-core.js'),nodes={};
const document={body:{dataset:{}},getElementById:id=>(nodes[id] ||= {value:'',innerHTML:'',textContent:''})};
const context={document,MarketCore:core,localStorage:{getItem:()=>null},Date,Set,WeakMap};
const source=fs.readFileSync('japan-market.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('  function sourceInterrupted('))+`
 globalThis.buyCard=buyCard;
 globalThis.routeCard=row=>{payload={meta:{jpyCny:.05}};return routeCard(row);};
})();`,context);
for(const [finish,label] of [["ripplefoil", "Ripple 波纹闪"], ["silverfoil", "Silver Screen 银幕闪"], ["firstplacefoil", "First Place 冠军闪"], ["fracturefoil", "Fracture 碎裂闪"], ["manafoil", "Mana 法术力闪"], ["chocobotrackfoil", "Chocobo Track 陆行鸟闪"], ["oilslick", "Oil Slick 油膜闪"], ["emblemfoil", "Emblem 徽记闪"], ["facetfoil", "Facet 切面闪"], ["dragonscalefoil", "Dragonscale 龙鳞闪"], ["cosmicfoil", "Cosmic 宇宙闪"], ["singularityfoil", "Singularity 奇点闪"], ["doublerainbowfoil", "Double Rainbow 双彩虹闪"], ["outofsightfoil", "Out of Sight 隐形工艺"]]) {
 const q={condition:'NM',productType:'card',verified:true,scryfallId:'same',language:'EN',finish,
   treatmentEvidence:{treatment:finish,scryfallId:'same'},priceJpy:100,capturedAt:'2026-12-10T00:00:00Z'};
 const row={key:'same',id:'route',name:'Sample',set:'dbl',collectorNumber:'1',productType:'card',finish,language:'EN',
   sale:{...q,store:'ck'},buy:{...q,store:'hareruya'},quotes:[{...q,store:'hareruya'}],
   calculation:{net:10,percent:10,recent:false,reasons:['需重新核价']}};
 assert(core.eligibleOpportunity(row),'a verified named finish must not disappear in the browser');
 assert(core.matchesFinish(row,finish));assert(core.matchesFinish(row,'special'));assert(!core.matchesFinish(row,'foil'));
 assert(!core.eligibleOpportunity({...row,buy:{...row.buy,treatmentEvidence:null}}));
 assert(!core.eligibleOpportunity({...row,buy:{...row.buy,finish:'foil'}}));
 for(const html of [context.buyCard(row),context.routeCard(row)]) {
   assert(html.includes(`class="tag finish-tag finish-special">✧ ${label}</span>`));
 }
 for(const path of ['cardrush.html','opportunities.html','hareruya-opportunities.html'])
   assert(fs.readFileSync(path,'utf8').includes(`<option value="${finish}">${label}</option>`));
}
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_legacy_real_finish_labels_and_unknown_fallback_preserve_quotes(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const fixture=JSON.parse(fs.readFileSync('tests/fixtures/hareruya_legacy_finish_labels.json','utf8'));
const context={document:{querySelector:()=>({value:'0'})},localStorage:{getItem:()=>null},Date,Set,Map,URL};
const source=fs.readFileSync('hareruya-opportunities.js','utf8');
vm.runInNewContext(source.slice(0,source.indexOf('function renderEvents()'))+`
 globalThis.renderRow=(row,direction)=>{state.data={meta:${JSON.stringify(fixture.meta)}};state.direction=direction;return rowMarkup(row);};
`,context);
for(const finish of ['foil','nonfoil','etched','doublerainbowfoil','outofsightfoil','unknown']) {
 const row={finish};
 assert.equal(context.matchesFinish(row,'special'),!['foil','nonfoil','etched','unknown'].includes(finish));
 assert(context.matchesFinish(row,finish));assert(context.matchesFinish(row,''));
 assert.equal(context.matchesFinish(row,'foil'),finish==='foil');
}
const expected={galaxyfoil:'Galaxy 银河闪',etched:'蚀刻闪',ripplefoil:'Ripple 波纹闪',silverfoil:'Silver Screen 银幕闪',foil:'普通闪卡',nonfoil:'非闪'};
for(const row of fixture.items) {
 const before=JSON.stringify(row);
 for(const direction of ['forward','reverse']) {
  const html=context.renderRow(row,direction);
  assert(html.includes(` · EN · NM · ${expected[row.finish]}</small>`),`${row.finish} must have a readable label in ${direction}`);
  assert(html.includes(`data-product="${row.productId}"`));
  assert(html.includes(`${row.set} #${row.collectorNumber}`));
  if(direction==='forward') assert(html.includes(`$${row.ckRetailUsd.toFixed(2)}`),'CK full retail price remains unchanged');
 }
 assert.equal(JSON.stringify(row),before,'rendering must not change identity, price, stock or time');
}
for(const finish of ['futurefoil','<untrusted>','toString','__proto__',null,undefined]) {
 const html=context.renderRow({...fixture.items[0],finish},'forward');
 assert(html.includes(' · EN · NM · 闪别待核对</small>'));
 assert(!html.includes('<untrusted>')&&!html.includes('[object Object]')&&!html.includes('function toString'));
}
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
