"""Only complete official, query-bound empty listings may explain HTTP404."""
import copy
import gzip
import hashlib
import io
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hareruya_catalog_rotation as rotation

AT = '2026-12-10T08:00:00Z'
FIXTURES = Path(__file__).parent / 'fixtures'


class EmptyCatalogTests(unittest.TestCase):
    def fixture(self, series='248'):
        return gzip.decompress((FIXTURES / f'hareruya_empty_{series}_jp.html.gz').read_bytes()).decode()

    def run_response(self, body, series='248', code=404, part=None, headers=None, response_url=None):
        partition = {'id': series, 'name': 'ザ・リスト' if series == '248' else 'Commander Collection: Green',
                     'language': 'JP', 'nextPage': 1, 'completedAt': '2026-12-01T00:00:00Z', 'completedPasses': 7}
        partition.update(part or {})
        state = {'partitions': [partition], 'cursor': 0, 'activeLanguages': ['JP']}
        raw = body.encode() if isinstance(body, str) else body
        url = rotation.partition_url(partition, partition['nextPage'])
        error = HTTPError(response_url or url, code, 'fixture response', headers or {
            'Content-Type': 'text/html; charset=UTF-8', 'Content-Length': str(len(raw))}, io.BytesIO(raw))
        with patch.object(rotation, 'fetch', side_effect=error), patch.object(rotation.time, 'sleep'):
            rows, saved, report = rotation.capture(state, 1, AT)
        return rows, saved['partitions'][0], report

    def test_real_empty_404_binds_complete_official_response_and_records_proof(self):
        for series in ('248', '253'):
            with self.subTest(series=series):
                body = self.fixture(series)
                rows, part, report = self.run_response(body, series)
                self.assertEqual(rows, [])
                self.assertEqual(report['failures'], [])
                self.assertEqual(report['pagesCompleted'], 1)
                self.assertEqual(part['completedPasses'], 8)
                self.assertEqual(part['lastVerifiedPass']['uniqueItems'], 0)
                receipt = part['lastVerifiedPass']['pages']['1']
                self.assertEqual(receipt['httpStatus'], 404)
                self.assertEqual(receipt['bodySha256'], hashlib.sha256(body.encode()).hexdigest())
                self.assertEqual(receipt['emptyResultEvidence']['seriesId'], series)
                self.assertEqual(receipt['emptyResultEvidence']['language'], 'JP')
                self.assertEqual(receipt['emptyResultEvidence']['reportedTotal'], 0)
                self.assertTrue(receipt['emptyResultEvidence']['completeResponse'])

    def test_404_without_independent_matching_empty_evidence_remains_unresolved(self):
        original = self.fixture()
        cases = {
            'wrong_series': original.replace('value="248" selected', 'value="253" selected'),
            'wrong_language': original.replace('id="front_product_search_language_0" value="1" checked', 'id="front_product_search_language_0" value="2" checked'),
            'wrong_title': original.replace('ザ・リスト/JPの買取価格', 'ザ・リスト/ENの買取価格'),
            'missing_count': original.replace('class="count_number"', 'class="missing_count"'),
            'nonzero_count': original.replace('class="count_number">0</p>', 'class="count_number">1</p>'),
            'unexpected_product': original.replace('</body>', '<li class="itemList">unparsed product</li></body>'),
            'missing_empty_message': original.replace('お探しのカードは見つかりませんでした。', 'Loading results'),
            'wrong_purchase_mode': original.replace('purchaseFlg=1', 'purchaseFlg=0'),
            'wrong_canonical_series': original.replace('cardset=248', 'cardset=253'),
            'truncated': original[:original.rfind('</html>')],
            'generic_404': '<!DOCTYPE html><html><head><title>404 Not Found</title></head><body><p class="count_number">0</p></body></html>',
            'blocked_page': original.replace('</body>', '<h1>Access Denied</h1></body>'),
            'extra_rarity': original.replace('<div class="query-for-filters">', '<div class="query-for-filters"><input name="rarity[]" type="checkbox" value="1" checked>'),
            'extra_color': original.replace('<div class="query-for-filters">', '<div class="query-for-filters"><input name="colors[]" type="checkbox" value="1" checked>'),
            'extra_unknown_filter': original.replace('<div class="query-for-filters">', '<div class="query-for-filters"><input name="unknownScope" type="hidden" value="1">'),
            'extra_unknown_checked_empty': original.replace('<div class="query-for-filters">', '<div class="query-for-filters"><input name="unknownScope" type="checkbox" value="" checked>'),
            'extra_keyword': re.sub(r'<input\b[^>]*id="front_product_search_product"[^>]*>', lambda m:m[0].replace('value=""','value="Black Lotus"'), original),
            'extra_action_query': original.replace('action="https://www.hareruyamtg.com/ja/purchase/search"', 'action="https://www.hareruyamtg.com/ja/purchase/search?rarity%5B%5D=1"'),
            'extra_action_fragment': original.replace('action="https://www.hareruyamtg.com/ja/purchase/search"', 'action="https://www.hareruyamtg.com/ja/purchase/search#other"'),
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                self.assertNotEqual(body, original)
                rows, part, report = self.run_response(body)
                self.assertEqual(report['pagesCompleted'], 0)
                self.assertTrue(report['failures'])
                self.assertEqual(part['nextPage'], 1)
                self.assertEqual(part['completedPasses'], 7)
                self.assertEqual(part['completedAt'], '2026-12-01T00:00:00Z')
                self.assertNotIn('lastVerifiedPass', part)

    def test_other_statuses_midpass_foil_mismatch_and_incomplete_transport_are_rejected(self):
        body = self.fixture()
        variants = [dict(code=403), dict(code=429), dict(part={'nextPage': 4, 'lastPage': 8}),
                    dict(part={'foil': 1}), dict(response_url='https://www.hareruyamtg.com/ja/error'),
                    dict(headers={'Content-Type': 'text/html', 'Content-Length': str(len(body.encode()) + 1)})]
        for variant in variants:
            with self.subTest(variant=variant):
                rows, part, report = self.run_response(body, **variant)
                self.assertEqual(report['pagesCompleted'], 0)
                self.assertEqual(part['completedPasses'], 7)
                self.assertNotIn('lastVerifiedPass', part)
                if variant.get('code') in (403, 429): self.assertIn('blockedUntil', report)

    def test_explicit_foil_scope_requires_consistent_canonical_and_active_form(self):
        body = self.fixture().replace('purchaseFlg=1', 'foilFlg%5B%5D=1&amp;purchaseFlg=1')
        body = body.replace('id="front_product_search_foilFlg_1" value="1"', 'id="front_product_search_foilFlg_1" value="1" checked')
        _, part, report = self.run_response(body, part={'foil':1})
        self.assertEqual(report['pagesCompleted'],1)
        self.assertEqual(part['lastVerifiedPass']['pages']['1']['emptyResultEvidence']['foilValues'],['1'])
        _, part, report = self.run_response(body, part={'foil':0})
        self.assertEqual(report['pagesCompleted'],0)

    def test_oversize_and_invalid_encoding_cannot_be_empty_proofs(self):
        original = self.fixture()
        for body in (original.replace('</body>', '<!--'+'x'*(rotation.EMPTY_RESPONSE_LIMIT)+'--></body>'),
                     original.encode().replace('ザ・リスト'.encode(), b'\xff',1)):
            with self.subTest(size=len(body)):
                _,part,report=self.run_response(body)
                self.assertEqual(report['pagesCompleted'],0)
                self.assertNotIn('lastVerifiedPass',part)


if __name__ == '__main__': unittest.main()
