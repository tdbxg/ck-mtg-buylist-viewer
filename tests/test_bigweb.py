"""Offline tests: synthetic API responses, no live store requests."""
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse


SPEC = importlib.util.spec_from_file_location('collect_bigweb', Path(__file__).resolve().parents[1] / 'scripts' / 'collect_bigweb.py')
bigweb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bigweb)


def product(identifier, sealed=False, **changes):
    item = {'id': identifier, 'game_id': 1, 'is_box': sealed, 'is_supply': False,
            'name': 'Play Booster BOX (30 packs)' if sealed else 'Example Card',
            'fname': '日本語名', 'price': 1000, 'stock_count': 4,
            'cardset': {'slip': 'WAR_EX', 'web': 'War of the Spark Extra'},
            'language': {'id': 1, 'web': '英語'},
            'condition': {'id': 0 if sealed else 1, 'web': '' if sealed else 'NM', 'name': '' if sealed else 'NM'},
            'comment': '169 special illustration', 'image': 'https://example.invalid/card.jpg'}
    item.update(changes)
    return item


def page(items, number, per_page=2):
    total = len(items)
    count = max(1, (total + per_page - 1) // per_page)
    selected = items[(number - 1) * per_page:number * per_page]
    return bigweb.encoded({'success': True, 'items': selected, 'pagenate': {
        'count': total, 'perPage': per_page, 'pageCount': count, 'page': number,
        'requestedPage': number, 'current': len(selected), 'nextPage': number < count,
        'prevPage': number > 1, 'start': (number - 1) * per_page + 1,
        'end': (number - 1) * per_page + len(selected)}})


class FakeAPI:
    def __init__(self, cards=None, sealed=None):
        self.rows = {'card': [product(i) for i in (1, 2, 3)] if cards is None else cards,
                     'sealed': [product(100, True)] if sealed is None else sealed}
        self.calls = []
        self.hook = None

    def __call__(self, url, timeout):
        query = parse_qs(urlparse(url).query)
        category = 'sealed' if query['is_box'] == ['1'] else 'card'
        number = int(query['page'][0])
        self.calls.append((category, number))
        raw = page(self.rows[category], number)
        return self.hook(category, number, raw) if self.hook else raw


class PartitionAPI:
    """is_box=0 is the mixed catalog; is_box=1 is its sealed subset."""
    def __init__(self):
        self.rows = [product(1, cardset={'id': 10, 'slip': 'SET10'}),
                     product(2, cardset={'id': 10, 'slip': 'SET10'}, language={'id': 2, 'web': '日本語'}),
                     product(3, cardset={'id': 10, 'slip': 'SET10'}),
                     product(4, cardset={'id': 20, 'slip': 'SET20'}),
                     product(100, True, cardset={'id': 30, 'slip': 'SET30'})]
        self.options = {'cardsets': [10, 20, 30], 'lang': [0, 1, 2],
                        'condition': [0, 1, 4], 'rarity': [1, 2], 'colour': [1, 2]}
        self.calls = []
        self.hook = None

    def __call__(self, url, timeout):
        self.calls.append(url)
        if url == bigweb.CATALOG_CONFIG:
            config = {'code': 'mtg', 'cardsets': [{'id': x} for x in self.options['cardsets']],
                      'search_filters': [{'name': key, 'search_filter_options': [{'value': x} for x in values]}
                                         for key, values in self.options.items() if key != 'cardsets']}
            return bigweb.encoded([config])
        query = parse_qs(urlparse(url).query)
        rows = list(self.rows)
        if query['is_box'] == ['1']:
            rows = [row for row in rows if row['is_box']]
        fields = {'cardsets': 'cardset', 'lang': 'language', 'condition': 'condition', 'rarity': 'rarity', 'colour': 'colour'}
        for field, item_key in fields.items():
            if field in query:
                allowed = json.loads(query[field][0])
                rows = [row for row in rows if row.get(item_key, {}).get('id') in allowed]
        raw = page(rows, int(query['page'][0]))
        return self.hook(query, raw) if self.hook else raw


class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.api = PartitionAPI()

    def run_capture(self, max_pages=100, force_new=False):
        collector = bigweb.Collector(self.root, max_pages=max_pages, min_interval=0,
                                    fetch=self.api, sleep=lambda seconds: None)
        try:
            return collector.run(force_new)
        finally:
            collector.close()

    def export(self):
        return json.loads(gzip.decompress((self.root / 'bigweb-complete.json.gz').read_bytes()))

    def test_mixed_root_partition_capture_does_not_double_count_sealed(self):
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete', result['error'])
        data = self.export()
        self.assertEqual(data['meta']['totalCatalogItems'], 5)
        self.assertEqual(data['meta']['categoryCounts'], {'card': 4, 'sealed': 1})
        self.assertTrue(data['meta']['sealedSubsetVerified'])
        self.assertEqual(len(data['items']), 5)
        self.assertEqual(len({row['id'] for row in data['items']}), 5)
        self.assertEqual(result['referenceSealedCount'], 1)
        self.assertEqual(result['catalogProgress']['observedItems'], 5)
        self.assertEqual(sum(category['completedItems'] for category in result['categories']), 5)
        for url in self.api.calls:
            if url != bigweb.CATALOG_CONFIG and 'is_box=0' in url:
                self.assertEqual(parse_qs(urlparse(url).query)['page'], ['1'])

    def test_partition_checkpoint_resumes_without_refetching_config_or_leaves(self):
        first = self.run_capture(max_pages=4)
        self.assertEqual(first['status'], 'pending')
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())
        second = self.run_capture(force_new=True)
        self.assertEqual(second['status'], 'complete', second['error'])
        self.assertEqual(first['snapshotId'], second['snapshotId'])
        self.assertEqual(self.api.calls.count(bigweb.CATALOG_CONFIG), 1)
        filtered = [url for url in self.api.calls if 'cardsets=' in url]
        self.assertEqual(len(filtered), len(set(filtered)))

    def test_unlisted_or_null_cardset_cannot_pass_count_closure(self):
        self.api.rows.append(product(5, cardset={'id': 999, 'slip': 'UNLISTED'}))
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('do not cover parent', result['error'])
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())

    def test_hidden_row_in_single_page_leaf_is_not_complete(self):
        def hide(query, raw):
            body = json.loads(raw)
            if 'cardsets' in query and body['pagenate']['pageCount'] == 1 and body['items']:
                body['items'] = body['items'][:-1]
            return bigweb.encoded(body)
        self.api.hook = hide
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Missing or extra rows', result['error'])
        collector = bigweb.Collector(self.root)
        try:
            self.assertGreater(collector.db.execute('SELECT count(*) FROM partitions WHERE body_gzip IS NOT NULL').fetchone()[0], 1)
        finally:
            collector.close()

    def test_filter_predicate_is_checked_not_only_counts(self):
        def wrong(query, raw):
            body = json.loads(raw)
            if 'cardsets' in query and body['items']:
                body['items'][0]['cardset']['id'] = 999
            return bigweb.encoded(body)
        self.api.hook = wrong
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('violates official partition filter', result['error'])

    def test_failure_keeps_previous_complete_bytes(self):
        first = self.run_capture()
        before = (self.root / 'bigweb-complete.json.gz').read_bytes()
        self.api.rows.append(product(6, cardset={'id': 999, 'slip': 'NEW'}))
        result = self.run_capture(force_new=True)
        self.assertEqual(result['status'], 'retained')
        self.assertEqual(result['lastSuccess']['snapshotId'], first['snapshotId'])
        self.assertEqual((self.root / 'bigweb-complete.json.gz').read_bytes(), before)

    def test_sealed_subset_must_match_exact_ids(self):
        def replace(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['1']:
                body['items'][0]['id'] = 9999
            return bigweb.encoded(body)
        self.api.hook = replace
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('exact subset', result['error'])

    def test_legacy_pending_is_retained_but_not_mixed_into_new_traversal(self):
        legacy = bigweb.Collector(self.root, max_pages=1, min_interval=0,
                                  fetch=FakeAPI(), partition_catalog=False)
        try:
            old = legacy.run()
        finally:
            legacy.close()
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete', result['error'])
        self.assertNotEqual(result['snapshotId'], old['snapshotId'])
        collector = bigweb.Collector(self.root)
        try:
            self.assertEqual(collector.db.execute('SELECT status FROM snapshots WHERE id=?', (old['snapshotId'],)).fetchone()[0], 'rejected')
            self.assertEqual(collector.db.execute('SELECT count(*) FROM pages WHERE snapshot_id=?', (old['snapshotId'],)).fetchone()[0], 1)
        finally:
            collector.close()

    def test_partition_rejects_unlisted_language_bucket(self):
        self.api.rows[1]['language']['id'] = 999
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('do not cover parent', result['error'])

    def test_short_nonleaf_sample_is_evidence_only_not_accepted_products(self):
        def short_sample(query, raw):
            body = json.loads(raw)
            if body['pagenate']['pageCount'] > 1:
                body['items'] = body['items'][:-1]
            return bigweb.encoded(body)
        self.api.hook = short_sample
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete', result['error'])
        self.assertEqual(len(self.export()['items']), 5)
        self.assertEqual(self.export()['meta']['totalCatalogItems'], 5)

    def test_root_count_rechecked_after_all_partitions(self):
        root_calls = 0
        def change_root(query, raw):
            nonlocal root_calls
            body = json.loads(raw)
            if query['is_box'] == ['0'] and 'cardsets' not in query:
                root_calls += 1
                if root_calls > 1:
                    body['pagenate']['count'] = 6
            return bigweb.encoded(body)
        self.api.hook = change_root
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('count changed at final recheck', result['error'])

    def test_global_budget_includes_assets_roots_and_node_queries(self):
        for budget in (1, 2, 3, 4):
            with self.subTest(budget=budget):
                before = len(self.api.calls)
                result = self.run_capture(max_pages=budget)
                self.assertLessEqual(len(self.api.calls) - before, budget)
                self.assertEqual(result['requestsThisRun'], len(self.api.calls) - before)

    def test_disjoint_leaf_duplicate_id_is_rejected(self):
        self.api.rows[-2]['id'] = self.api.rows[0]['id']
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Repeated product ID across disjoint', result['error'])

    def test_official_filter_exhaustion_is_finite_and_rejected(self):
        self.api.rows = [product(i, cardset={'id': 10, 'slip': 'S'},
                                 rarity={'id': 1}, colour={'id': 1}) for i in (1, 2, 3)]
        self.api.options = {field: [10 if field == 'cardsets' else 1] for field in bigweb.FILTER_FIELDS}
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('filters exhausted', result['error'])
        self.assertLessEqual(len(self.api.calls), 10)

    def test_http200_invalid_json_is_retained_but_not_replayed_forever(self):
        self.api.hook = lambda query, raw: b'<html>temporarily unavailable</html>' if 'cardsets' in query else raw
        first = self.run_capture()
        self.assertEqual(first['snapshotState'], 'rejected')
        self.assertIn('Unusable partition response', first['error'])
        collector = bigweb.Collector(self.root)
        try:
            bad = collector.db.execute("SELECT body_gzip FROM partitions WHERE snapshot_id=? AND phase='fetched' AND node_id NOT LIKE '%-root'", (first['snapshotId'],)).fetchone()
            self.assertIn(b'temporarily unavailable', gzip.decompress(bad[0]))
        finally:
            collector.close()
        before = len(self.api.calls)
        self.api.hook = None
        second = self.run_capture()
        self.assertEqual(second['status'], 'complete', second['error'])
        self.assertNotEqual(second['snapshotId'], first['snapshotId'])
        self.assertGreater(len(self.api.calls), before)

    def test_crash_after_last_leaf_commit_recovers_ancestor_closure(self):
        collector = bigweb.Collector(self.root, min_interval=0, fetch=self.api,
                                    sleep=lambda seconds: None)
        original = collector.close_partition_parents
        def power_loss(parent_id):
            pending = collector.db.execute("SELECT count(*) FROM partitions WHERE snapshot_id=? AND source_type='card' AND phase IN ('pending','fetched')", (collector.snapshot_id,)).fetchone()[0]
            root = collector.db.execute("SELECT phase FROM partitions WHERE snapshot_id=? AND node_id='card-root'", (collector.snapshot_id,)).fetchone()
            if parent_id and pending == 0 and root and root[0] == 'split':
                raise KeyboardInterrupt('simulated process termination after leaf commit')
            original(parent_id)
        collector.close_partition_parents = power_loss
        try:
            with self.assertRaises(KeyboardInterrupt):
                collector.run()
            snapshot_id = collector.snapshot_id
        finally:
            collector.close()
        before = len(self.api.calls)
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete', result['error'])
        self.assertEqual(result['snapshotId'], snapshot_id)
        self.assertTrue(all('cardsets=' not in url for url in self.api.calls[before:]))

    def test_sealed_uses_single_page_partitions_not_flat_offsets(self):
        for identifier, cardset in [(101, 10), (102, 20), (103, 30)]:
            self.api.rows.append(product(identifier, True, cardset={'id': cardset, 'slip': 'S'}))
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete', result['error'])
        self.assertEqual(self.export()['meta']['categoryCounts'], {'card': 4, 'sealed': 4})
        for url in self.api.calls:
            if url != bigweb.CATALOG_CONFIG:
                self.assertEqual(parse_qs(urlparse(url).query)['page'], ['1'])
        self.assertGreater(result['sealedReferenceProgress']['discoveredNodes'], 1)

    def test_short_single_page_sealed_leaf_cannot_publish(self):
        for identifier, cardset in [(101, 10), (102, 20), (103, 30)]:
            self.api.rows.append(product(identifier, True, cardset={'id': cardset, 'slip': 'S'}))
        def missing(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['1'] and 'cardsets' in query and body['pagenate']['pageCount'] == 1:
                body['items'] = body['items'][:-1]
            return bigweb.encoded(body)
        self.api.hook = missing
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Missing or extra rows', result['error'])
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.api = FakeAPI()

    def run_capture(self, max_pages=100, force_new=False, **options):
        collector = bigweb.Collector(self.root, max_pages=max_pages, min_interval=0,
                                    fetch=self.api, sleep=lambda seconds: None,
                                    partition_catalog=False, **options)
        try:
            result = collector.run(force_new=force_new)
            return result
        finally:
            collector.close()

    def exported(self):
        return json.loads(gzip.decompress((self.root / 'bigweb-complete.json.gz').read_bytes()))

    def test_budget_resume_force_new_does_not_discard_pending(self):
        first = self.run_capture(max_pages=1)
        self.assertEqual(first['status'], 'pending')
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())
        second = self.run_capture(force_new=True)
        self.assertEqual(second['status'], 'complete')
        self.assertEqual(first['snapshotId'], second['snapshotId'])
        # Once for capture and once for final verification; never fetched again
        # merely because the process resumed.
        self.assertEqual(self.api.calls.count(('card', 1)), 2)
        result = self.exported()
        self.assertEqual(result['meta']['totalCatalogItems'], 4)
        self.assertEqual(result['meta']['categoryCounts'], {'card': 3, 'sealed': 1})
        self.assertTrue(result['meta']['completedAt'])
        self.assertEqual(len(result['items']), 4)
        self.assertEqual(result['stores'][0]['id'], 'bigweb_online')

    def test_source_evidence_hash_and_raw_original_are_private(self):
        self.run_capture()
        collector = bigweb.Collector(self.root)
        try:
            evidence = collector.db.execute('SELECT * FROM pages ORDER BY page LIMIT 1').fetchone()
            raw = gzip.decompress(evidence['body_gzip'])
            self.assertEqual(hashlib.sha256(raw).hexdigest(), evidence['sha256'])
            self.assertIn('169 special illustration', raw.decode())
            self.assertTrue(evidence['captured_at'])
        finally:
            collector.close()
        self.assertNotIn('original', self.exported()['items'][0])

    def test_missing_page_rows_rejected_without_publication(self):
        def missing(category, number, raw):
            data = json.loads(raw)
            if category == 'card' and number == 2:
                data['items'] = []
            return bigweb.encoded(data)
        self.api.hook = missing
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Missing or extra rows', result['error'])
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())

    def test_duplicate_across_pages_rolls_back_page(self):
        self.api.rows['card'][-1] = product(1)
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Repeated product ID', result['error'])
        cards = next(x for x in result['categories'] if x['productType'] == 'card')
        self.assertEqual(cards['completedPages'], 1)
        self.assertEqual(cards['completedItems'], 2)
        collector = bigweb.Collector(self.root)
        try:
            evidence = collector.db.execute('SELECT * FROM failed_pages').fetchone()
            self.assertEqual(evidence['page'], 2)
            raw = gzip.decompress(evidence['body_gzip'])
            self.assertEqual(hashlib.sha256(raw).hexdigest(), evidence['sha256'])
            self.assertEqual(json.loads(raw)['items'][0]['id'], 1)
            self.assertIn('IDs 1', evidence['error'])
        finally:
            collector.close()

    def test_duplicate_inside_page_rejected(self):
        self.api.rows['card'][1] = product(1)
        result = self.run_capture()
        self.assertIn('Duplicate', result['error'])
        self.assertEqual(result['snapshotState'], 'rejected')

    def test_failures_retain_previous_complete_and_stop_without_retry(self):
        good = self.run_capture()
        original = (self.root / 'bigweb-complete.json.gz').read_bytes()
        for status in (401, 403, 429):
            with self.subTest(status=status):
                def failure(category, number, raw):
                    raise HTTPError('https://example.invalid', status, 'stop', {}, None)
                self.api.hook = failure
                before = len(self.api.calls)
                result = self.run_capture(force_new=True)
                self.assertEqual(result['status'], 'retained')
                self.assertEqual(result['lastSuccess']['snapshotId'], good['snapshotId'])
                self.assertEqual(len(self.api.calls), before + 1)
                self.assertEqual((self.root / 'bigweb-complete.json.gz').read_bytes(), original)
        self.api.hook = None
        resumed = self.run_capture(force_new=True)
        self.assertEqual(resumed['snapshotId'], result['snapshotId'])
        self.assertEqual(resumed['status'], 'complete')

    def test_count_change_at_final_recheck_is_not_complete(self):
        calls = 0
        def changed(category, number, raw):
            nonlocal calls
            if category == 'card' and number == 1:
                calls += 1
                if calls > 1:
                    return page([product(i) for i in (1, 2, 3, 4)], 1)
            return raw
        self.api.hook = changed
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('final recheck', result['error'])
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())

    def test_order_change_at_final_recheck_is_not_complete(self):
        calls = 0
        def changed(category, number, raw):
            nonlocal calls
            if category == 'card' and number == 1:
                calls += 1
                if calls > 1:
                    return page([product(i) for i in (2, 1, 3)], 1)
            return raw
        self.api.hook = changed
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('ordering', result['error'])

    def test_only_two_complete_snapshots_retained(self):
        identifiers = [self.run_capture(force_new=True)['snapshotId'] for _ in range(3)]
        collector = bigweb.Collector(self.root)
        try:
            actual = [row[0] for row in collector.db.execute("SELECT id FROM snapshots WHERE status='complete' ORDER BY rowid")]
            self.assertEqual(actual, identifiers[1:])
            self.assertEqual(collector.db.execute('SELECT count(*) FROM products WHERE snapshot_id=?', (identifiers[0],)).fetchone()[0], 0)
        finally:
            collector.close()

    def test_completed_without_force_does_not_fetch(self):
        first = self.run_capture()
        self.api.calls.clear()
        self.assertEqual(self.run_capture()['snapshotId'], first['snapshotId'])
        self.assertEqual(self.api.calls, [])

    def test_wall_clock_default_refresh_at_six_hour_boundary(self):
        current = ['2026-12-04T00:00:00Z']
        first = self.run_capture(timestamp=lambda: current[0])
        self.api.calls.clear()
        current[0] = '2026-12-04T05:59:59+00:00'
        fresh = self.run_capture(timestamp=lambda: current[0])
        self.assertEqual(fresh['snapshotId'], first['snapshotId'])
        self.assertEqual(self.api.calls, [])
        self.assertEqual(fresh['lastSuccess']['nextRefreshAt'], '2026-12-04T06:00:00+00:00')
        current[0] = '2026-12-04T06:00:00+00:00'
        refreshed = self.run_capture(timestamp=lambda: current[0])
        self.assertEqual(refreshed['status'], 'complete')
        self.assertNotEqual(refreshed['snapshotId'], first['snapshotId'])
        self.assertGreater(len(self.api.calls), 0)

    def test_custom_refresh_and_force_override(self):
        current = ['2026-12-04T00:00:00+00:00']
        first = self.run_capture(timestamp=lambda: current[0], refresh_hours=2)
        current[0] = '2026-12-04T01:00:00+00:00'
        self.assertEqual(self.run_capture(timestamp=lambda: current[0], refresh_hours=2)['snapshotId'], first['snapshotId'])
        forced = self.run_capture(timestamp=lambda: current[0], refresh_hours=2, force_new=True)
        self.assertNotEqual(forced['snapshotId'], first['snapshotId'])
        current[0] = '2026-12-04T03:00:00+00:00'
        renewed = self.run_capture(timestamp=lambda: current[0], refresh_hours=2)
        self.assertNotEqual(renewed['snapshotId'], forced['snapshotId'])

    def test_expired_pending_round_is_resumed_without_new_snapshot(self):
        first = self.run_capture(max_pages=1, timestamp=lambda: '2026-12-04T00:00:00+00:00')
        second = self.run_capture(timestamp=lambda: '2026-12-05T00:00:00+00:00')
        self.assertEqual(second['snapshotId'], first['snapshotId'])
        self.assertEqual(second['status'], 'complete')

    def test_timezone_offset_refresh_and_backward_clock_reuse(self):
        first = self.run_capture(timestamp=lambda: '2026-12-04T08:00:00+08:00')
        self.api.calls.clear()
        backward = self.run_capture(timestamp=lambda: '2026-12-03T23:00:00+00:00')
        self.assertEqual(backward['snapshotId'], first['snapshotId'])
        self.assertEqual(self.api.calls, [])
        expired = self.run_capture(timestamp=lambda: '2026-12-04T06:00:00+00:00')
        self.assertNotEqual(expired['snapshotId'], first['snapshotId'])

    def test_invalid_refresh_intervals_are_rejected(self):
        for hours in (0, -1, float('nan'), float('inf')):
            with self.subTest(hours=hours), self.assertRaises(ValueError):
                bigweb.Collector(self.root, refresh_hours=hours)

    def test_supply_preserved_as_private_exclusion_counted_for_pagination(self):
        self.api.rows['card'][1]['is_supply'] = True
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete')
        data = self.exported()
        self.assertEqual(data['meta']['totalCatalogItems'], 4)
        self.assertEqual(data['meta']['excludedCatalogItems'], 1)
        self.assertEqual(data['meta']['publishedItems'], 3)
        self.assertNotIn('2', [row['id'] for row in data['items']])
        collector = bigweb.Collector(self.root)
        try:
            saved = collector.db.execute("SELECT excluded_reason FROM products WHERE product_id='2'").fetchone()
            self.assertEqual(saved[0], 'supply_product')
        finally:
            collector.close()

    def test_retry_is_bounded(self):
        def unavailable(category, number, raw):
            raise HTTPError('https://example.invalid', 503, 'temporarily unavailable', {}, None)
        self.api.hook = unavailable
        result = self.run_capture()
        self.assertEqual(len(self.api.calls), 2)
        self.assertIn('HTTP 503', result['error'])

    def test_wrong_last_page_flag_is_rejected(self):
        raw = json.loads(page(self.api.rows['card'], 2))
        raw['pagenate']['nextPage'] = True
        with self.assertRaisesRegex(bigweb.InconsistentSnapshot, 'Last-page'):
            bigweb.parse_page(bigweb.encoded(raw), 'card', 2)

    def test_missing_middle_page_is_refetched_on_resume(self):
        self.api.rows['card'] = [product(i) for i in range(1, 6)]
        first = self.run_capture(max_pages=4)
        self.assertEqual(first['status'], 'pending')
        collector = bigweb.Collector(self.root)
        try:
            with collector.db:
                collector.db.execute("DELETE FROM pages WHERE product_type='card' AND page=2")
                collector.db.execute("DELETE FROM products WHERE product_type='card' AND page=2")
        finally:
            collector.close()
        self.api.calls.clear()
        second = self.run_capture()
        self.assertEqual(second['snapshotId'], first['snapshotId'])
        self.assertEqual(second['status'], 'complete')
        self.assertEqual(self.api.calls.count(('card', 2)), 1)
        self.assertEqual(len(self.exported()['items']), 6)

    def test_deadline_never_sleeps_or_requests_past_budget(self):
        current = [0.0]
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds)
            current[0] += seconds
        collector = bigweb.Collector(self.root, max_pages=100, max_seconds=.5,
                                    min_interval=1, fetch=self.api,
                                    monotonic=lambda: current[0], sleep=sleep)
        try:
            result = collector.run()
        finally:
            collector.close()
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(len(self.api.calls), 1)
        self.assertEqual(sleeps, [])

    def test_oversized_response_does_not_replace_complete(self):
        self.run_capture()
        previous = (self.root / 'bigweb-complete.json.gz').read_bytes()
        self.api.hook = lambda category, number, raw: b' ' * (bigweb.MAX_RESPONSE + 1)
        result = self.run_capture(force_new=True)
        self.assertEqual(result['status'], 'retained')
        self.assertIn('size limit', result['error'])
        self.assertEqual((self.root / 'bigweb-complete.json.gz').read_bytes(), previous)

    def test_empty_category_still_requires_validated_other_category(self):
        self.api.rows['sealed'] = []
        result = self.run_capture()
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.exported()['meta']['categoryCounts'], {'card': 3, 'sealed': 0})

    def test_wrong_game_rejects_but_not_as_supply_exclusion(self):
        self.api.rows['card'][0]['game_id'] = 2
        result = self.run_capture()
        self.assertEqual(result['snapshotState'], 'rejected')
        self.assertIn('Unexpected game', result['error'])


class NormalizationTests(unittest.TestCase):
    def normalize(self, item, category='card'):
        return bigweb.normalize(item, category, '2026-12-04T00:00:00Z', 'sourcehash')

    def test_official_condition_ids(self):
        for identifier, expected in bigweb.CONDITIONS.items():
            with self.subTest(identifier=identifier):
                row = self.normalize(product(1, condition={'id': identifier, 'web': 'official', 'name': 'NM'}))
                self.assertEqual((row['condition'], row['finish']), expected)
        special = self.normalize(product(1, condition={'id': 900, 'web': '特殊FOIL NM', 'name': 'NM'}))
        self.assertEqual((special['condition'], special['finish']), ('NM', 'special'))
        unknown = self.normalize(product(1, condition={'id': 9999, 'web': 'future'}))
        self.assertEqual((unknown['condition'], unknown['finish'], unknown['foil']), ('unknown', 'unknown', None))

    def test_no_invented_printing_or_timestamp(self):
        row = self.normalize(product(1, language={'id': 9, 'web': 'フランス語'}))
        self.assertEqual(row['collectorNumber'], '')
        self.assertEqual(row['rawSet'], 'WAR_EX')
        self.assertEqual(row['set'], 'WAR_EX')
        self.assertEqual(row['language'], 'フランス語')
        self.assertIsNone(row['sourceUpdatedAt'])
        self.assertEqual(row['comment'], '169 special illustration')
        self.assertEqual(row['sourceProductId'], '1')

    def test_positive_zero_and_missing_quotes_are_distinct(self):
        for price, quantity, status in [(100, 4, 'active'), (0, 4, 'zero_price'),
                                        (100, 0, 'not_buying'), (None, 4, 'unknown')]:
            with self.subTest(status=status):
                row = self.normalize(product(1, price=price, stock_count=quantity))
                self.assertEqual(row['quoteStatus'], status)
                self.assertEqual(row['buyJpy'], price)
                self.assertEqual(row['quantity'], quantity)
                self.assertEqual(row['quantityMeaning'], 'buyQuota')

    def test_sealed_original_units_no_per_pack_conversion(self):
        for name, unit in [('Play Booster BOX (30 packs)', 'box'), ('セット・ブースターBOX', 'box'),
                           ('プレイ・ブースター パック', 'pack'), ('2 BOX セット', 'product'),
                           ('Bundle Gift Edition', 'product'), ('未開封商品', 'product')]:
            with self.subTest(name=name):
                row = self.normalize(product(100, True, name=name, price=18000), 'sealed')
                self.assertEqual(row['unit'], unit)
                self.assertEqual(row['buyJpy'], 18000)
                self.assertEqual((row['condition'], row['finish'], row['foil']), ('unknown', 'unknown', None))



class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.api = PartitionAPI()

    def run_capture(self, max_pages=100, force_new=False, **kwargs):
        collector = bigweb.CoverageCollector(self.root, max_pages=max_pages, min_interval=0,
                                             fetch=self.api, sleep=lambda seconds: None, **kwargs)
        try:
            return collector.run(force_new)
        finally:
            collector.close()

    def export(self):
        return json.loads(gzip.decompress((self.root / 'bigweb-partial.json.gz').read_bytes()))

    def test_scan_finished_is_separate_from_source_complete_and_sealed_not_added(self):
        report = self.run_capture()
        self.assertTrue(report['scanFinished'])
        self.assertFalse(report['complete'])
        self.assertFalse(report['sourceComplete'])
        self.assertNotIn('completedAt', report)
        self.assertEqual((report['reportedItems'], report['observedItems'], report['missingItems']), (5, 5, 0))
        self.assertEqual((report['duplicateItems'], report['conflictingItems']), (0, 0))
        payload = self.export()
        self.assertEqual(payload['meta']['coverage'], 'verifiedPartialDirectory')
        self.assertTrue(payload['meta']['rowsValidated'])
        self.assertEqual(payload['meta']['categoryCounts'], {'card': 4, 'sealed': 1})
        self.assertEqual(len(payload['items']), 5)
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())
        self.assertTrue(all(parse_qs(urlparse(url).query)['sortBy'] == ['id'] for url in self.api.calls))
        first = next(row for row in payload['items'] if row['id'] == '1')
        self.assertEqual(first['sourceProductId'], '1')
        self.assertTrue(first['capturedAt'])
        self.assertEqual(first['quantityMeaning'], 'buyQuota')
        collector = bigweb.CoverageCollector(self.root)
        try:
            page_row = collector.db.execute("SELECT * FROM coverage_pages WHERE source_type='mixed' AND page=1 AND purpose='scan'").fetchone()
            raw = gzip.decompress(page_row['body_gzip'])
            self.assertEqual(first['sourceSha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual(page_row['sha256'], first['sourceSha256'])
        finally:
            collector.close()

    def test_short_page_is_a_gap_and_later_pages_are_still_scanned(self):
        def short(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['0'] and query['page'] == ['1']:
                body['items'] = body['items'][:-1]
            return bigweb.encoded(body)
        self.api.hook = short
        result = self.run_capture()
        self.assertTrue(result['scanFinished'])
        self.assertEqual((result['observedItems'], result['missingItems']), (4, 1))
        self.assertGreater(result['issues']['rowCountGap'], 0)
        self.assertIn('4', {row['id'] for row in self.export()['items']})
        self.assertTrue(any('is_box=0&page=3' in url for url in self.api.calls))

    def test_single_page_59_reported_58_returned_is_honest_partial(self):
        rows = [product(i) for i in range(1, 60)]
        def fake(url, timeout):
            query = parse_qs(urlparse(url).query)
            raw = page(rows if query['is_box'] == ['0'] else [], 1, per_page=100)
            body = json.loads(raw)
            if query['is_box'] == ['0']: body['items'].pop()
            return bigweb.encoded(body)
        self.api = fake
        result = self.run_capture()
        self.assertTrue(result['scanFinished'])
        self.assertEqual((result['reportedItems'], result['observedItems'], result['missingItems']), (59, 58, 1))
        self.assertEqual(result['publishedItems'], 58)
        self.assertFalse(result['sourceComplete'])
        self.assertFalse((self.root / 'bigweb-complete.json.gz').exists())

    def test_resume_keeps_pending_scan_even_when_force_new_is_requested(self):
        first = self.run_capture(max_pages=2)
        self.assertFalse(first['scanFinished'])
        self.assertEqual(first['requestsThisRun'], 2)
        self.assertEqual(first['observedItems'], 3)
        second = self.run_capture(force_new=True)
        self.assertEqual(first['snapshotId'], second['snapshotId'])
        self.assertTrue(second['scanFinished'])
        self.assertEqual(len(self.api.calls), 6)  # four scan pages plus two root rechecks
        self.assertEqual(len(self.export()['items']), 5)

    def test_identical_duplicates_are_deduplicated_and_conflicts_are_quarantined(self):
        for conflicting in (False, True):
            with self.subTest(conflicting=conflicting), tempfile.TemporaryDirectory() as directory:
                api = PartitionAPI()
                def duplicate(query, raw):
                    body = json.loads(raw)
                    if query['is_box'] == ['0'] and query['page'] == ['2']:
                        body['items'][0] = dict(api.rows[1], price=1500 if conflicting else 1000)
                    return bigweb.encoded(body)
                api.hook = duplicate
                collector = bigweb.CoverageCollector(directory, min_interval=0, fetch=api)
                try:
                    result = collector.run()
                    self.assertTrue(result['scanFinished'])
                    self.assertEqual((result['duplicateItems'], result['duplicateObservations']), (1, 1))
                    self.assertEqual(result['conflictingItems'], int(conflicting))
                    data = json.loads(gzip.decompress((Path(directory) / 'bigweb-partial.json.gz').read_bytes()))
                    ids = [row['id'] for row in data['items']]
                    self.assertEqual(len(ids), len(set(ids)))
                    self.assertEqual('2' in ids, not conflicting)
                    if conflicting:
                        self.assertEqual(collector.db.execute("SELECT count(DISTINCT signature) FROM coverage_observations WHERE product_id='2'").fetchone()[0], 2)
                finally:
                    collector.close()

    def test_invalid_row_does_not_hide_valid_siblings_or_later_pages(self):
        def invalid(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['0'] and query['page'] == ['2']:
                body['items'][0]['game_id'] = 2
            return bigweb.encoded(body)
        self.api.hook = invalid
        result = self.run_capture()
        self.assertTrue(result['scanFinished'])
        self.assertEqual(result['invalidItems'], 1)
        ids = {row['id'] for row in self.export()['items']}
        self.assertNotIn('3', ids)
        self.assertTrue({'4', '100'} <= ids)

    def test_invalid_observation_of_existing_id_also_quarantines_the_id(self):
        def invalid(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['0'] and query['page'] == ['2']:
                body['items'][0].update(id=2, game_id=2)
            return bigweb.encoded(body)
        self.api.hook = invalid
        result = self.run_capture()
        self.assertEqual(result['conflictingItems'], 1)
        self.assertNotIn('2', {row['id'] for row in self.export()['items']})

    def test_non_positive_unknown_and_supplies_stay_private_with_counts(self):
        self.api.rows[0]['price'] = 0
        self.api.rows[1]['price'] = None
        self.api.rows[2]['is_supply'] = True
        result = self.run_capture()
        self.assertEqual(result['observedItems'], 5)
        self.assertEqual(result['publishedItems'], 2)
        self.assertEqual(result['exclusions'], {'nonPositiveOrUnknownPrice': 2, 'supply': 1, 'conflicting': 0})
        self.assertEqual({row['id'] for row in self.export()['items']}, {'4', '100'})

    def test_strict_snapshots_and_progress_are_untouched(self):
        old = b'previous strict bytes'
        (self.root / 'bigweb-complete.json.gz').write_bytes(old)
        (self.root / 'bigweb-progress.json').write_text('original strict progress')
        strict = bigweb.Collector(self.root, max_pages=1, min_interval=0, fetch=FakeAPI(), partition_catalog=False)
        try:
            first = strict.run()
            with strict.db:
                strict.db.execute("UPDATE snapshots SET status='rejected' WHERE id=?", (first['snapshotId'],))
            before = [tuple(row) for row in strict.db.execute('SELECT * FROM snapshots')]
        finally:
            strict.close()
        prior_progress = (self.root / 'bigweb-progress.json').read_bytes()
        self.run_capture()
        check = bigweb.CoverageCollector(self.root)
        try:
            self.assertEqual([tuple(row) for row in check.db.execute('SELECT * FROM snapshots')], before)
        finally:
            check.close()
        self.assertEqual((self.root / 'bigweb-complete.json.gz').read_bytes(), old)
        self.assertEqual((self.root / 'bigweb-progress.json').read_bytes(), prior_progress)

    def test_network_error_stops_batch_but_exports_valid_rows_and_can_resume(self):
        def blocked(query, raw):
            if query['is_box'] == ['1']:
                raise HTTPError('https://api.bigweb.co.jp/products', 403, 'denied', {}, None)
            return raw
        self.api.hook = blocked
        first = self.run_capture()
        self.assertFalse(first['scanFinished'])
        self.assertIn('403', first['error'])
        self.assertEqual(first['requestsThisRun'], 2)
        self.assertEqual(first['publishedItems'], 2)
        self.api.hook = None
        second = self.run_capture()
        self.assertEqual(first['snapshotId'], second['snapshotId'])
        self.assertTrue(second['scanFinished'])

    def test_bad_known_page_is_recorded_and_does_not_prevent_remaining_scan(self):
        def bad(query, raw):
            return b'<html>temporary error</html>' if query['is_box'] == ['0'] and query['page'] == ['2'] else raw
        self.api.hook = bad
        result = self.run_capture()
        self.assertTrue(result['scanFinished'])
        self.assertFalse(result['sourceComplete'])
        self.assertEqual(result['progress'][0]['failedPages'], 1)
        self.assertEqual(result['missingItems'], 2)
        collector = bigweb.CoverageCollector(self.root)
        try:
            self.assertIn(b'temporary error', gzip.decompress(collector.db.execute('SELECT body_gzip FROM coverage_failed_attempts').fetchone()[0]))
        finally:
            collector.close()

    def test_invalid_root_retries_fresh_and_keeps_failed_evidence(self):
        self.api.hook = lambda query, raw: b'<html>initial outage</html>'
        first = self.run_capture()
        self.assertFalse(first['scanFinished'])
        self.assertIsNone(first['partialFile'])
        self.api.hook = None
        second = self.run_capture()
        self.assertEqual(first['snapshotId'], second['snapshotId'])
        self.assertTrue(second['scanFinished'])
        collector = bigweb.CoverageCollector(self.root)
        try:
            self.assertEqual(collector.db.execute('SELECT count(*) FROM coverage_failed_attempts').fetchone()[0], 1)
        finally:
            collector.close()

    def test_finished_scan_ttl_previous_partial_and_empty_failed_new_round(self):
        first = self.run_capture()
        previous = (self.root / 'bigweb-partial.json.gz').read_bytes()
        calls = len(self.api.calls)
        again = self.run_capture()
        self.assertEqual(first['snapshotId'], again['snapshotId'])
        self.assertEqual(len(self.api.calls), calls)
        # Start a new round with no usable first page; last public input survives.
        self.api.hook = lambda query, raw: b'not JSON'
        failed = self.run_capture(force_new=True)
        self.assertTrue(failed['retainedPreviousPartial'])
        self.assertEqual((self.root / 'bigweb-partial.json.gz').read_bytes(), previous)
        self.api.hook = None
        next_round = self.run_capture()
        self.assertTrue(next_round['scanFinished'])
        self.assertNotEqual(first['snapshotId'], next_round['snapshotId'])
        self.assertEqual((self.root / 'bigweb-partial-previous.json.gz').read_bytes(), previous)

    def test_reported_count_changes_do_not_extend_scan_forever(self):
        def changed(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['0'] and query['page'] != ['1']:
                body['pagenate']['count'] = 6
                if query['page'] == ['3']:
                    body['items'].append(product(101, cardset={'id': 10, 'slip': 'S'}))
                    body['pagenate']['current'] = 2
            return bigweb.encoded(body)
        self.api.hook = changed
        result = self.run_capture()
        self.assertTrue(result['scanFinished'])
        self.assertIn('sourceCountChanged', result['issues'])
        self.assertLessEqual(len(self.api.calls), 6)
        self.assertFalse(result['sourceComplete'])


    def test_refresh_publishes_candidate_only_until_scan_finished(self):
        first = self.run_capture()
        previous = (self.root / 'bigweb-partial.json.gz').read_bytes()
        self.api.rows[0]['price'] = 1200
        refreshing = self.run_capture(max_pages=1, force_new=True)
        self.assertTrue(refreshing['publicationHeldForRefresh'])
        self.assertEqual(refreshing['publishedSnapshotId'], first['snapshotId'])
        self.assertEqual(refreshing['publicPublishedItems'], 5)
        self.assertEqual(refreshing['candidateItems'], 2)
        self.assertEqual((self.root / 'bigweb-partial.json.gz').read_bytes(), previous)
        candidate = json.loads(gzip.decompress((self.root / refreshing['candidateFile']).read_bytes()))
        self.assertEqual(candidate['meta']['snapshotId'], refreshing['snapshotId'])
        self.assertEqual(candidate['items'][0]['buyJpy'], 1200)
        finished = self.run_capture()
        self.assertTrue(finished['scanFinished'])
        self.assertFalse(finished['retainedPreviousPartial'])
        self.assertEqual(finished['publishedSnapshotId'], refreshing['snapshotId'])
        self.assertEqual(len(self.export()['items']), 5)
        self.assertEqual((self.root / 'bigweb-partial-previous.json.gz').read_bytes(), previous)

    def test_refresh_quarantine_ids_are_available_without_merging_old_quotes(self):
        first = self.run_capture()
        def conflict(query, raw):
            body = json.loads(raw)
            if query['is_box'] == ['0'] and query['page'] == ['2']:
                body['items'][0] = dict(self.api.rows[1], price=1500)
            return bigweb.encoded(body)
        self.api.hook = conflict
        refreshing = self.run_capture(max_pages=3, force_new=True)
        self.assertTrue(refreshing['publicationHeldForRefresh'])
        self.assertEqual(refreshing['publishedSnapshotId'], first['snapshotId'])
        self.assertEqual(refreshing['quarantineProductIds'], ['2'])
        candidate = json.loads(gzip.decompress((self.root / refreshing['candidateFile']).read_bytes()))
        self.assertNotIn('2', {row['id'] for row in candidate['items']})
        finished = self.run_capture()
        self.assertFalse(finished['retainedPreviousPartial'])
        self.assertNotIn('2', {row['id'] for row in self.export()['items']})

    def test_same_run_all_conflicted_removes_previously_published_quote(self):
        self.api.rows = [product(1), product(1), product(1, price=2000)]
        first = self.run_capture(max_pages=2)
        self.assertEqual(first['publishedItems'], 1)
        result = self.run_capture()
        self.assertEqual(result['conflictingItems'], 1)
        self.assertEqual(result['publicPublishedItems'], 0)
        self.assertEqual(self.export()['items'], [])
        self.assertFalse(result['retainedPreviousPartial'])

    def test_per_id_invalid_observation_lookup_uses_covering_index(self):
        collector = bigweb.CoverageCollector(self.root)
        try:
            query = 'EXPLAIN QUERY PLAN SELECT 1 FROM coverage_observations WHERE scan_id=? AND product_id=? AND error IS NOT NULL LIMIT 1'
            plan = ' '.join(row[3] for row in collector.db.execute(query, ('snapshot', '123')))
            self.assertIn('USING COVERING INDEX coverage_observations_scan_product_error', plan)
            self.assertNotIn('SCAN coverage_observations', plan)
        finally:
            collector.close()


    def test_progress_hash_binds_exact_public_bytes_during_initial_and_refresh_runs(self):
        partial_path = self.root / 'bigweb-partial.json.gz'
        first = self.run_capture(max_pages=2)
        self.assertEqual(first['publishedSnapshotSha256'], hashlib.sha256(partial_path.read_bytes()).hexdigest())
        saved = json.loads((self.root / 'bigweb-coverage-progress.json').read_text())
        self.assertEqual(saved['publishedSnapshotSha256'], first['publishedSnapshotSha256'])
        finished = self.run_capture()
        finished_hash = hashlib.sha256(partial_path.read_bytes()).hexdigest()
        self.assertEqual(finished['publishedSnapshotSha256'], finished_hash)
        self.assertNotEqual(finished_hash, first['publishedSnapshotSha256'])
        refreshing = self.run_capture(max_pages=1, force_new=True)
        self.assertTrue(refreshing['retainedPreviousPartial'])
        self.assertEqual(refreshing['publishedSnapshotSha256'], finished_hash)
        self.assertEqual(hashlib.sha256(partial_path.read_bytes()).hexdigest(), finished_hash)
        candidate_hash = hashlib.sha256((self.root / refreshing['candidateFile']).read_bytes()).hexdigest()
        self.assertNotEqual(refreshing['publishedSnapshotSha256'], candidate_hash)

    def test_finished_legacy_progress_gets_hash_without_network_refetch(self):
        self.run_capture()
        progress = self.root / 'bigweb-coverage-progress.json'
        saved = json.loads(progress.read_text()); saved.pop('publishedSnapshotSha256')
        progress.write_text(json.dumps(saved))
        requests = len(self.api.calls)
        refreshed = self.run_capture()
        self.assertEqual(len(self.api.calls), requests)
        self.assertEqual(refreshed['publishedSnapshotSha256'], hashlib.sha256((self.root / 'bigweb-partial.json.gz').read_bytes()).hexdigest())

if __name__ == '__main__':
    unittest.main()
