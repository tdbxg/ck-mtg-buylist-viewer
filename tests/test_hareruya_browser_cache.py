import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class BrowserCacheTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_cache_disabled_gzip_and_live_freshness(self):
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
  assert.deepEqual(await JapanCache.load('./prices.json.gz'),data);
  assert.deepEqual(calls,[['./prices.json.gz',{cache:'no-cache'}]]);
  await assert.rejects(JapanCache.load('https://other.invalid/private.json'));
  global.fetch = async () => new Response('<html>error</html>');
  await assert.rejects(JapanCache.load('./prices.json'));
  global.fetch = async () => new Response('{}');
  await assert.rejects(JapanCache.load('./prices.json', d => Array.isArray(d.items)));
  const source = fs.readFileSync('hareruya.js','utf8');
  vm.runInThisContext(source.match(/function isFresh\(row\) \{[\s\S]*?\n\}/)[0]);
  const row = {language:'EN',buy:{EN:0},buyCapturedAt:new Date().toISOString()};
  assert.equal(isFresh(row),true);
  assert.equal(isFresh({...row,buy:{}}),false);
  assert.equal(isFresh({...row,captureError:'failed'}),false);
  assert.equal(isFresh({...row,buyCapturedAt:'2099-01-01T00:00:00Z'}),false);
  assert.equal(isFresh({...row,buyCapturedAt:'2020-01-01T00:00:00Z'}),false);
  global.state={payload:{meta:{freshItems:999},items:[{...row,buyCapturedAt:'2020-01-01T00:00:00Z'}]}};
  vm.runInThisContext(source.match(/function quoteCounts\(\) \{[\s\S]*?\n\}/)[0]);
  assert.deepEqual(quoteCounts(),{fresh:0,stale:1});
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run([shutil.which("node"), "-e", script],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
