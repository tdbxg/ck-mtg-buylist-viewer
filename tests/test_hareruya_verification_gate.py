import copy
from datetime import datetime, timezone
import gzip
import json
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch
from threading import Event
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from verify_hareruya_versions import protected_capture, priority_rows, verify

AT = '2026-12-10T10:00:00+00:00'


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(AT).astimezone(tz or timezone.utc)


class VerificationGateTests(unittest.TestCase):
    def row(self, pid, title=None, **extra):
        return {'productId': str(pid), 'language': 'EN', 'name': 'Unparsed source title',
                'set': 'SLX', 'variation': title, 'buy': {'EN': 1000}, 'source': 'priorityProbe', **extra}

    def metadata(self):
        return {'cards': [{'name': 'Example', 'scryfallSet': 'slx',
                           'conditions': {'nm_price': 5, 'nm_qty': 1}}]}

    def test_unquoted_missing_titles_get_at_most_one_quarter_without_starving_normal_rows(self):
        normal = [self.row(i, '【EN】(1)《甲/Example》[SLX]', name='Example', collectorNumber='1') for i in range(10)]
        repairs = [self.row(i + 100) for i in range(20)]
        source = copy.deepcopy(normal + repairs)
        selected = priority_rows(source, self.metadata(), {'rates': {'JPY': 100}}, AT, 8)
        self.assertEqual(len(selected), 8)
        self.assertEqual(sum(not r.get('variation') for r in selected), 2)
        self.assertEqual(sum(bool(r.get('variation')) for r in selected), 6)
        self.assertEqual(source, normal + repairs)
        self.assertEqual(len(priority_rows(normal, self.metadata(), {'rates': {'JPY': 100}}, AT, 8)), 8)
        self.assertEqual(priority_rows(repairs, {}, {}, AT, 3), [])

    def test_unquoted_repairs_preserve_english_scope_attempt_rotation_and_complete_title_rules(self):
        recent = self.row(1, lastIdentityAttemptAt='2026-12-10T09:00:00+00:00', buy={'EN': 100000})
        never = self.row(2)
        old = self.row(3, lastIdentityAttemptAt='2026-12-08T09:00:00+00:00')
        complete = self.row(4, '【EN】(1)《甲/Other》[SLX]')
        japanese = self.row(5, language='JP')
        selected = priority_rows([recent, complete, japanese, old, never], {}, {}, AT, 8)
        self.assertEqual([r['productId'] for r in selected], ['2', '3'])
        self.assertNotIn(complete, selected)
        self.assertNotIn(japanese, selected)

    @patch('verify_hareruya_versions.datetime', FrozenDateTime)
    @patch('verify_hareruya_versions.time.sleep')
    def test_missing_title_waits_for_source_cooldown_then_can_enter_bounded_detail_verification(self, sleep):
        row = self.row(17)
        previous = {'meta': {'generatedAt': AT, 'versionValidation': {'sourceBlockedUntil': '2026-12-10T11:00:00+00:00'}},
                    'items': [row]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with gzip.open(root / 'data.json.gz', 'wt') as stream:
                json.dump({'cards': []}, stream)
            (root / 'hareruya_ck_fx.json').write_text(json.dumps({'rates': {'JPY': 100}}))
            with patch('verify_hareruya_versions.legacy.ROOT', root), \
                 patch('verify_hareruya_versions.legacy.OUTPUT', root / 'prices.json'), \
                 patch('verify_hareruya_versions.legacy.load_previous', return_value=previous), \
                 patch('verify_hareruya_versions.record_refresh'), \
                 patch('verify_hareruya_versions.capture_detail', side_effect=lambda r, *args: dict(r)) as capture:
                self.assertEqual(verify(limit=4, workers=1), 0)
                capture.assert_not_called()
                self.assertFalse((root / 'prices.json').exists())
                previous['meta']['versionValidation']['sourceBlockedUntil'] = '2026-12-10T09:59:59+00:00'
                self.assertEqual(verify(limit=4, workers=1), 0)
                self.assertEqual(capture.call_count, 1)
                self.assertEqual(capture.call_args.args[0]['productId'], '17')
                output = json.loads((root / 'prices.json').read_text())
                self.assertEqual(output['items'][0]['buy'], row['buy'])
                self.assertIsNone(output['items'][0]['variation'])
                self.assertEqual(output['items'][0]['lastIdentityAttemptAt'], AT)
    @patch("verify_hareruya_versions.time.sleep")
    def test_purchase_access_denial_stops_queued_requests(self, sleep):
        retail, source = Event(), Event()
        denied = HTTPError("https://www.hareruyamtg.com/",403,"Forbidden",{},None)
        with patch("verify_hareruya_versions.capture_detail",side_effect=denied) as request:
            with self.assertRaises(HTTPError):
                protected_capture({},"2026-11-15T12:00:00Z",retail,source)
            self.assertIsNone(protected_capture({},"2026-11-15T12:00:00Z",retail,source))
        self.assertTrue(source.is_set())
        self.assertEqual(request.call_count,1)
        denied.close()

    @patch("verify_hareruya_versions.time.sleep")
    def test_sale_access_denial_stops_sale_requests_not_valid_buy_capture(self,sleep):
        retail, source = Event(), Event()
        with patch("verify_hareruya_versions.capture_detail",return_value={"saleCaptureError":"HTTPError: HTTP Error 403: Forbidden"}) as request:
            protected_capture({},"2026-11-15T12:00:00Z",retail,source)
            protected_capture({},"2026-11-15T12:00:00Z",retail,source)
        self.assertTrue(retail.is_set())
        self.assertFalse(source.is_set())
        self.assertFalse(request.call_args.args[2])


if __name__=="__main__":
    unittest.main()
