import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CompleteSearchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_search_expansion_reuses_request_preserves_state_and_can_retry(self):
        script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('app.js','utf8');
for (const name of ['loadFullData', 'ensureCompleteSearch']) {
  vm.runInThisContext(source.match(new RegExp('function '+name+'\\([^]*?\\n\\}'))[0]);
}
global.fullDataPromise = null;
global.state = {fullDataLoaded:false, data:{cards:['quick']}};
global.els = {fullDataButton:{},fastModeNotice:{},searchInput:{value:'Chrome Mox'},
 printSearchInput:{value:''},setSelect:{value:'slz'},editionSelect:{value:''}};
for (const name of ['populateSets','populateEditions','populateRecentSets','readControls','updateMetaLine','render']) global[name]=()=>{};
global.applyReservedList=async()=>{};
global.showFullDataError=()=>{};
(async()=>{
 let resolve, calls=0;
 global.loadData=()=>{calls++;return new Promise(r=>{resolve=r})};
 ensureCompleteSearch(); ensureCompleteSearch();
 const pending=loadFullData();
 assert.equal(calls,1);
 assert.equal(els.fullDataButton.disabled,true);
 resolve({cards:['complete']});
 await pending;
 assert.equal(state.fullDataLoaded,true);
 assert.equal(els.setSelect.value,'slz');
 assert.deepEqual(state.data.cards,['complete']);
 ensureCompleteSearch(); assert.equal(calls,1);
 state.fullDataLoaded=false;
 global.loadData=async()=>{throw new Error('offline')};
 await assert.rejects(loadFullData());
 assert.equal(els.fullDataButton.disabled,false);
 assert.deepEqual(state.data.cards,['complete']);
 global.loadData=async()=>({cards:['retried']});
 await loadFullData();
 assert.deepEqual(state.data.cards,['retried']);
 // Stable snapshot URLs permit HTTP/parsed cache reuse; a failed network
 // refresh must label retained data instead of claiming a fresh quote.
 vm.runInThisContext(source.match(/async function loadData\([^]*?\n\}/)[0]);
 els.metaLine={};
 global.expandPackedData=d=>d;
 let url;
 global.JapanCache={load:async u=>{url=u;return {cards:[],meta:{}}},read:async()=>null};
 await loadData(true); assert.equal(url,'./data.json.gz');
 assert.equal(state.cachedSnapshot,false);
 JapanCache.load=async()=>{throw new Error('offline')};
 JapanCache.read=async()=>({cards:[],meta:{generatedAt:'original'}});
 assert.equal((await loadData(true)).meta.generatedAt,'original');
 assert.equal(state.cachedSnapshot,true);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
