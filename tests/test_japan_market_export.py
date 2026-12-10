"""Export optimization must preserve strict, deterministic public JSON."""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_japan_market import write, write_items


class MarketExportCompatibilityTests(unittest.TestCase):
    def test_nested_unicode_numeric_keys_and_sequences_keep_exact_json_bytes(self):
        cases = [
            {'meta':{'name':'晴屋 / 日本語', 'value':None}, 'items':[{'a':1.25,'b':False}, {}, []],
             'stores':('CK','晴屋'), 17:[1,2], True:None},
            [{'price':12.5,'proof':{'names':['Alpha','日本語'], 'valid':True}}, None, 'x'],
            [], {}, (1,'x',None), '日本語', 0,
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for index, value in enumerate(cases):
                for suffix in ['json','json.gz']:
                    name=f'{index}.{suffix}';write(name,value,tmp)
                    raw=(Path(tmp)/name).read_bytes()
                    if suffix.endswith('gz'): raw=gzip.decompress(raw)
                    self.assertEqual(raw,json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())

    def test_late_invalid_row_preserves_prior_file_and_removes_temporary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write('public.json.gz',{'items':[{'price':1}]},tmp)
            original=(Path(tmp)/'public.json.gz').read_bytes()
            with self.assertRaises(ValueError):
                write('public.json.gz',{'meta':{'valid':True},'items':[{'price':1},{'price':float('nan')}]},tmp)
            self.assertEqual((Path(tmp)/'public.json.gz').read_bytes(),original)
            self.assertFalse((Path(tmp)/'public.json.gz.tmp').exists())

    def test_streamed_shards_keep_duplicates_order_and_quote_counts(self):
        rows=[{'key':'one','quotes':[{'price':2},{'price':2}]}, {'key':'two','quotes':[]},
              {'key':'one','quotes':[{'price':3}]}]
        with tempfile.TemporaryDirectory() as tmp:
            counts=write_items('shard.json.gz',(row for row in rows),tmp)
            self.assertEqual(counts,(3,3))
            raw=gzip.decompress((Path(tmp)/'shard.json.gz').read_bytes())
            self.assertEqual(raw,json.dumps({'items':rows},ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())


if __name__=='__main__':
    unittest.main()
