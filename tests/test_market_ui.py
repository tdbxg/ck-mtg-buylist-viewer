import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MarketUITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_fees_currency_discount_and_freshness(self):
        script = r"""
const assert=require('node:assert/strict');
const core=require('./market-core.js');
const now=Date.parse('2026-12-04T00:00:00Z');
const row={sale:{priceJpy:1000,store:'hareruya',capturedAt:'2026-12-03T23:00:00Z'},buy:{priceJpy:2000,store:'ck',capturedAt:'2026-12-03T23:00:00Z'},reasons:[]};
const meta={jpyCny:.05,fxSourceAt:'2026-12-03T00:00:00Z'};
const result=core.calculate(row,{ckPayout:70,feeCny:5,taxPercent:10},meta,now);
assert.equal(result.receive,1400);assert.equal(result.fees,200);assert.equal(result.net,200);
assert.equal(result.recent,true);
assert.equal(core.calculate({...row,buy:{...row.buy,store:'bigmagic'}},{ckPayout:70,feeCny:0,taxPercent:0},meta,now).net,1000);
assert.equal(core.calculate(row,{ckPayout:70,feeCny:0,taxPercent:0},meta,now+86400000).recent,false);
assert.equal(core.fresh('2099-01-01T00:00:00Z',24,now),false);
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
