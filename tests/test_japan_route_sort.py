import shutil
import subprocess
import unittest
from pathlib import Path

from test_market_filters import BROWSER_HARNESS
from test_ck_hareruya_near95_ui import SIDE

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node required")
class JapanRouteSort(unittest.TestCase):
    def test_sort_before_pagination_and_filter_by_quote_channel(self):
        harness = BROWSER_HARNESS.replace('const context={document,', 'const context={window:{},document,')
        script = harness + SIDE + r"""
(async()=>{
 const app=makeApp('opportunities');
 const set=(id,value)=>{app.nodes[id].value=value;app.nodes[id].events.change()};
 const rows=Array.from({length:65},(_,i)=>{
   const r=route(500-i,100+i/1000);
   r.name='row'+i;
   r.buy.store=['bigweb_online','bigmagic','hareruya','dorasuta','dorasuta_otaroad_mtg'][i%5];
   return r;
 });
 app.setData(rows);
 app.click({page:'next'});
 set('sort','saleDesc');
 assert.equal(app.getState().page,1);
 const csvRows=async()=> (await app.csv()).trim().split('\r\n').slice(1);
 const saleRows=await csvRows();
 assert.equal(saleRows.length,65);
 assert.match(saleRows[0],/^"row64",/);
 assert.match(saleRows[64],/^"row0",/);
 set('sort','buyDesc');
 assert.match((await csvRows())[0],/^"row0",/);
 set('buyer','jp-store');
 assert.equal((await csvRows()).length,39);
 assert.doesNotMatch(await app.csv(),/bigweb_online|BIGWEB/);
 set('buyer','jp-mail');
 assert.equal((await csvRows()).length,39);
 assert.doesNotMatch(await app.csv(),/BIGMAGIC|dorasuta_otaroad/);
 set('buyer','bigmagic');
 assert.equal((await csvRows()).length,13);
 assert.equal(rows[0].name,'row0');
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(["node", "-e", script], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
