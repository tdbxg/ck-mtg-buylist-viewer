import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import refresh_japan_catalog as catalog


class CatalogRefreshTests(unittest.TestCase):
    def test_invalid_archive_preserves_previous_complete_file(self):
        metadata = {'data': [{'type': 'default_cards', 'updated_at': '2026-12-04T00:00:00Z',
                             'jsonl_download_uri': 'https://data.scryfall.io/default.jsonl.gz'}]}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'default.jsonl.gz'; path.write_bytes(b'previous verified archive')
            with patch.object(catalog, 'urlopen', side_effect=[io.BytesIO(json.dumps(metadata).encode()), io.BytesIO(b'truncated gzip')]):
                with self.assertRaises(OSError): catalog.refresh(temp)
            self.assertEqual(path.read_bytes(), b'previous verified archive')
            self.assertFalse((Path(temp) / 'default.download.gz').exists())

    def test_complete_archive_is_validated_and_unchanged_version_reused(self):
        metadata = {'data': [{'type': 'default_cards', 'updated_at': '2026-12-04T00:00:00Z',
                             'jsonl_download_uri': 'https://data.scryfall.io/default.jsonl.gz'}]}
        rows = [{'id': str(i), 'set': 'tst', 'lang': 'en', 'collector_number': str(i), 'finishes': ['nonfoil']} for i in range(1001)]
        raw = gzip.compress(('\n'.join(json.dumps(r) for r in rows) + '\n').encode())
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(catalog, 'urlopen', side_effect=[io.BytesIO(json.dumps(metadata).encode()), io.BytesIO(raw)]):
                catalog.refresh(temp)
            saved = json.loads((Path(temp) / 'default-meta.json').read_text())
            self.assertEqual(saved['cards'], 1001)
            self.assertTrue(saved['validated'])
            with patch.object(catalog, 'urlopen', return_value=io.BytesIO(json.dumps(metadata).encode())) as fetch:
                catalog.refresh(temp)
            self.assertEqual(fetch.call_count, 1)


if __name__ == '__main__': unittest.main()
