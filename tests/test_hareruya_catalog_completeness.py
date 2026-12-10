import copy
import hashlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hareruya_catalog_rotation as rotation

AT = '2026-12-10T08:00:00Z'

def html(ids, total, pages=(), language='EN', broken=0):
    language_id = '2' if language == 'EN' else '1'
    result = f'<p class="count_number">{total}</p>'
    for identity in ids:
        result += f'<li class="itemList"><a class="itemName" href="/ja/purchase/detail/{identity}?lang={language}">【{language}】(001)《甲/Example Card》[SLD]</a><p class="itemDetail__price">¥ 1200</p></li>'
    result += '<li class="itemList"><a class="itemName" href="/ja/purchase/detail/99999?lang=EN">broken</a></li>' * broken
    for page in pages:
        result += f'<a href="/ja/purchase/search?cardset=223&amp;language%5B0%5D={language_id}&amp;purchaseFlg=1&amp;sort=price&amp;order=DESC&amp;page={page}">page</a>'
    return result

def state(**part):
    return {'partitions': [{'id': '223', 'name': 'SLD', 'language': 'EN', 'nextPage': 1, **part}], 'cursor': 0, 'activeLanguages': ['EN']}

class CatalogCompletenessTests(unittest.TestCase):
    def run_pages(self, saved, pages, **kwargs):
        with patch.object(rotation, 'fetch', side_effect=pages), patch.object(rotation.time, 'sleep'):
            return rotation.capture(saved, len(pages), AT, **kwargs)

    def verified(self, saved):
        return rotation.coverage(saved, AT)['verifiedCoverage']['verifiedPartitions']

    def test_middle_page_missing_links_keeps_known_remaining_page(self):
        _, saved, _ = self.run_pages(state(nextPage=2, lastPage=3, total=180), [html(range(61, 121), 180)])
        self.assertEqual(saved['partitions'][0]['nextPage'], 3)
        self.assertEqual(saved['partitions'][0]['lastPage'], 3)
        self.assertNotIn('completedAt', saved['partitions'][0])
        self.assertEqual(self.verified(saved), 0)

    def test_duplicate_pages_cannot_complete(self):
        rows, saved, _ = self.run_pages(state(), [html(range(1, 61), 120, [2]), html(range(1, 61), 120, [1])])
        self.assertEqual(len(rows), 60)
        self.assertNotIn('completedAt', saved['partitions'][0])
        self.assertEqual(self.verified(saved), 0)
        self.assertIn('duplicateIds', saved['partitions'][0]['lastPassSummary']['issues'])

    def test_unknown_parser_loss_cannot_complete_but_preserves_good_quotes(self):
        rows, saved, _ = self.run_pages(state(), [html(range(1, 60), 120, [2], broken=1), html(range(61, 121), 120, [1])])
        self.assertEqual(len(rows), 119)
        self.assertEqual(self.verified(saved), 0)
        self.assertNotIn('completedAt', saved['partitions'][0])
        self.assertEqual(saved['partitions'][0]['lastPassSummary']['unknownItems'], 1)

    def test_full_scope_pagination_rejects_foil_sort_extra_filters(self):
        for query in ['foilFlg%5B%5D=1&purchaseFlg=1&sort=price&order=DESC', 'purchaseFlg=1&sort=default&order=ASC', 'purchaseFlg=1&sort=price&order=DESC&rarity%5B%5D=1']:
            with self.subTest(query=query):
                page = f'<p class="count_number">120</p><a href="/ja/purchase/search?cardset=223&language%5B0%5D=2&{query}&page=99">page</a>'
                self.assertEqual(rotation.page_info(page, '223')['lastPage'], 1)

    def test_verified_pass_has_page_hashes_across_batches_and_bounded_summary(self):
        _, saved, _ = self.run_pages(state(), [html([1, 2], 3, [2])])
        first = copy.deepcopy(saved['partitions'][0]['auditPass']['pages']['1'])
        self.assertEqual(len(first['bodySha256']), 64)
        self.assertEqual(len(first['idsSha256']), 64)
        self.assertEqual((first['rawItems'], first['parsedItems'], first['unknownItems']), (2, 2, 0))
        _, saved, _ = self.run_pages(saved, [html([3], 3, [1])])
        part = saved['partitions'][0]
        self.assertEqual(self.verified(saved), 1)
        self.assertTrue(part['lastVerifiedPass']['verified'])
        self.assertEqual(part['lastVerifiedPass']['uniqueItems'], 3)
        self.assertEqual(part['lastVerifiedPass']['pages']['1'], first)
        self.assertNotIn('auditPass', part)
        self.assertEqual(part['completedPasses'], 1)
        self.assertFalse(rotation.coverage(saved, AT)['complete'])

    def test_total_drift_cannot_complete(self):
        _, saved, _ = self.run_pages(state(), [html([1, 2], 4, [2]), html([3], 3, [1])])
        self.assertEqual(self.verified(saved), 0)
        self.assertIn('totalDrift', saved['partitions'][0]['lastPassSummary']['issues'])

    def test_legacy_midpass_keeps_history_then_naturally_starts_audited_pass(self):
        old = state(nextPage=2, lastPage=2, completedAt='2026-12-01T00:00:00Z', completedPasses=7)
        _, saved, _ = self.run_pages(old, [html([3], 3, [1])])
        part = saved['partitions'][0]
        self.assertEqual(part['nextPage'], 1)
        self.assertEqual(part['completedPasses'], 7)
        self.assertEqual(part['completedAt'], '2026-12-01T00:00:00Z')
        self.assertEqual(self.verified(saved), 0)
        _, saved, _ = self.run_pages(saved, [html([1, 2], 3, [2]), html([3], 3, [1])])
        self.assertEqual(self.verified(saved), 1)
        self.assertEqual(saved['partitions'][0]['completedPasses'], 8)

    def test_404_keeps_original_resume_and_unresolved_body_receipt(self):
        old = state(nextPage=4, lastPage=8, completedPasses=5)
        error = HTTPError('https://www.hareruyamtg.com/ja/purchase/search', 404, 'Not Found', {}, io.BytesIO(b'<html>not found</html>'))
        _, saved, report = self.run_pages(old, [error])
        part = saved['partitions'][0]
        self.assertEqual(part['nextPage'], 4)
        self.assertEqual(part['completedPasses'], 5)
        self.assertEqual(part['lastPageAttempt']['httpStatus'], 404)
        self.assertEqual(part['lastPageAttempt']['status'], 'unresolved')
        self.assertEqual(self.verified(saved), 0)
        self.assertEqual(report['pagesCompleted'], 0)

    def test_request_budget_stops_with_checkpoint_before_another_request(self):
        checkpoints = []
        with patch.object(rotation, 'fetch', return_value=html([1], 2, [2])) as fetch, patch.object(rotation.time, 'sleep'), patch.object(rotation.time, 'monotonic', side_effect=[0, 0, 2, 2]):
            _, saved, report = rotation.capture(state(), 10, AT, checkpoint=lambda *args: checkpoints.append(copy.deepcopy(args)), max_seconds=1)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(saved['partitions'][0]['nextPage'], 2)
        self.assertTrue(report['timeBudgetStopped'])
        self.assertTrue(checkpoints)

    def test_campaign_never_promotes_legacy_completed_timestamps(self):
        _, saved, _ = self.run_pages(state(completedAt=AT, completedPasses=10), [html([], 0)])
        self.assertEqual(self.verified(saved), 1)
        self.assertEqual(saved['partitions'][0]['completedPasses'], 11)
        self.assertTrue(saved['partitions'][0]['lastVerifiedPass']['verified'])

    def test_no_counter_does_not_establish_verified_empty(self):
        _, saved, report = self.run_pages(state(), ['<html>No results</html>'])
        self.assertEqual(self.verified(saved), 0)
        self.assertEqual(report['pagesCompleted'], 0)

    def test_language_budget_preserves_inactive_resume(self):
        saved = state(nextPage=7, completedPasses=5)
        saved['partitions'].append({'id':'223','name':'SLD','language':'JP','nextPage':1})
        saved['activeLanguages']=['JP']; old=copy.deepcopy(saved['partitions'][0])
        _, saved, report = self.run_pages(saved, [html([9],1,language='JP')])
        self.assertEqual(saved['partitions'][0],old)
        self.assertEqual(report['pagesAttemptedByLanguage'],{'JP':1})
        self.assertEqual(rotation.coverage(saved,AT)['verifiedCoverage']['byLanguage']['JP']['verifiedPartitions'],1)

    def test_unfinished_only_skips_proven_scope_but_retries_failed_latest_pass(self):
        _, saved, _ = self.run_pages(state(), [html([1],1)])
        with patch.object(rotation, 'fetch') as fetch:
            _, saved, report = rotation.capture(saved, 10, AT, unfinished_only=True)
        fetch.assert_not_called()
        self.assertEqual(report['pagesAttempted'],0)
        _, saved, _ = self.run_pages(saved, [html([1],2)])
        self.assertEqual(self.verified(saved),0)
        self.assertTrue(saved['partitions'][0]['lastVerifiedPass']['verified'])
        _, saved, _ = self.run_pages(saved, [html([1,2],2)], unfinished_only=True)
        self.assertEqual(self.verified(saved),1)

    def test_success_then_404_is_unresolved_without_destroying_last_proven_pass(self):
        _, saved, _ = self.run_pages(state(), [html([1],1)])
        old_proof=copy.deepcopy(saved['partitions'][0]['lastVerifiedPass'])
        error=HTTPError('url',404,'Not Found',{},io.BytesIO(b'<title>Missing</title><p class="count_number">0</p>'))
        _, saved, _ = self.run_pages(saved,[error])
        part=saved['partitions'][0]
        self.assertEqual(part['completedPasses'],1)
        self.assertTrue(part['lastVerifiedPass']['verified'])
        self.assertEqual(part['lastVerifiedPass'],old_proof)
        self.assertEqual(self.verified(saved),0)
        self.assertEqual(part['lastPageAttempt']['status'],'unresolved')
        self.assertEqual(part['lastPageAttempt']['countNodes'],['0'])
        self.assertEqual(part['lastPageAttempt']['bodySha256'],hashlib.sha256(b'<title>Missing</title><p class="count_number">0</p>').hexdigest())
        self.assertEqual(part['lastPageAttempt']['bodyHashEncoding'],'wire-bytes')

    def test_explicit_aggregate_is_accounted_separately_from_single_cards(self):
        page=html([1],2)+'<li class="itemList"><a class="itemName" href="/ja/purchase/detail/2?lang=EN">まとめて買取</a><p class="itemDetail__price">¥ 10</p></li>'
        rows,saved,_=self.run_pages(state(),[page])
        summary=saved['partitions'][0]['lastVerifiedPass']
        self.assertEqual(len(rows),1)
        self.assertEqual((summary['uniqueItems'],summary['uniqueQuoteItems'],summary['excludedItems']),(2,1,1))
        self.assertEqual(self.verified(saved),1)

    def test_duplicate_objects_on_one_page_cannot_satisfy_counter(self):
        _,saved,_=self.run_pages(state(),[html([1,1],2)])
        self.assertEqual(self.verified(saved),0)
        self.assertIn('duplicateIds',saved['partitions'][0]['lastPassSummary']['issues'])

    def test_discovery_adds_scope_without_erasing_existing_proven_pass(self):
        _,saved,_=self.run_pages(state(),[html([1],1)])
        before=copy.deepcopy(saved['partitions'][0]); campaign_id=saved['campaign']['id']
        saved['partitions'].append({'id':'224','name':'Other','language':'JP','nextPage':3})
        with patch.object(rotation,'fetch') as fetch:
            _,saved,_=rotation.capture(saved,0,AT)
        fetch.assert_not_called()
        self.assertEqual(saved['partitions'][0],before)
        proof=rotation.coverage(saved,AT)['verifiedCoverage']
        self.assertEqual(proof['campaignId'],campaign_id)
        self.assertEqual((proof['partitions'],proof['verifiedPartitions']),(2,1))
        self.assertFalse(proof['complete'])

    def test_rejected_200_page_retains_body_hash_and_parser_counts(self):
        page=html([1],1).replace('<p class="count_number">1</p>','')
        _,saved,_=self.run_pages(state(),[page])
        receipt=saved['partitions'][0]['lastPageAttempt']
        self.assertEqual(receipt['httpStatus'],200)
        self.assertEqual(receipt['rawItems'],1)
        self.assertEqual(len(receipt['bodySha256']),64)
        self.assertEqual(self.verified(saved),0)

    def test_refresh_forwards_remaining_time_budget_and_unfinished_flag(self):
        import json,tempfile
        import refresh_hareruya as refresh
        previous={'meta':{'catalogRotation':state()},'items':[]}
        previous['meta']['catalogRotation']['discovery']={'lastAttemptAt':'2099-01-01T00:00:00Z'}
        def capture(saved,pages,at,checkpoint,**kwargs):
            self.assertEqual(kwargs,{'max_seconds':590,'unfinished_only':True})
            return [],saved,{'pagesAttempted':0,'pagesCompleted':0,'failures':[]}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(refresh.legacy,'load_previous',return_value=previous),patch.object(refresh.legacy,'OUTPUT',Path(tmp)/'prices.json'), \
                 patch.object(refresh.legacy,'fetch',side_effect=['<html></html>','{"rates":{"CNY":0.04}}']), \
                 patch.object(refresh,'capture_catalog',side_effect=capture),patch.object(refresh,'record_refresh'), \
                 patch.object(refresh.time,'monotonic',side_effect=[0,10]):
                refresh.refresh(0,1,0,True,240,'EN',600,True)
            self.assertEqual(json.loads((Path(tmp)/'prices.json').read_text())['meta']['catalogRotation']['partitions'],previous['meta']['catalogRotation']['partitions'])

if __name__ == '__main__': unittest.main()
