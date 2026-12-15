import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CKAutoRefreshTests(unittest.TestCase):
    def node(self, script):
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_new_published_batch_is_applied_once(self):
        script = r"""
const assert = require('node:assert/strict');
const {create} = require('./ck-auto-refresh.js');
let current = {data:{meta:{generatedAt:'2026-12-15T01:49:02Z'}}, full:false};
let loads = 0, applied = 0;
const refresh = create({
  current:()=>current, visible:()=>true, busy:()=>false,
  readVersion:async()=>({generatedAt:'2026-12-15T02:49:02Z'}),
  load:async (version,full)=>{ loads++; assert.equal(full,false); return {meta:version}; },
  apply:async snapshot=>{ applied++; current={data:snapshot,full:false}; },
});
(async()=>{
  assert.equal((await refresh.check()).status,'updated');
  assert.equal(current.data.meta.generatedAt,'2026-12-15T02:49:02Z');
  assert.equal((await refresh.check()).status,'current');
  assert.equal(loads,1); assert.equal(applied,1);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        self.node(script)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_concurrent_refresh_cannot_replace_a_newer_full_view(self):
        self.node(r"""
const assert=require('node:assert/strict'), {create}=require('./ck-auto-refresh.js');
let current={data:{meta:{generatedAt:'2026-12-15T01:00:00Z'}},full:false};
let release, loads=0, applied=0;
const refresh=create({current:()=>current,visible:()=>true,busy:()=>false,
  readVersion:async()=>({generatedAt:'2026-12-15T02:00:00Z'}),
  load:async version=>{loads++;return new Promise(resolve=>release=()=>resolve({meta:version}));},
  apply:()=>{applied++;}});
(async()=>{
  const first=refresh.check(), second=refresh.check();assert.equal(first,second);
  await new Promise(resolve=>setImmediate(resolve));assert.equal(loads,1);
  current={data:{meta:{generatedAt:'2026-12-15T02:00:00Z'}},full:true};
  release();assert.equal((await first).status,'changed');assert.equal(applied,0);
  assert.equal(current.full,true);
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_offline_hidden_or_older_batches_never_replace_current_data(self):
        self.node(r"""
const assert=require('node:assert/strict'), {create}=require('./ck-auto-refresh.js');
const data={meta:{generatedAt:'2026-12-15T02:00:00Z'}};
let visible=false, version='2026-12-15T01:00:00Z', fail=false, loads=0, errors=0, applied=0;
const refresh=create({current:()=>({data,full:true}),visible:()=>visible,busy:()=>false,
  readVersion:async()=>{if(fail)throw Error('offline');return {generatedAt:version}},
  load:async v=>{loads++;return {meta:v}},apply:()=>{applied++},onError:()=>{errors++}});
(async()=>{
  assert.equal((await refresh.check()).status,'hidden');
  visible=true;assert.equal((await refresh.check()).status,'current');
  version='invalid';assert.equal((await refresh.check()).status,'invalid');
  fail=true;assert.equal((await refresh.check()).status,'error');
  assert.equal(errors,1);assert.equal(loads,0);assert.equal(applied,0);
  assert.equal(data.meta.generatedAt,'2026-12-15T02:00:00Z');
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_background_snapshot_download_can_be_cancelled(self):
        self.node(r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
global.window=global;global.location={href:'https://example.test/index.html',origin:'https://example.test'};
vm.runInThisContext(fs.readFileSync('japan-cache.js','utf8'));
const controller=new AbortController();let suppliedSignal;
global.fetch=async (url,options)=>{suppliedSignal=options.signal;return new Response('{"cards":[],"meta":{}}')};
(async()=>{
 await JapanCache.load('./data.json',value=>Array.isArray(value.cards),{signal:controller.signal});
 assert.equal(suppliedSignal,controller.signal);
 const delayed=new AbortController();
 global.fetch=(url,options)=>new Promise((resolve,reject)=>{
   options.signal.addEventListener('abort',()=>reject(Error('aborted')),{once:true});
 });
 const pending=JapanCache.load('./data.json',()=>true,{signal:delayed.signal});
 await new Promise(resolve=>setImmediate(resolve));delayed.abort();
 await assert.rejects(pending,/aborted/);
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_cached_snapshot_is_revalidated_when_network_returns(self):
        self.node(r"""
const assert=require('node:assert/strict'), {create}=require('./ck-auto-refresh.js');
let current={data:{meta:{generatedAt:'2026-12-15T02:00:00Z'}},full:false,cached:true};
let loads=0;
const refresh=create({current:()=>current,visible:()=>true,busy:()=>false,
 readVersion:async()=>({generatedAt:'2026-12-15T02:00:00Z'}),
 load:async v=>{loads++;return {meta:v}},apply:data=>{current={data,full:false,cached:false}}});
(async()=>{
 assert.equal((await refresh.check()).status,'updated');
 assert.equal(current.cached,false);assert.equal(loads,1);
 assert.equal((await refresh.check()).status,'current');assert.equal(loads,1);
})().catch(error=>{console.error(error);process.exitCode=1});
""")


if __name__ == '__main__':
    unittest.main()
