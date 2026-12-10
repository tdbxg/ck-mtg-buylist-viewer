"""Exercise the original Hareruya directory without an age-based price gate."""
import shutil
import subprocess
import unittest
from pathlib import Path

from test_hareruya_usability import HARNESS

ROOT = Path(__file__).resolve().parents[1]

CARD_DOM = r'''
function node() {
 const children=new Map(),classes=new Set();
 return {dataset:{},textContent:'',innerHTML:'',hidden:false,
  classList:{add(value){classes.add(value);},contains(value){return classes.has(value);}},
  querySelector(selector){if(!children.has(selector))children.set(selector,node());return children.get(selector);},
  addEventListener(){},remove(){},after(){}};
}
function withCards(p) {
 p.e('#cardTemplate').content={firstElementChild:{cloneNode:()=>node()}};
 p.context.document.createElement=()=>node();
 return p;
}
'''


@unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
class HareruyaNoAgeGateTests(unittest.TestCase):
    def execute(self, script):
        result = subprocess.run([shutil.which('node'), '-e', HARNESS + CARD_DOM + script],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_removed_control_and_old_flag_cannot_hide_recorded_rows(self):
        html = (ROOT / 'hareruya.html').read_text()
        source = (ROOT / 'hareruya.js').read_text()
        self.assertNotIn('freshOnly', html)
        self.assertNotIn('freshOnly', source)
        self.execute(r'''
const p=page('hareruya.js',null);
p.run(`state.payload={meta:{},items:[
 {productId:'old',name:'Old',language:'EN',buy:{EN:100},buyCapturedAt:'2020-01-01T00:00:00Z'},
 {productId:'future',name:'Future',language:'EN',buy:{EN:200},buyCapturedAt:'2099-01-01T00:00:00Z'},
 {productId:'unknown',name:'Unknown',language:'EN',buy:{EN:300}},
 {productId:'failed',name:'Failed',language:'EN',buy:{EN:400},captureError:'HTTP 403'},
 {productId:'none',name:'No quote',language:'EN',buy:{}}
]};state.freshOnly=true;state.fullLoaded=true;renderCard=row=>row;bindEvents();readControls();render();`);
assert.equal(p.run('state.results.length'),5);
p.e('#buyableOnly').checked=true;p.e('#buyableOnly').listeners.input();
assert.equal(p.run('state.results.length'),4);
assert.equal(p.run("state.results.find(r=>r.productId==='old').buyCapturedAt"),'2020-01-01T00:00:00Z');
p.e('#searchInput').value='Old';p.e('#searchInput').listeners.input();assert.equal(p.run('state.results.length'),1);
p.e('#resetButton').listeners.click();assert.equal(p.run('state.results.length'),5);
assert.match(p.e('#fullDataHintText').textContent,/原报价时间/);
assert.doesNotMatch(p.e('#fullDataHintText').textContent,/24\s*小时|隐藏|待重新核价/);
''')

    def test_old_prices_keep_source_time_without_age_warning_or_dimming(self):
        self.execute(r'''
const p=withCards(page('hareruya.js',null));
const original={productId:'old',name:'Example',language:'EN',set:'TST',collectorNumber:'1',
 buy:{EN:100},sale:{EN:{NM:200,SP:150}},saleStock:{EN:{NM:0}},retailVerified:true,
 buyCapturedAt:'2020-01-01T00:00:00Z',saleCapturedAt:'2020-01-02T00:00:00Z'};
p.run('state.payload={meta:{},items:['+JSON.stringify(original)+']}');
const card=p.run('renderCard(state.payload.items[0])');
assert.equal(card.classList.contains('stale-card'),false);
assert.doesNotMatch(card.querySelector('.prices').innerHTML,/stale-price/);
assert.doesNotMatch(card.querySelector('.secondary-prices').innerHTML,/stale-price/);
const details=card.querySelector('.details').innerHTML;
assert.match(details,/回收原报价时间/);assert.match(details,/售价原报价时间/);
assert.match(details,/已记录回收报价/);assert.match(details,/已记录售价/);assert.match(details,/NM 暂无库存/);
assert(details.includes(p.run("timeLabel('2020-01-01T00:00:00Z')")));
assert(details.includes(p.run("timeLabel('2020-01-02T00:00:00Z')")));
assert.doesNotMatch(details,/24\s*小时|核价|过期/);
assert.deepEqual(JSON.parse(p.run('JSON.stringify(state.payload.items[0])')),original);
''')

    def test_failed_capture_unverified_sale_and_missing_time_remain_distinct(self):
        self.execute(r'''
const p=withCards(page('hareruya.js',null));
const base={productId:'failed',name:'Example',language:'EN',buy:{EN:100},sale:{EN:{NM:999}},
 buyCapturedAt:'2020-01-01T00:00:00Z',captureError:'HTTP 403',saleCaptureError:'HTTP 403',retailVerified:false};
p.run('state.payload={meta:{},items:['+JSON.stringify(base)+']}');
const card=p.run('renderCard(state.payload.items[0])'), details=card.querySelector('.details').innerHTML;
assert.match(details,/回收价采集失败/);assert.match(details,/保留上次报价/);
assert.match(details,/售价版本待核实/);assert.equal(p.run('salePrice(state.payload.items[0],"NM")'),null);
assert.doesNotMatch(card.querySelector('.prices').innerHTML,/¥999/);
assert.doesNotMatch(details,/24\s*小时|重新核价/);
const saleFailed=p.run('renderCard({...state.payload.items[0],retailVerified:true})');
assert.match(saleFailed.querySelector('.details').innerHTML,/售价采集失败，保留上次报价/);
assert.equal(p.run('timeLabel(null)'),'时间未提供');
const missing=p.run('renderCard({productId:"missing",language:"EN",buy:{}})');
assert.match(missing.querySelector('.details').innerHTML,/回收价未提供/);
assert.match(missing.querySelector('.details').innerHTML,/售价待补采/);
''')

    def test_metadata_and_cart_never_count_age_as_failure(self):
        self.execute(r'''
const p=page('hareruya.js',null);
p.run(`state.payload={meta:{generatedAt:'2020-01-01T00:00:00Z',items:3,verifiedRetailItems:0},items:[
 {productId:'old',name:'Old',language:'EN',buy:{EN:100},buyCapturedAt:'2020-01-01T00:00:00Z'},
 {productId:'failed',name:'Failed',language:'EN',buy:{EN:200},buyCapturedAt:'2020-01-02T00:00:00Z',captureError:'403'},
 {productId:'none',name:'None',language:'EN',buy:{}}
]};state.fullLoaded=true;renderCard=row=>row;state.cart=new Map(state.payload.items.slice(0,2).map(row=>[rowKey(row),snapshot(row)]));applyPayload();`);
assert.match(p.e('#metaLine').textContent,/已记录回收报价 2 条/);
assert.match(p.e('#metaLine').textContent,/回收价未提供 1 条/);
assert.match(p.e('#metaLine').textContent,/回收价采集异常 1 条/);
assert.doesNotMatch(p.e('#metaLine').textContent,/24\s*小时|核价|过期/);
assert.match(p.e('#cartSummary').textContent,/1 种回收价采集异常/);
assert.doesNotMatch(p.e('#cartSummary').textContent,/历史报价待核价/);
assert.match(p.e('#cartRows').innerHTML,/原报价时间/);
assert.match(p.e('#cartRows').innerHTML,/采集失败/);
assert.equal(p.run('state.cart.get("old|EN").buyCapturedAt'),'2020-01-01T00:00:00Z');
''')


if __name__ == '__main__':
    unittest.main()
