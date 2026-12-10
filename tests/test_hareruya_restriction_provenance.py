import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import refresh_hareruya as refresh

PAGE = '''<h2 class="goods_name_">【Foil】《甲/Example Card》[10ED] 白R</h2>
<div id="priceTable-EN"><div class="row"><strong>NM</strong><div>￥700</div></div></div>'''
OLD_AT = '2026-01-01T00:00:00Z'


class RestrictionProvenanceTests(unittest.TestCase):
    def rows(self):
        return [{'productId': str(i), 'language': 'EN', 'buy': {'EN': 100},
                 'buyCapturedAt': OLD_AT, 'lastAttemptAt': OLD_AT,
                 'sale': {'EN': {'NM': 999}}, 'saleStock': {'EN': {'NM': 4}},
                 'saleCapturedAt': OLD_AT, 'saleCaptureAttemptedAt': OLD_AT,
                 'saleCaptureHttpStatus': 403,
                 'saleCaptureError': 'HTTPError: HTTP Error 403: Forbidden'} for i in (1, 2)]

    def run_refresh(self, retail_limit, fetch, access=None):
        previous = {'meta': {'generatedAt': OLD_AT, 'versionValidation': access or {}}, 'items': self.rows()}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'capture.json'
            with patch.object(refresh.legacy, 'load_previous', return_value=previous), \
                 patch.object(refresh.legacy, 'OUTPUT', out), patch.object(refresh, 'record_refresh'), \
                 patch.object(refresh.legacy, 'fetch', side_effect=fetch) as request, \
                 contextlib.redirect_stdout(io.StringIO()):
                refresh.refresh(detail_limit=2, workers=1, retail_limit=retail_limit, listings=False, catalog_pages=0)
            return previous, json.loads(out.read_text()), request.call_args_list

    def test_purchase_only_old_retail_403_does_not_create_new_restriction(self):
        old, new, calls = self.run_refresh(0, lambda url: PAGE)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all('/purchase/detail/' in c.args[0] for c in calls))
        self.assertEqual(new['meta']['detailRefreshed'], 2)
        self.assertEqual(new['meta']['status'], 'ok')
        self.assertNotIn('sourceBlockedUntil', new['meta']['versionValidation'])
        self.assertNotIn('retailBlockedUntil', new['meta']['versionValidation'])
        for before, after in zip(old['items'], new['items']):
            for field in ('sale', 'saleStock', 'saleCapturedAt', 'saleCaptureError', 'saleCaptureAttemptedAt', 'saleCaptureHttpStatus'):
                self.assertEqual(before[field], after[field])
            self.assertEqual(after['buy']['EN'], 700)

    def test_real_retail_restrictions_stop_new_requests_and_preserve_old_sale(self):
        for code in (401, 403, 429, 451):
            with self.subTest(code=code):
                def fetch(url):
                    if '/products/detail/' in url:
                        raise HTTPError(url, code, 'Access restricted', {}, io.BytesIO(b'restricted'))
                    return PAGE
                old, new, calls = self.run_refresh(2, fetch)
                self.assertEqual(len(calls), 2)
                self.assertEqual(new['meta']['status'], 'blocked')
                self.assertEqual(new['meta']['detailRefreshed'], 1)
                self.assertTrue(new['meta']['versionValidation']['sourceBlockedUntil'])
                self.assertTrue(new['meta']['versionValidation']['retailBlockedUntil'])
                first = new['items'][0]
                self.assertEqual(first['saleCaptureHttpStatus'], code)
                self.assertEqual(first['saleCaptureAttemptedAt'], new['meta']['lastAttemptAt'])
                for field in ('sale', 'saleStock', 'saleCapturedAt'):
                    self.assertEqual(first[field], old['items'][0][field])
                self.assertEqual(new['items'][1], old['items'][1])

    def test_existing_restriction_remains_in_force_without_network(self):
        until = '2099-01-01T00:00:00Z'
        old, new, calls = self.run_refresh(0, lambda url: self.fail('cooldown must not request'),
                                        {'sourceBlockedUntil': until})
        self.assertEqual(calls, [])
        self.assertEqual(new['meta']['versionValidation']['sourceBlockedUntil'], until)
        self.assertEqual(new['items'], old['items'])

    def test_non_http_error_containing_403_is_not_a_restriction(self):
        def fetch(url):
            if '/products/detail/' in url:
                raise ValueError('product 403 missing a retail table')
            return PAGE
        _, new, calls = self.run_refresh(2, fetch)
        self.assertEqual(len(calls), 4)
        self.assertNotEqual(new['meta']['status'], 'blocked')
        self.assertNotIn('sourceBlockedUntil', new['meta']['versionValidation'])
        self.assertTrue(all(r['saleCaptureHttpStatus'] is None for r in new['items']))


if __name__ == '__main__':
    unittest.main()
