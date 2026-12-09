from datetime import datetime, timezone
from pathlib import Path
import sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from cardrush_health import source_health
class HealthTests(unittest.TestCase):
 def test_old_capture_never_reports_ok(self):
  s=source_health({'collectedAt':'2026-12-03T15:07:58Z'}, {}, datetime(2026,12,9,tzinfo=timezone.utc))
  self.assertEqual(s['status'],'retained'); self.assertEqual(s['currentSourceStatus'],'stale')
 def test_denial_preserves_original_capture(self):
  s=source_health({'collectedAt':'2026-12-03T15:07:58Z'}, {'status':'blocked','httpStatus':403,'checkedAt':'2026-12-09T04:00:00Z'}, datetime(2026,12,9,tzinfo=timezone.utc))
  self.assertEqual(s['currentSourceStatus'],'blocked'); self.assertFalse(s['refreshAllowed']);self.assertEqual(s['capturedAt'],'2026-12-03T15:07:58Z')
 def test_recent_capture_with_later_failure_is_retained(self):
  s=source_health({'collectedAt':'2026-12-09T00:00:00Z'}, {'status':'failed','checkedAt':'2026-12-09T01:00:00Z'}, datetime(2026,12,9,2,tzinfo=timezone.utc))
  self.assertEqual(s['status'],'retained')
 def test_old_failure_does_not_override_new_success(self):
  s=source_health({'collectedAt':'2026-12-09T00:00:00Z'}, {'status':'blocked','checkedAt':'2026-12-08T01:00:00Z'}, datetime(2026,12,9,2,tzinfo=timezone.utc))
  self.assertEqual(s['status'],'ok')
 def test_persistent_denial_never_retries_capture(self):
  import tempfile,json
  from unittest.mock import patch
  import collect_cardrush_buylist as c
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'cardrush_buylist_status.json').write_text(json.dumps({'status':'blocked','httpStatus':403}))
   with patch.object(c,'ROOT',root),patch.object(c,'capture') as capture:
    self.assertEqual(c.main(),1);capture.assert_not_called()
