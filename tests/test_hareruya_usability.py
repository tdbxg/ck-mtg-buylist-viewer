"""Exercise real page code with DOM stubs, without collectors or publication."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function page(file, stored, blocked=false) {
  const elements=new Map(), writes=[];
  function element(selector) {
    if(!elements.has(selector)) elements.set(selector,{value:'',checked:false,textContent:'',innerHTML:'',hidden:false,disabled:false,dataset:{},listeners:{},
      addEventListener(name,callback){this.listeners[name]=callback;},setAttribute(){},replaceChildren(...children){this.children=children;},options:[]});
    return elements.get(selector);
  }
  const html=fs.readFileSync(file.replace('.js','.html'),'utf8');
  const freshInput=html.match(/<input\b[^>]*id="freshOnly"[^>]*>/);
  element('#freshOnly').checked=Boolean(freshInput && /\schecked(?:\s|>|=)/.test(freshInput[0]));
  const document={body:{dataset:{}},querySelector:element,getElementById:id=>element('#'+id),querySelectorAll:()=>[],
    createDocumentFragment:()=>({children:[],appendChild(node){this.children.push(node);}})};
  const context={console,document,URL,URLSearchParams,Date,Option:function(){},location:{search:'',href:'https://example.test/'+file.replace('.js','.html')},
    localStorage:{getItem(key){if(blocked)throw Error('blocked');return key==='mtg-japan-display-v1'?stored:null;},setItem(key,value){if(blocked)throw Error('blocked');writes.push([key,value]);}},
    setTimeout(){},history:{replaceState(){}}};context.window=context;
  vm.createContext(context);
  let source=fs.readFileSync(file,'utf8');
  source=file==='hareruya.js'?source.slice(0,source.lastIndexOf('init().catch')):source.replace(/\nload\(\);\s*$/,'');
  vm.runInContext(source,context);
  return {context,e:element,writes,run:code=>vm.runInContext(code,context)};
}
'''


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class HareruyaUsabilityTests(unittest.TestCase):
    def execute(self, script):
        result = subprocess.run([shutil.which('node'), '-e', HARNESS + script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_preferences_allowlist_and_restricted_storage_on_both_pages(self):
        self.execute(r'''
for(const file of ['hareruya.js','hareruya-movers.js']) {
  for(const stored of [null,'{broken','null','[]','{"pageSize":99999,"density":"injected"}']) {
    const p=page(file,stored);assert.equal(p.run('state.pageSize'),60);assert.equal(p.run('state.density'),'compact');
  }
  const p=page(file,'{"pageSize":120,"density":"comfortable"}');assert.equal(p.run('state.pageSize'),120);assert.equal(p.run('state.density'),'comfortable');
  const restricted=page(file,'{}',true);assert.doesNotThrow(()=>restricted.run('saveViewPreferences()'));
  assert.equal(restricted.run('state.pageSize'),60);
}
''')

    def test_finish_labels_preserve_unknown_and_etched_identity(self):
        self.execute(r'''
for(const file of ['hareruya.js','hareruya-movers.js']) {
  const p=page(file,null);
  for(const [row,kind,label] of [[{foil:true},'foil','★ 闪卡'],[{foil:false},'nonfoil','非闪'],[{},'unknown','闪别未知'],[{finish:'etched',foil:true},'etched','✦ 蚀刻闪'],[{variation:'【EN】【Etched Foil】《Card》',foil:true},'etched','✦ 蚀刻闪'],[{variation:'【EN】《Etched Champion》',foil:false},'nonfoil','非闪'],[{finish:'unknown',foil:true},'unknown','闪别未知'],[{finish:'special'},'special','◆ 特殊工艺'],[{finish:'foil',variation:'【サージ・Foil】《Card》',foil:true},'special','◆ 特殊工艺'],[{finish:'foil',variation:'【Etched Foil】《Card》',foil:true},'etched','✦ 蚀刻闪'],[{variation:'【EN】【サージ・Foil】(059)■ボーダーレス■《オークの弓使い/Orcish Bowmasters》[HOC] 黒R',foil:true},'special','◆ 特殊工艺'],[{variation:'【EN】《Primal Surge》',foil:false},'nonfoil','非闪'],[{variation:'【EN】《Etched Oracle》',foil:false},'nonfoil','非闪']]) {
    const f=p.run('finishInfo('+JSON.stringify(row)+')');assert.equal(f.kind,kind);assert.equal(f.label,label);
    if(row.foil===true && !row.finish && !row.variation)assert(f.title.includes('工艺未细分'));
  }
}
''')

    def test_query_pagination_resets_and_preserves_filtering(self):
        self.execute(r'''
const p=page('hareruya.js',null);
p.run(`state.payload={meta:{},items:Array.from({length:135},(_,i)=>({productId:String(i),name:i===134?'Needle':'Card '+i,language:'EN',buy:{EN:1000-i},sale:{},set:'TST'}))};renderCard=row=>row;updateDataHint=()=>{};bindEvents();render();`);
assert.equal(p.e('#cardsGrid').children[0].children.length,60);
p.run('state.page=3');p.e('#pageSizeSelect').value='120';p.e('#pageSizeSelect').listeners.change();
assert.equal(p.run('state.page'),1);assert.equal(p.e('#cardsGrid').children[0].children.length,120);
p.e('#pageSizeSelect').value='240';p.e('#pageSizeSelect').listeners.change();assert.equal(p.e('#cardsGrid').children[0].children.length,135);
p.run("state.query='Needle';state.page=3;render()");assert.equal(p.run('state.page'),1);assert.equal(p.e('#cardsGrid').children[0].children.length,1);
p.e('#densitySelect').value='comfortable';p.e('#densitySelect').listeners.change();assert.equal(p.context.document.body.dataset.density,'comfortable');
assert.deepEqual(JSON.parse(p.writes.at(-1)[1]),{pageSize:240,density:'comfortable'});
''')

    def test_default_and_reset_show_all_captured_quotes_and_optional_fresh_filter(self):
        self.execute(r'''
const p=page('hareruya.js',null);
p.run(`state.payload={meta:{items:3},items:[
 {productId:'old',name:'Old Card',language:'EN',buy:{EN:100},buyCapturedAt:'2020-01-01T00:00:00Z',sale:{}},
 {productId:'new',name:'New Card',language:'EN',buy:{EN:200},buyCapturedAt:new Date().toISOString(),sale:{}},
 {productId:'failed',name:'Failed Card',language:'EN',buy:{EN:300},buyCapturedAt:new Date().toISOString(),captureError:'HTTP403',sale:{}}
]}; state.fullLoaded=true; renderCard=row=>row; bindEvents(); readControls(); render();`);
assert.equal(p.e('#freshOnly').checked,false,'initial HTML must not hide old captured quotes');
assert.equal(p.run('state.results.length'),3);
assert(p.e('#fullDataHintText').textContent.includes('已收录 3 条报价'));
assert(p.e('#fullDataHintText').textContent.includes('当前筛选 3 条'));
assert(p.e('#fullDataHintText').textContent.includes('不代表晴屋全店总量'));
assert.equal(p.e('#showAllButton').hidden,true);
p.e('#freshOnly').checked=true;p.e('#freshOnly').listeners.change();
assert.equal(p.run('state.results.length'),1);
assert(p.e('#fullDataHintText').textContent.includes('2 条历史报价被隐藏'));
assert.equal(p.e('#showAllButton').hidden,false);
assert.notEqual(p.e('#filterSummary').textContent,'默认筛选');
p.e('#resetButton').listeners.click();
assert.equal(p.e('#freshOnly').checked,false,'reset should remove the freshness filter');
assert.equal(p.run('state.results.length'),3);
assert.equal(p.run("isFresh(state.payload.items[0])"),false,'old rows must not become fresh');
assert.equal(p.run("isFresh(state.payload.items[2])"),false,'failed capture must not become fresh');
''')

    def test_loading_hint_distinguishes_partial_payload_from_captured_directory(self):
        self.execute(r'''
const p=page('hareruya.js',null);
p.run(`state.payload={meta:{items:50},items:[{productId:'one',language:'EN',buy:{EN:100},sale:{}}]}; renderCard=row=>row; readControls(); render();`);
assert.equal(p.e('#fullDataHint').hidden,false);
assert(p.e('#fullDataHintText').textContent.includes('已载入 1 条'));
assert(p.e('#fullDataHintText').textContent.includes('正在加载'));
assert.equal(p.e('#showAllButton').hidden,true);
''')

    def test_rank_pagination_filter_and_safe_watch_storage(self):
        self.execute(r'''
const p=page('hareruya-movers.js',null,true);p.e('#metricSelect').value='buy';
p.run(`state.data={cards:{},periods:{day:{buy:{comparable:160,items:[]}}}};for(let i=0;i<160;i++){const key=String(i);state.data.cards[key]={name:'Card '+i,productId:key,language:'EN',set:'TST',collectorNumber:key,finish:i===0?'etched':i===1?'unknown':'foil'};state.data.periods.day.buy.items.push({key,previousJpy:100,currentJpy:i<130?200:50,deltaJpy:i<130?100:-50,deltaPct:i<130?100:-50,previousAt:'2026-12-03T12:00:00Z',currentAt:'2026-12-04T12:00:00Z'});}render();`);
assert.equal((p.e('#risingRows').innerHTML.match(/<tr /g)||[]).length,60);
p.run('state.pages={rising:3,falling:2}');p.e('#pageSizeSelect').value='120';assert.doesNotThrow(()=>p.e('#pageSizeSelect').listeners.change());
assert.equal(p.run('state.pages.rising'),1);assert.equal(p.run('state.pages.falling'),1);
assert.equal((p.e('#risingRows').innerHTML.match(/<tr /g)||[]).length,120);
p.e('#finishFilter').value='etched';p.e('#finishFilter').listeners.input();
assert.equal((p.e('#risingRows').innerHTML.match(/<tr /g)||[]).length,1);assert(p.e('#risingRows').innerHTML.includes('✦ 蚀刻闪'));
assert(p.e('#risingRows').innerHTML.includes('前价 ¥'));assert(p.e('#risingRows').innerHTML.includes('data-watch="0"'));
assert.doesNotThrow(()=>p.e('.rank-boards').listeners.click({target:{closest:()=>({dataset:{watch:'0'}})}}));
assert.equal(p.run("state.saved.has('0')"),true);
''')

    def test_both_pages_offer_all_sizes_and_versioned_assets(self):
        for page in ('hareruya', 'hareruya-movers'):
            html = (ROOT / f'{page}.html').read_text()
            for size in (60, 120, 240): self.assertIn(f'<option value="{size}">{size} 条</option>', html)
            self.assertIn('data-density="compact"', html)
            self.assertIn(f'{page}.js?v=' + ('20261210-coverage-v2' if page == 'hareruya' else '20261204-usability-v1'), html)
            self.assertIn(f'{page}.css?v=20261204-usability-v1', html)


if __name__ == '__main__': unittest.main()
