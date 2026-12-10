import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from stream_snapshot import snapshot_parts, snapshot_header


class SnapshotStreamTests(unittest.TestCase):
    def write(self, raw, directory):
        path = Path(directory) / 'snapshot.gz'
        path.write_bytes(gzip.compress(raw.encode('utf-8')))
        return path

    def test_nested_unicode_and_numeric_chunk_boundaries(self):
        data = {'items': [{'id': 123456789, 'title': '日本語 " \\', 'nested': [None, True, {'x': -1.25e12}]}],
                'stores': [{'id': 'store'}], 'meta': {'count': 1}}
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(json.dumps(data, ensure_ascii=False), tmp)
            for chunk_size in range(1, 23):
                with self.subTest(chunk_size=chunk_size):
                    parts = list(snapshot_parts(path, chunk_size=chunk_size))
                    self.assertEqual([v for k, v in parts if k == 'item'], data['items'])
            self.assertEqual(snapshot_header(path), {'items_count': 1, 'stores': data['stores'], 'meta': data['meta']})

    def test_empty_items_and_late_metadata_are_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write('{"items":[],"meta":{"ok":true},"stores":[]}', tmp)
            self.assertEqual(snapshot_header(path)['items_count'], 0)

    def test_auxiliary_arrays_are_individually_streamed_with_independent_counts(self):
        data={'ckHareruyaComparisons':[{'name':'日本語','grossJpy':-0.25},{'id':2}],
              'items':[{'id':1}],'meta':{'ok':True}}
        with tempfile.TemporaryDirectory() as tmp:
            path=self.write(json.dumps(data,ensure_ascii=False),tmp)
            for size in range(1,13):
                parts=list(snapshot_parts(path,chunk_size=size,auxiliary_arrays=('ckHareruyaComparisons',)))
                self.assertEqual([v for k,v in parts if k=='ckHareruyaComparisons_item'],data['ckHareruyaComparisons'])
                self.assertIn(('items_count',1),parts)
                self.assertIn(('ckHareruyaComparisons_count',2),parts)
            header=snapshot_header(path,auxiliary_arrays=iter(['ckHareruyaComparisons']))
            self.assertEqual(header,{'items_count':1,'ckHareruyaComparisons_count':2,'meta':{'ok':True}})

    def test_auxiliary_array_corruption_and_event_name_collisions_fail_closed(self):
        bad=['{"items":[],"extra":[null]}','{"items":[],"extra":[{},]}',
             '{"items":[],"extra":[{"id":1,"id":2}]}','{"items":[],"extra":[],"extra":[]}',
             '{"items":[],"extra":[],"extra_count":0}']
        with tempfile.TemporaryDirectory() as tmp:
            for raw in bad:
                with self.subTest(raw=raw),self.assertRaises(ValueError):
                    list(snapshot_parts(self.write(raw,tmp),chunk_size=3,auxiliary_arrays=('extra',)))
            self.assertEqual(snapshot_header(self.write('{"items":[]}',tmp),auxiliary_arrays=('extra',)),{'items_count':0})

    def test_explicit_plain_json_keeps_stream_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'source.json'
            path.write_text('{"items":[{"name":"日本語"}],"meta":{"ok":true}}')
            parts = list(snapshot_parts(path, compressed=False, chunk_size=3))
            self.assertEqual([v for k,v in parts if k=='item'], [{'name':'日本語'}])
            for raw in ['{"items":[]} trailing', '{"items":[{"x":1,"x":2}]}', '{"meta":{}}']:
                path.write_text(raw)
                with self.assertRaises(ValueError): list(snapshot_parts(path, compressed=False, chunk_size=3))

    def test_invalid_documents_fail_after_full_iteration(self):
        invalid = ['{"items":[]', '{"items":[]} trailing', '{"items":[],}',
                   '{"items":[{},]}', '{"items":[null]}', '{"items":{}}',
                   '{"items":[],"items":[]}', '{"meta":{}}', '{"item":{},"items":[]}',
                   '{"items":[{"saleJpy":NaN}]}', '{"items":[{"quantity":Infinity}]}',
                   '{"items":[{"saleJpy":100,"saleJpy":200}]}', '{\u00a0"items":[]}']
        with tempfile.TemporaryDirectory() as tmp:
            for raw in invalid:
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    list(snapshot_parts(self.write(raw, tmp), chunk_size=5))

    def test_retail_declared_rows_must_equal_actual_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            for key in ('rows', 'itemCount'):
                for count in (True, 0, 2, 1.0, '1'):
                    raw = json.dumps({'meta': {'kind': 'retail', key: count}, 'items': [{}]})
                    with self.subTest(key=key, count=count), self.assertRaises(ValueError):
                        snapshot_header(self.write(raw, tmp))
            good = {'meta': {'kind': 'retail', 'rows': 1, 'sourceObservedItems': 9}, 'items': [{}]}
            self.assertEqual(snapshot_header(self.write(json.dumps(good), tmp))['items_count'], 1)


class CardArrayStreamingTests(unittest.TestCase):
    def test_cards_array_stream_preserves_order_and_rejects_late_corruption(self):
        from build_japan_market import read_ck_snapshot
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ck.json.gz'
            rows = [
                {'sku': 1, 'scryfallId': 'a', 'name': 'A', 'foil': None, 'conditions': {'nm_price': 2, 'nm_qty': 0, 'ex_price': 9}, 'cashUsd': None, 'ignored': '🦊'},
                {'sku': 1, 'scryfallId': 'a', 'name': 'A', 'foil': False, 'qtyBuying': 4},
            ]
            data = {'meta': {'generatedAt': '2026-12-06T00:00:00Z'}, 'cards': rows}
            path.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode()))
            parts = list(snapshot_parts(path, array_field='cards', chunk_size=7))
            self.assertEqual([v for k,v in parts if k=='item'], rows)
            actual = read_ck_snapshot(path)
            self.assertEqual(len(actual['cards']), 2)
            self.assertEqual(actual['cards'][0]['conditions'], {'nm_price': 2, 'nm_qty': 0})
            self.assertIsNone(actual['cards'][0]['cashUsd'])
            self.assertNotIn('cashUsd', actual['cards'][1])
            self.assertNotIn('ignored', actual['cards'][0])
            self.assertEqual(actual['meta'], data['meta'])
            # Metadata is not a substitute for a fully validated array.
            path.write_bytes(gzip.compress(b'{"meta":{},"cards":[{"sku":1},bad]}'))
            with self.assertRaises(ValueError):read_ck_snapshot(path)


if __name__ == '__main__':
    unittest.main()
