import tempfile,unittest,json,gzip,hashlib
from pathlib import Path
from test_bigweb import bigweb,product,page
class ReconciliationTests(unittest.TestCase):
 def test_filtered_repair_retains_root_plan_and_original_quote_time(self):
  with tempfile.TemporaryDirectory() as tmp:
   c=bigweb.CoverageCollector(tmp);self.addCleanup(c.close);c.snapshot_id=c.choose_coverage(False)
   original=page([product(1),product(2)],1);c.save_coverage_page('mixed',1,original,'2026-12-09T01:00:00Z')
   before=dict(c.coverage_category('mixed'));url=bigweb.page_url('card',1,{'cardsets':[10]})
   repair=page([product(1),product(3)],1);c.save_coverage_page('mixed',1,repair,'2026-12-09T02:00:00Z','reconcile:test',url)
   c.save_coverage_page('mixed',1,repair,'2026-12-09T02:00:00Z','reconcile:test',url)
   self.assertEqual(dict(c.coverage_category('mixed')),before)
   r=c.db.execute('select * from coverage_pages where purpose=?',('reconcile:test',)).fetchone();self.assertEqual(r['url'],url);self.assertEqual(hashlib.sha256(gzip.decompress(r['body_gzip'])).hexdigest(),r['sha256'])
   r=c.db.execute('select * from coverage_products where product_id=?',('1',)).fetchone();self.assertEqual(json.loads(r['normalized_json'])['capturedAt'],'2026-12-09T01:00:00Z');self.assertEqual(r['duplicate_count'],0)
   self.assertEqual(c.db.execute('select count(*) from coverage_products').fetchone()[0],3)
 def test_changed_price_is_quarantined_not_overwritten(self):
  with tempfile.TemporaryDirectory() as tmp:
   c=bigweb.CoverageCollector(tmp);self.addCleanup(c.close);c.snapshot_id=c.choose_coverage(False)
   c.save_coverage_page('mixed',1,page([product(1)],1),'2026-12-09T01:00:00Z')
   c.save_coverage_page('mixed',1,page([product(1,price=2000)],1),'2026-12-09T02:00:00Z','reconcile:test',bigweb.coverage_url('mixed',1))
   r=c.db.execute('select * from coverage_products').fetchone();self.assertEqual(r['conflicted'],1);self.assertEqual(json.loads(r['normalized_json'])['buyJpy'],1000)
 def test_newly_advertised_tail_is_added_to_existing_page_plan(self):
  with tempfile.TemporaryDirectory() as tmp:
   c=bigweb.CoverageCollector(tmp);self.addCleanup(c.close);c.snapshot_id=c.choose_coverage(False)
   c.save_coverage_page('mixed',1,page([product(1),product(2)],1),'2026-12-09T01:00:00Z')
   c.save_coverage_page('mixed',1,page([product(1),product(2),product(3)],1),'2026-12-09T02:00:00Z','recheck')
   self.assertEqual(c.coverage_category('mixed')['planned_pages'],2)
 def test_growth_at_final_recheck_keeps_same_scan_pending(self):
  from test_bigweb import PartitionAPI
  api=PartitionAPI();calls=0
  def changed(query,raw):
   nonlocal calls
   if query['is_box']==['0'] and query['page']==['1']:
    calls+=1
    if calls==2:
     api.rows += [product(101),product(102)]
     return page(api.rows,1)
   return raw
  api.hook=changed
  with tempfile.TemporaryDirectory() as tmp:
   c=bigweb.CoverageCollector(tmp,fetch=api,min_interval=0,max_pages=100,sleep=lambda _:None);self.addCleanup(c.close)
   r=c.run();self.assertFalse(r['scanFinished']);self.assertEqual(c.coverage_category('mixed')['planned_pages'],4)
   sid=r['snapshotId'];r=c.run();self.assertEqual(r['snapshotId'],sid);self.assertTrue(r['scanFinished'])
   self.assertIn(('card',4),[('sealed' if 'is_box=1' in u else 'card',int(__import__('urllib.parse',fromlist=['parse_qs']).parse_qs(__import__('urllib.parse',fromlist=['urlparse']).urlparse(u).query)['page'][0])) for u in api.calls if 'products?' in u])
