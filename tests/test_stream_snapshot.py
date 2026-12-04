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


if __name__ == '__main__':
    unittest.main()
