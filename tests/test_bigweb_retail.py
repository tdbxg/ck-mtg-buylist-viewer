import copy
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import collect_bigweb_retail as retail


AT = '2026-12-05T00:00:00+00:00'


def product(identifier=1, condition_id=4, **changes):
    row = {'id': identifier, 'game_id': 1, 'is_box': False, 'is_supply': False,
           'is_hidden_price': False, 'name': 'Test Card', 'fname': 'テスト',
           'cardset': {'slip': 'ABC'}, 'card_condition': {'id': condition_id, 'name': 'NM', 'web': 'FOILニアミント' if condition_id == 4 else 'ニアミント'},
           'language': {'id': 1, 'web': '英語'}, 'price': 100, 'sale_prices': 999,
           'stock_count': 3, 'is_sold_out': False, 'quantity': 999, 'temp_quantity': 999}
    row.update(changes)
    return row


def response(rows, page=1, total=None, size=2):
    total = len(rows) if total is None else total
    pages = max(1, (total + size - 1) // size)
    expected = min(size, max(0, total - (page - 1) * size))
    return json.dumps({'success': True, 'items': rows, 'pagenate': {
        'count': total, 'current': expected, 'perPage': size, 'page': page,
        'requestedPage': page, 'pageCount': pages,
        'nextPage': page < pages, 'prevPage': page > 1}}).encode()


class BigwebRetailTests(unittest.TestCase):
    def normalize(self, row, url=None):
        return retail.normalize(row, AT, 'a' * 64, url or retail.page_url(4, 1))[0]

    def full_inventory(self):
        inventory={}
        for cid in retail.ALL_PARTITIONS:
            grade,label,_=retail.CONDITION_LABELS.get(cid, ('', 'サイン' if cid==13 else '\r\n', 'unknown'))
            inventory[cid]=[product(cid*10+1,condition_id=cid,card_condition={'id':cid,'name':grade,'web':label})]
        inventory[4].extend([product(42),product(43)])
        inventory[0].append(product(2,condition_id=0,is_box=True,card_condition={'id':0,'name':'','web':'\r\n'}))
        return inventory

    def test_all_condition_migration_preserves_checkpoint_and_closes_global_counts(self):
        inventory=self.full_inventory();calls=[]
        def fetch(url):
            q=parse_qs(urlparse(url).query);page=int(q['page'][0])
            cid=json.loads(q['condition'][0])[0] if 'condition' in q else None
            calls.append((cid,page))
            rows=inventory[cid] if cid is not None else [r for part in inventory.values() for r in part]
            return response(rows[(page-1)*2:page*2],page=page,total=len(rows))
        with tempfile.TemporaryDirectory() as directory:
            first=retail.Collector(directory,max_pages=1,fetch=fetch,min_interval=0,timestamp=lambda:AT)
            first.run();round_id=first.round_id
            page_hash=first.db.execute("SELECT sha256 FROM pages WHERE page=1 AND purpose='scan'").fetchone()[0]
            first.db.close()
            expanded=retail.Collector(directory,max_pages=2,all_conditions=True,fetch=fetch,min_interval=0,timestamp=lambda:'2026-12-05T00:10:00+00:00')
            expanded.run()
            self.assertEqual(expanded.round_id,round_id)
            self.assertEqual(expanded.db.execute('SELECT next_page FROM partitions WHERE condition_id=4').fetchone()[0],3)
            self.assertEqual(expanded.db.execute("SELECT sha256 FROM pages WHERE condition_id=4 AND page=1 AND purpose='scan'").fetchone()[0],page_hash)
            expanded.db.close()
            self.assertEqual(calls,[(4,1),(None,1),(4,2)])
            final=retail.Collector(directory,max_pages=100,fetch=fetch,min_interval=0,timestamp=lambda:AT)
            final.run();final.db.close()
            payload=json.loads(gzip.decompress((Path(directory)/'bigweb-retail.json.gz').read_bytes()))
            self.assertTrue(payload['meta']['complete'])
            self.assertTrue(payload['meta']['allOfficialConditions'])
            self.assertEqual(payload['meta']['scopeConditionIds'],list(retail.ALL_PARTITIONS))
            self.assertEqual(payload['meta']['unpartitionedReportedItems'],0)
            self.assertEqual(payload['meta']['exclusions'],{'notSingleCard':1})
            self.assertEqual(payload['meta']['sourceReportedItems'],sum(map(len,inventory.values())))
            rows={r['sourceProductId']:r for r in payload['items']}
            self.assertEqual(rows['21']['condition'],'PLD')
            self.assertEqual(rows['31']['condition'],'HPLD')
            self.assertEqual((rows['6611']['condition'],rows['6611']['finish']),('NM','etched'))
            self.assertIsNone(rows['6611']['foil'])
            self.assertEqual((rows['131']['condition'],rows['131']['finish']),('SIGNED','unknown'))
            self.assertEqual(rows['1']['condition'],'unknown')
            self.assertEqual(rows['41']['capturedAt'],AT)

    def test_finished_nm_round_expands_without_restarting_old_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            def original(url):
                cid=json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(cid,condition_id=cid)])
            first=retail.Collector(directory,fetch=original,min_interval=0,timestamp=lambda:AT)
            first.run();identifier=first.round_id;first.db.close()
            later=retail.Collector(directory,all_conditions=True,timestamp=lambda:AT)
            self.assertEqual(later.choose_round(),identifier)
            self.assertEqual(later.db.execute('SELECT next_page FROM partitions WHERE condition_id=4').fetchone()[0],2)
            self.assertEqual(later.db.execute('SELECT count(*) FROM partitions').fetchone()[0],len(retail.ALL_PARTITIONS))
            self.assertEqual(later.db.execute('SELECT status FROM rounds').fetchone()[0],'pending')
            self.assertFalse(any(r[0] for r in later.db.execute('SELECT rechecked FROM partitions')))
            later.db.close()

    def test_unknown_condition_gap_and_count_drift_finish_partial_not_pending(self):
        for drifting in (False,True):
            with self.subTest(drifting=drifting),tempfile.TemporaryDirectory() as directory:
                checks=[]
                def fetch(url):
                    q=parse_qs(urlparse(url).query)
                    if 'condition' not in q:
                        checks.append(url)
                        return response([],total=(1 if not drifting or len(checks)==2 else 0))
                    return response([])
                collector=retail.Collector(directory,all_conditions=True,max_pages=100,fetch=fetch,min_interval=0,timestamp=lambda:AT)
                result=collector.run();collector.db.close()
                self.assertEqual(result['status'],'finished')
                payload=json.loads(gzip.decompress((Path(directory)/'bigweb-retail.json.gz').read_bytes()))
                self.assertFalse(payload['meta']['complete'])
                self.assertEqual(payload['meta']['unpartitionedReportedItems'],1)
                codes={r['code'] for r in result['issues']}
                self.assertIn('conditionPartitionTotalMismatch',codes)
                if drifting:self.assertIn('unfilteredDirectoryCountChanged',codes)

    def test_repeated_same_page_failures_become_visible_block_and_need_explicit_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            calls=[]
            def broken(url): calls.append(url);raise retail.CaptureError('invalid source body')
            for _ in range(3):
                c=retail.Collector(directory,fetch=broken,min_interval=0,timestamp=lambda:AT)
                result=c.run();c.db.close()
            self.assertEqual(result['status'],'blocked')
            c=retail.Collector(directory,fetch=broken,min_interval=0,timestamp=lambda:AT)
            c.run();c.db.close();self.assertEqual(len(calls),3)
            good=retail.Collector(directory,max_pages=1,resume_blocked=True,fetch=lambda _:response([product(1)]),min_interval=0,timestamp=lambda:AT)
            result=good.run();good.db.close()
            self.assertEqual(result['status'],'pending');self.assertEqual(result['pageFailures'],[])

    def test_backward_page_boundary_and_invalid_markers_cannot_claim_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            c=retail.Collector(directory,timestamp=lambda:AT)
            c.round_id=c.choose_round()
            c.accept(4,1,response([product(10),product(20)],total=4),AT)
            c.accept(4,2,response([product(15),product(30)],page=2,total=4),AT)
            self.assertIn('crossPageOrderChanged',[x['code'] for x in c.progress()['issues']]);c.db.close()
        bad=json.loads(response([product(1)],total=1));bad['pagenate']['nextPage']=True
        with self.assertRaises(retail.InconsistentSnapshot):retail.parse_page(json.dumps(bad).encode(),4,1,AT)

    def test_explicit_retail_mode_price_and_stock_not_cart_or_buy_quota(self):
        row = self.normalize(product())
        self.assertEqual((row['saleJpy'], row['quantity']), (100, 3))
        self.assertEqual(row['quantityMeaning'], 'saleStock')
        self.assertEqual(row['stockStatus'], 'in_stock')
        self.assertIsNone(row['taxIncluded'])
        self.assertIn('/ja/products/mtg/cardViewer/1', row['sourceUrl'])
        with self.assertRaises(retail.InconsistentSnapshot):
            self.normalize(product(), retail.page_url(4, 1).replace('is_purchase=0', 'is_purchase=1'))

    def test_zero_unknown_conflicting_and_preorder_stock_are_distinct(self):
        zero = self.normalize(product(stock_count=0, is_sold_out=True))
        self.assertEqual((zero['quantity'], zero['stockStatus']), (0, 'out_of_stock'))
        for raw in [None, '', -1, 2.5, True, 'unlimited']:
            row = self.normalize(product(stock_count=raw))
            self.assertIsNone(row['quantity']); self.assertEqual(row['stockStatus'], 'unknown')
        for raw, sold in [(3, True), (0, False)]:
            row = self.normalize(product(stock_count=raw, is_sold_out=sold))
            self.assertTrue(row['stockConflict']); self.assertIsNone(row['quantity'])
        row = self.normalize(product(is_preorder_item=True))
        self.assertIsNone(row['quantity']); self.assertEqual(row['stockStatus'], 'unknown')

    def test_explicit_grade_finish_language_no_name_or_comment_guesses(self):
        self.assertEqual(self.normalize(product())['finish'], 'foil')
        self.assertEqual(self.normalize(product(condition_id=1))['finish'], 'nonfoil')
        row = self.normalize(product(card_condition={'id': 4, 'name': '', 'web': 'FOIL'}))
        self.assertEqual((row['condition'], row['finish']), ('unknown', 'unknown'))
        special = self.normalize(product(card_condition={'id': 4, 'name': 'NM', 'web': 'FOIL特殊'}))
        self.assertEqual(special['finish'], 'unknown'); self.assertIsNone(special['foil'])
        for label in ['Surge FOILニアミント', 'Textured Foil', 'FOILニアミント エッチング']:
            self.assertEqual(self.normalize(product(card_condition={'id': 4, 'name': 'NM', 'web': label}))['finish'], 'unknown')
        row = self.normalize(product(language={'id': 1, 'web': '日本語'}, comment='123'))
        self.assertEqual(row['language'], 'unknown'); self.assertEqual(row['collectorNumber'], '')

    def test_non_cards_hidden_and_unpriced_are_exclusions_but_sold_out_is_kept(self):
        for changes in [{'is_box': True}, {'is_supply': True}, {'is_hidden_price': True}, {'price': 0}, {'price': None}]:
            row, reason = retail.normalize(product(**changes), AT, 'a' * 64, retail.page_url(4, 1))
            self.assertIsNone(row); self.assertTrue(reason)
        self.assertIsNotNone(self.normalize(product(stock_count=0, is_sold_out=True)))

    def test_related_sku_dedup_and_filter_mismatch(self):
        parent = product(); parent['relatedItems'] = [product(), product(2)]
        rows, meta = retail.parse_page(response([parent]), 4, 1, AT)
        self.assertEqual([r['sourceProductId'] for r in rows], ['1', '2'])
        self.assertEqual(meta['actualRows'], 1)
        with self.assertRaises(retail.InconsistentSnapshot):
            retail.parse_page(response([product(condition_id=1)]), 4, 1, AT)
        with self.assertRaises(retail.InconsistentSnapshot):
            retail.parse_page(response([product(), product()]), 4, 1, AT)
        with self.assertRaises(retail.InconsistentSnapshot):
            retail.parse_page(response([product(2), product(1)]), 4, 1, AT)
        parent['relatedItems'] = [product(price=200)]
        with self.assertRaises(retail.InconsistentSnapshot):
            retail.parse_page(response([parent]), 4, 1, AT)

    def test_bounded_resume_complete_counts_and_no_duplicate_network(self):
        calls = []
        def fetch(url):
            query = parse_qs(urlparse(url).query); condition_id = json.loads(query['condition'][0])[0]; page = int(query['page'][0])
            calls.append((condition_id, page))
            if condition_id == 4:
                return response([product(1), product(2, stock_count=0, is_sold_out=True)] if page == 1 else [product(3)], page, 3)
            return response([product(4, condition_id=1)], page, 1)
        with tempfile.TemporaryDirectory() as directory:
            first = retail.Collector(directory, max_pages=1, fetch=fetch, min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            initial = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertEqual(initial['meta']['coverage'], 'partial'); self.assertEqual(len(initial['items']), 2)
            self.assertFalse(initial['meta']['sourceCountsComplete'])
            second = retail.Collector(directory, max_pages=10, fetch=fetch, min_interval=0, timestamp=lambda: AT)
            second.run(); second.db.close()
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertEqual(calls, [(4, 1), (4, 2), (1, 1), (4, 1), (1, 1)])
            self.assertTrue(payload['meta']['complete']); self.assertEqual(len(payload['items']), 4)
            self.assertTrue(payload['meta']['sourceCountsComplete'])
            self.assertEqual(payload['meta']['outOfStockItems'], 1)
            third = retail.Collector(directory, fetch=fetch, timestamp=lambda: AT)
            third.run(); third.db.close(); self.assertEqual(len(calls), 5)

    def test_short_page_never_claims_complete_and_rejected_body_is_preserved(self):
        def fetch(url):
            cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
            return response([product(cid, condition_id=cid)], total=2)
        with tempfile.TemporaryDirectory() as directory:
            collector = retail.Collector(directory, fetch=fetch, min_interval=0, timestamp=lambda: AT)
            collector.run(); collector.db.close()
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertFalse(payload['meta']['complete']); self.assertTrue(payload['meta']['scanFinished'])
            self.assertEqual(payload['meta']['sourceGap'], 2)
            self.assertTrue(any(i['code'] == 'shortPage' for i in payload['meta']['issues']))
            self.assertTrue((Path(directory) / 'bigweb-retail-latest-response.json.gz').exists())

    def test_http_failure_retains_previous_rows_and_stops_requesting(self):
        with tempfile.TemporaryDirectory() as directory:
            first = retail.Collector(directory, max_pages=1, fetch=lambda _: response([product(1), product(2)], total=3), min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            calls = []
            def denied(url):
                calls.append(url); raise HTTPError(url, 403, 'Forbidden', {}, None)
            second = retail.Collector(directory, fetch=denied, min_interval=0, timestamp=lambda: AT)
            second.run(); second.db.close()
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertEqual(len(calls), 1); self.assertEqual(len(payload['items']), 2)
            self.assertTrue(payload['meta']['captureFailed']); self.assertEqual(payload['stores'][0]['status'], 'retained')
            self.assertTrue(all(r['capturedAt'] == AT for r in payload['items']))

    def test_count_change_and_duplicate_sku_do_not_claim_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            collector = retail.Collector(directory, min_interval=0, timestamp=lambda: AT)
            collector.round_id = collector.choose_round()
            collector.accept(4, 1, response([product(1), product(2)], total=3), AT)
            collector.accept(4, 2, response([product(2, price=200), product(3)], page=2, total=4), AT)
            report = collector.publish(); collector.db.close()
            self.assertIn('sourceCountChanged', [x['code'] for x in report['issues']])
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertFalse(payload['meta']['complete'])
            self.assertNotIn('2', [x['sourceProductId'] for x in payload['items']])

    def test_finished_empty_catalog_replaces_old_offers_and_rounds_are_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            def original(url):
                cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(cid, condition_id=cid)])
            first = retail.Collector(directory, fetch=original, min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            for hour in [2, 4]:
                at = f'2026-12-05T{hour:02}:00:00+00:00'
                empty = retail.Collector(directory, fetch=lambda _: response([]), min_interval=0, timestamp=lambda: at)
                empty.run()
                self.assertLessEqual(empty.db.execute('SELECT count(*) FROM rounds').fetchone()[0], 2)
                empty.db.close()
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertEqual(payload['items'], [])
            self.assertEqual(payload['meta']['coverage'], 'completePublicDirectory')
            self.assertEqual(payload['stores'][0]['status'], 'ok')

    def test_partial_refresh_retains_unvisited_quotes_but_complete_refresh_removes_them(self):
        with tempfile.TemporaryDirectory() as directory:
            def original(url):
                cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(cid, condition_id=cid)])
            first = retail.Collector(directory, fetch=original, min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            at = '2026-12-05T02:00:00+00:00'
            def fresh(url):
                cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(4, price=200), product(40)]) if cid == 4 else response([])
            partial = retail.Collector(directory, max_pages=1, fetch=fresh, min_interval=0, timestamp=lambda: at)
            partial.run(); partial.db.close()
            path = Path(directory) / 'bigweb-retail.json.gz'
            payload = json.loads(gzip.decompress(path.read_bytes()))
            rows = {x['sourceProductId']: x for x in payload['items']}
            self.assertEqual(set(rows), {'1', '4', '40'})
            self.assertTrue(rows['1']['failed']); self.assertTrue(rows['1']['retainedPrevious'])
            self.assertEqual(rows['1']['capturedAt'], AT)
            self.assertEqual(rows['4']['capturedAt'], at); self.assertEqual(rows['4']['saleJpy'], 200)
            self.assertFalse(rows['4'].get('failed', False))
            self.assertEqual(payload['meta']['retainedPreviousItems'], 1)
            self.assertIsNone(payload['meta']['sourceGap'], 'unread pages are not a proven source gap')
            final = retail.Collector(directory, fetch=fresh, min_interval=0, timestamp=lambda: at)
            final.run(); final.db.close()
            payload = json.loads(gzip.decompress(path.read_bytes()))
            self.assertEqual({x['sourceProductId'] for x in payload['items']}, {'4', '40'})
            self.assertTrue(payload['meta']['complete']); self.assertEqual(payload['meta']['retainedPreviousItems'], 0)

    def test_newly_observed_unpriced_sku_does_not_retain_obsolete_price(self):
        with tempfile.TemporaryDirectory() as directory:
            def original(url):
                cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(cid, condition_id=cid)])
            first = retail.Collector(directory, fetch=original, min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            partial = retail.Collector(directory, max_pages=1, fetch=lambda _: response([product(4, price=0)]), min_interval=0, timestamp=lambda: '2026-12-05T02:00:00+00:00')
            partial.run(); partial.db.close()
            payload = json.loads(gzip.decompress((Path(directory) / 'bigweb-retail.json.gz').read_bytes()))
            self.assertEqual([x['sourceProductId'] for x in payload['items']], ['1'])
            self.assertTrue(payload['items'][0]['failed'])

    def test_rejected_or_limited_source_cools_down_six_hours_without_requests(self):
        for code in [401, 403, 429, 451]:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                calls = []
                def denied(url):
                    calls.append(url); raise HTTPError(url, code, 'Unavailable', {}, None)
                first = retail.Collector(directory, fetch=denied, min_interval=0, timestamp=lambda: AT)
                first.run(); first.db.close()
                paused = retail.Collector(directory, fetch=denied, min_interval=0, timestamp=lambda: '2026-12-05T05:59:59+00:00')
                report = paused.run(); paused.db.close()
                self.assertEqual(len(calls), 1); self.assertEqual(report['requestsThisRun'], 0)
                self.assertEqual(report['cooldownUntil'], '2026-12-05T06:00:00+00:00')
                receipt = json.loads((Path(directory) / 'bigweb-retail-failure-receipt.json').read_text())
                self.assertEqual(receipt['httpStatus'], code)
                resumed = retail.Collector(directory, max_pages=1, fetch=lambda url: (calls.append(url), response([product(4)]))[1], min_interval=0, timestamp=lambda: '2026-12-05T06:00:01+00:00')
                report = resumed.run(); resumed.db.close()
                self.assertEqual(len(calls), 2); self.assertNotIn('cooldownUntil', report)

    def test_streamed_migration_handles_large_strings_and_retains_every_unvisited_row(self):
        with tempfile.TemporaryDirectory() as directory:
            row = self.normalize(product())
            row['description'] = '中"],"items":[{' * 10000
            previous = {'meta': {'kind': 'retail', 'rowsValidated': True}, 'stores': [],
                        'items': [{**row, 'sourceProductId': str(i)} for i in range(1, 301)]}
            path = Path(directory) / 'bigweb-retail.json.gz'
            path.write_bytes(gzip.compress(json.dumps(previous, ensure_ascii=False).encode()))
            self.assertEqual(len(list(retail.snapshot_items(path))), 300)
            collector = retail.Collector(directory, max_pages=1, fetch=lambda _: response([product(4)]), min_interval=0, timestamp=lambda: AT)
            collector.run()
            payload = json.loads(gzip.decompress(path.read_bytes()))
            self.assertEqual(payload['meta']['itemCount'], 300)
            self.assertEqual(payload['meta']['retainedPreviousItems'], 299)
            self.assertEqual(sum(bool(x.get('failed')) for x in payload['items']), 299)
            self.assertEqual(collector.db.execute('SELECT count(*) FROM published_products WHERE retained=1').fetchone()[0], 299)
            collector.db.close()
            path.write_bytes(gzip.compress(b'{"meta":{"kind":"retail","rowsValidated":true},"items":[{"unfinished":'))
            with self.assertRaises(retail.CaptureError): list(retail.snapshot_items(path))

    def test_failed_streamed_export_preserves_file_and_rolls_back_merge(self):
        with tempfile.TemporaryDirectory() as directory:
            def original(url):
                cid = json.loads(parse_qs(urlparse(url).query)['condition'][0])[0]
                return response([product(cid, condition_id=cid)])
            first = retail.Collector(directory, fetch=original, min_interval=0, timestamp=lambda: AT)
            first.run(); first.db.close()
            path = Path(directory) / 'bigweb-retail.json.gz'; before = path.read_bytes()
            collector = retail.Collector(directory, timestamp=lambda: '2026-12-05T02:00:00+00:00')
            collector.round_id = collector.choose_round()
            collector.accept(4, 1, response([product(4, price=200)]), '2026-12-05T02:00:00+00:00')
            with patch.object(collector, 'write_snapshot', side_effect=OSError('disk full')):
                with self.assertRaises(OSError): collector.publish()
            self.assertEqual(path.read_bytes(), before)
            stored = json.loads(collector.db.execute("SELECT row_json FROM published_products WHERE sku='4'").fetchone()[0])
            self.assertEqual(stored['saleJpy'], 100)
            collector.db.close()


if __name__ == '__main__':
    unittest.main()
