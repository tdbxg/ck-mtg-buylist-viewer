import contextlib
from datetime import datetime, timezone
import gzip
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import collect_cardrush_buylist as capture

class CardrushRefreshTests(unittest.TestCase):
    def test_age_uses_collected_time_even_after_checkout_resets_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'raw.json.gz'
            now=datetime(2026,12,3,tzinfo=timezone.utc)
            for at,expected in [('2026-11-26T00:00:00Z',True),('2026-12-02T23:00:00Z',False),('2099-01-01T00:00:00Z',True),('2026-12-02T23:00:00',True)]:
                p.write_bytes(gzip.compress(json.dumps({'meta':{'collectedAt':at},'items':[{'id':1}]}).encode()))
                os.utime(p,None)
                self.assertEqual(capture.needs_refresh(p,now),expected)
            p.write_bytes(b'broken')
            self.assertTrue(capture.needs_refresh(p,now))
    def scenario(self,pages,checkpoint=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); out=root/'raw.gz'; ck=root/'checkpoint.json'
            out.write_bytes(b'last-good')
            if checkpoint:ck.write_text(json.dumps(checkpoint))
            with patch.object(capture,'ROOT',root),patch.object(capture,'OUTPUT_RAW',out),patch.object(capture,'CHECKPOINT',ck),patch.object(capture,'fetch_page',side_effect=pages) as fetch,patch.object(capture.time,'sleep'),contextlib.redirect_stdout(io.StringIO()):
                try:result=capture.main()
                except ValueError:
                    self.assertEqual(out.read_bytes(),b'last-good')
                    return None,fetch.call_count
            return json.loads(gzip.decompress(out.read_bytes())),fetch.call_count
    def test_old_checkpoint_cannot_relabel_old_prices_as_new(self):
        data,calls=self.scenario([([{'id':1}],2,'12/03 12:00'),([{'id':2}],2,'12/03 12:00')],{'next_page':3,'last_page':2,'updated_at':'11/26 12:00','seen':{'99':{'id':99}}})
        self.assertEqual({r['id'] for r in data['items']},{1,2})
        self.assertEqual(calls,2)
    def test_empty_first_page_does_not_replace_previous_prices(self):
        data,calls=self.scenario([([],0,'')]);self.assertIsNone(data);self.assertEqual(calls,1)
    def test_pages_from_different_snapshots_are_not_combined(self):
        data,_=self.scenario([([{'id':1}],2,'12/03 12:00'),([{'id':2}],2,'12/03 12:10')]);self.assertIsNone(data)
    def test_access_restriction_is_not_retried(self):
        denied=HTTPError('https://cardrush.media/',403,'Forbidden',{},None)
        with patch.object(capture,'fetch_html',side_effect=denied) as fetch,patch.object(capture.time,'sleep'):
            with self.assertRaises(HTTPError):capture.fetch_page(1)
            self.assertEqual(fetch.call_count,1)
        denied.close()
