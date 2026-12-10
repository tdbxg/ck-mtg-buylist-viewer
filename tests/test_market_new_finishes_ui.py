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
for(const [finish,label] of [['ripplefoil','Ripple 波纹闪'],['silverfoil','Silver Screen 银幕闪']]) {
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
 for(const path of ['cardrush.html','opportunities.html'])
   assert(fs.readFileSync(path,'utf8').includes(`<option value="${finish}">${label}</option>`));
}
"""
        result = subprocess.run(['node', '-e', script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
