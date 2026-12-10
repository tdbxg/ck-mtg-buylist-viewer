"""Price ties may repeat across pages; only retry a complete failed pass in color order."""
import copy
import gzip
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hareruya_catalog_rotation as rotation

AT = '2026-12-10T08:00:00Z'
FIXTURE = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/hareruya_pagination_repeated_prices.json.gz').read_bytes()))


class CatalogOrderTests(unittest.TestCase):
    def state(self, series='266', **values):
        return {'partitions':[{'id':series,'name':'fixture','language':'JP','nextPage':1,
                'completedAt':'2026-12-01T00:00:00Z','completedPasses':7,**values}],
                'cursor':0,'activeLanguages':['JP']}

    def run_pages(self, state, pages):
        with patch.object(rotation,'fetch',side_effect=[p['html'] for p in pages]) as fetch, patch.object(rotation.time,'sleep'):
            rows,saved,report=rotation.capture(state,len(pages),AT)
        return rows,saved,report,[call.args[0] for call in fetch.call_args_list]

    def test_real_duplicate_pass_switches_next_round_and_recovers_exact_missing_ids(self):
        for series,missing in [('266','100821'),('267','98722')]:
            with self.subTest(series=series):
                prices=FIXTURE['series'][series]['price'];colors=FIXTURE['series'][series]['color']
                state=self.state(series);old_scope=rotation.scope_digest(state['partitions'][0])
                old_rows,saved,report,urls=self.run_pages(state,prices)
                part=saved['partitions'][0]
                self.assertEqual({parse_qs(urlsplit(u).query)['sort'][0] for u in urls},{'price'})
                self.assertEqual((part.get('sort'),part.get('order'),part['nextPage']),('default','ASC',1))
                self.assertEqual(part['completedPasses'],7)
                self.assertEqual(part['lastPassSummary']['uniqueItems'],prices[0]['total']-1)
                self.assertEqual(set(part['lastPassSummary']['issues']),{'countMismatch','duplicateIds'})
                self.assertEqual(part['sortTransition']['failedPass'],part['lastPassSummary'])
                self.assertEqual(rotation.verified_coverage(saved)['verifiedPartitions'],0)
                self.assertNotEqual(rotation.scope_digest(part),old_scope)
                self.assertEqual(saved['campaign']['scopeSignatures'][rotation.partition_key(part)],rotation.scope_digest(part))
                failed=copy.deepcopy(part['sortTransition'])
                new_rows,saved,report,urls=self.run_pages(saved,colors)
                part=saved['partitions'][0]
                self.assertEqual(parse_qs(urlsplit(urls[0]).query)['page'],['1'])
                self.assertEqual({parse_qs(urlsplit(u).query)['sort'][0] for u in urls},{'default'})
                self.assertEqual(part['lastVerifiedPass']['uniqueItems'],colors[0]['total'])
                self.assertEqual(part['lastVerifiedPass']['issues'],[])
                self.assertEqual(part['completedPasses'],8)
                self.assertEqual(part['sortTransition'],failed)
                self.assertEqual(rotation.verified_coverage(saved)['verifiedPartitions'],1)
                before={r['productId']:r for r in old_rows};after={r['productId']:r for r in new_rows}
                self.assertEqual(set(after)-set(before),{missing})
                self.assertTrue(set(before).issubset(after))
                self.assertTrue(all(before[k]['buyPrice']==after[k]['buyPrice'] for k in before))

    def test_active_price_pass_continues_without_switch_until_its_last_page(self):
        pages=FIXTURE['series']['267']['price']
        _,saved,_,_=self.run_pages(self.state('267'),pages[:1])
        part=saved['partitions'][0];scope=rotation.scope_digest(part)
        self.assertNotIn('sortTransition',part)
        self.assertEqual(part['nextPage'],2)
        _,saved,_,urls=self.run_pages(saved,pages[1:])
        self.assertEqual([parse_qs(urlsplit(u).query)['page'] for u in urls],[['2'],['3']])
        self.assertEqual({parse_qs(urlsplit(u).query)['sort'][0] for u in urls},{'price'})
        self.assertEqual(saved['partitions'][0]['sortTransition']['failedPass']['scopeSha256'],scope)

    def test_legacy_incomplete_prefix_does_not_trigger_sort_switch(self):
        _,saved,_,_=self.run_pages(self.state('266',nextPage=2,lastPage=2,total=119),FIXTURE['series']['266']['price'][1:])
        part=saved['partitions'][0]
        self.assertNotIn('sortTransition',part)
        self.assertNotIn('sort',part)
        self.assertEqual(part['nextPage'],1)
        self.assertIn('missingInitialPages',part['lastPassSummary']['issues'])

    def test_color_order_still_checks_scope_and_duplicates_without_infinite_switches(self):
        prices=FIXTURE['series']['266']['price'];colors=FIXTURE['series']['266']['color']
        _,saved,_,_=self.run_pages(self.state(),prices)
        transition=copy.deepcopy(saved['partitions'][0]['sortTransition'])
        # Two color pages with the same IDs remain incomplete, never switch back.
        bad=[colors[0],{**colors[1],'html':colors[0]['html']}]
        for _ in range(2):
            _,saved,_,urls=self.run_pages(saved,bad)
            part=saved['partitions'][0]
            self.assertEqual(len(urls),2)
            self.assertEqual((part['sort'],part['order']),('default','ASC'))
            self.assertEqual(part['sortTransition'],transition)
            self.assertEqual(part['completedPasses'],7)
            self.assertEqual(rotation.verified_coverage(saved)['verifiedPartitions'],0)
        # A remaining page in a different sort/order cannot extend this scope.
        info=rotation.page_info(prices[0]['html'],'266',language='JP',sort='default',order='ASC')
        self.assertEqual(info['lastPage'],1)
        info=rotation.page_info(colors[0]['html'],'266',language='JP',sort='default',order='ASC')
        self.assertEqual(info['lastPage'],2)


if __name__=='__main__':unittest.main()
