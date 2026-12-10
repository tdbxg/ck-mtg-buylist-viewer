import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class BrowserCacheTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_cache_disabled_gzip_and_recorded_quotes_keep_original_times(self):
        script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const zlib = require('node:zlib');
global.window = global;
global.location = {href:'http://localhost/hareruya.html', origin:'http://localhost'};
vm.runInThisContext(fs.readFileSync('japan-cache.js','utf8'));
(async () => {
  const data = {meta:{generatedAt:'2026-12-01T00:00:00Z'},items:[]};
  let calls = [];
  global.fetch = async (url, options) => {
    calls.push([url,options]);
    return new Response(zlib.gzipSync(JSON.stringify(data)));
  };
  // Restricted storage must not prevent online loading.
  assert.equal(await JapanCache.read('./prices.json.gz'),null);
  await JapanCache.pruneShards(['./japan-data/store-card-0000000000000001.json.gz']);
  assert.deepEqual(await JapanCache.load('./prices.json.gz'),data);
  assert.deepEqual(calls,[['./prices.json.gz',{cache:'no-cache'}]]);
  await assert.rejects(JapanCache.load('https://other.invalid/private.json'));
  global.fetch = async () => new Response('<html>error</html>');
  await assert.rejects(JapanCache.load('./prices.json'));
  global.fetch = async () => new Response('{}');
  await assert.rejects(JapanCache.load('./prices.json', d => Array.isArray(d.items)));
  const source = fs.readFileSync('hareruya.js','utf8');
  vm.runInThisContext(source.match(/function hasRecordedBuy\(row\) \{[\s\S]*?\n\}/)[0]);
  const row = {language:'EN',buy:{EN:0},buyCapturedAt:new Date().toISOString()};
  assert.equal(hasRecordedBuy(row),true);
  assert.equal(hasRecordedBuy({...row,buy:{}}),false);
  assert.equal(hasRecordedBuy({...row,captureError:'failed'}),true);
  assert.equal(hasRecordedBuy({...row,buyCapturedAt:'2099-01-01T00:00:00Z'}),true);
  assert.equal(hasRecordedBuy({...row,buyCapturedAt:'2020-01-01T00:00:00Z'}),true);
  global.state={payload:{meta:{freshItems:999},items:[{...row,buyCapturedAt:'2020-01-01T00:00:00Z'}]}};
  vm.runInThisContext(source.match(/function quoteCounts\(\) \{[\s\S]*?\n\}/)[0]);
  assert.deepEqual(quoteCounts(),{recorded:1,missing:0,failed:0});
  assert.equal(state.payload.items[0].buyCapturedAt,'2020-01-01T00:00:00Z');
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run([shutil.which("node"), "-e", script],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_shard_pruning_retains_two_manifests_and_never_deletes_other_feeds(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const base='https://example.test/viewer/';
const a=base+'japan-data/store_a-card-0000000000000001.json.gz';
const b=base+'japan-data/store_b-sealed-0000000000000002.json.gz';
const c=base+'japan-data/store_a-card-0000000000000003.json.gz';
const protectedKeys=[base+'japan-market.json.gz',base+'japan-market-manifest.json',base+'japan-opportunities.json.gz',base+'watch/catalog.json.gz',base+'data.json.gz',base+'japan-data/private.json.gz',base+'japan-data/store-card-nohash.json.gz','https://other.test/viewer/japan-data/store-card-0000000000000001.json.gz','https://example.test/other/japan-data/store-card-0000000000000001.json.gz'];
const records=new Map(protectedKeys.map(key=>[key,{data:{keep:true}}]));
let blocked=false,deletes=[];
const database={transaction(){
 if(blocked)throw Error('storage restricted');
 const tx={abort(){tx.onabort?.();}};
 tx.objectStore=()=>({
  get(key){const request={};queueMicrotask(()=>{request.result=records.get(key);request.onsuccess?.();});return request;},
  put(value,key){records.set(key,value);return {};},
  delete(key){deletes.push(key);records.delete(key);return {};},
  openKeyCursor(){
   const keys=[...records.keys()],request={};let index=0;
   const advance=()=>queueMicrotask(()=>{
    request.result=index<keys.length?{key:keys[index],continue(){index++;advance();}}:null;
    request.onsuccess?.();
   });advance();return request;
  }
 });
 setImmediate(()=>tx.oncomplete?.());return tx;
}};
const indexedDB={open(){const request={};queueMicrotask(()=>{request.result=database;request.onsuccess?.();});return request;}};
function cache(){
 const context={URL,location:{href:base+'cardrush.html',origin:'https://example.test'},indexedDB};context.window=context;
 vm.runInNewContext(fs.readFileSync('japan-cache.js','utf8'),context);return context.JapanCache;
}
(async()=>{
 let api=cache();records.set(a,{data:{items:[]}});records.set(c,{data:{old:true}});
 await api.pruneShards(['./japan-data/store_a-card-0000000000000001.json.gz']);
 assert(records.has(a));assert(!records.has(c));
 records.set(b,{data:{items:[]}});
 await api.pruneShards([b]);assert(records.has(a));assert(records.has(b));
 // Reloading the same manifest or reopening the page must not evict its predecessor.
 api=cache();await api.pruneShards([b]);assert(records.has(a));
 records.set(c,{data:{items:[]}});
 await api.pruneShards([c]);assert(!records.has(a));assert(records.has(b));assert(records.has(c));
 const before=[...records.keys()];
 await api.pruneShards(['https://other.test/viewer/japan-data/store-card-0000000000000001.json.gz']);
 await api.pruneShards(['./watch/catalog.json.gz']);
 await api.pruneShards(['./japan-data/../data.json.gz']);
 assert.deepEqual([...records.keys()],before,'malformed scope must not delete or advance cache generations');
 blocked=true;await api.pruneShards([a]);assert.deepEqual([...records.keys()],before);
 for(const key of protectedKeys)assert(records.has(key),key+' must be retained');
 assert.deepEqual(deletes,[c,a]);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run([shutil.which("node"), "-e", script],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
