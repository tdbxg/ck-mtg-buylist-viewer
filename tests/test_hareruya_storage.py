"""The growing capture must survive gzip migration without losing progress."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import hareruya_storage as storage
import update_hareruya_prices as legacy
from build_hareruya_opportunities import read_json
from build_japan_market import restore_authoritative_titles
from build_hareruya_frontend_payload import trim_item


class HareruyaStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / 'hareruya_prices.json'
        self.archive = self.root / 'hareruya_prices.json.gz'
        self.payload = {'meta': {'generatedAt': '2026-12-10T08:00:00Z', 'items': 1,
            'catalogRotation': {'cursor': 231, 'seen': [1, 2], 'completedScopes': ['EN:normal']},
            'unknownFutureField': {'unchanged': True}}, 'items': [{
            'productId': '123', 'language': 'EN', 'name': 'Example', 'nameJa': '例',
            'variation': '【EN】【Foil】(123)《Example》[ABC]',
            'buy': {'EN': 111}, 'sale': {'EN': {'NM': 222}}, 'saleStock': {'EN': {'NM': 3}},
            'buyCapturedAt': '2026-12-01T00:00:00Z', 'stale': True,
            'identityEvidence': {'original': ['a', 'b']}}]}
        self.encoded = (json.dumps(self.payload, ensure_ascii=False, indent=3) + '\n\n').encode()

    def test_exact_bytes_and_all_state_survive_roundtrip_with_deterministic_archive(self):
        self.path.write_bytes(self.encoded)
        receipt = storage.archive_capture(self.path)
        first_archive = self.archive.read_bytes()
        self.assertEqual(gzip.decompress(first_archive), self.encoded)
        self.assertEqual(receipt['rawSha256'], hashlib.sha256(self.encoded).hexdigest())
        self.assertEqual(receipt['rawBytes'], len(self.encoded))
        self.assertEqual(receipt['items'], 1)
        self.assertEqual(storage.archive_capture(self.path), receipt)
        self.assertEqual(first_archive, self.archive.read_bytes())
        self.path.unlink()
        self.assertEqual(storage.read_capture(self.path), self.payload)
        storage.prepare(self.path)
        self.assertEqual(self.path.read_bytes(), self.encoded)

    def test_new_working_json_wins_over_old_archive_even_with_explicit_gzip_path(self):
        self.archive.write_bytes(gzip.compress(self.encoded))
        updated = copy.deepcopy(self.payload)
        updated['meta']['catalogRotation']['cursor'] = 300
        updated['items'].append({'productId': '124', 'language': 'JP', 'buy': {'JP': 321}})
        updated['meta']['items'] = 2
        new_bytes = json.dumps(updated).encode()
        self.path.write_bytes(new_bytes)
        for path in (self.path, self.archive):
            self.assertEqual(storage.read_capture(path), updated)
            self.assertEqual(storage.prepare(path)['operation'], 'retainedWorkingJson')
            self.assertEqual(self.path.read_bytes(), new_bytes)
        storage.archive_capture(self.path)
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), new_bytes)

    def test_corrupt_archive_or_json_never_resets_capture_or_overwrites_good_state(self):
        state = self.root / 'hareruya_probe_state.json'
        state.write_text('{"cursor":321,"historicalIds":[1,2,3]}')
        state_bytes = state.read_bytes()
        for bad in (b'not gzip', gzip.compress(self.encoded)[:-3], gzip.compress(b'{broken')):
            with self.subTest(bad=bad[:8]):
                self.archive.write_bytes(bad)
                with self.assertRaises((OSError, EOFError, ValueError)):
                    storage.prepare(self.path)
                self.assertFalse(self.path.exists())
                with patch.object(legacy, 'OUTPUT', self.path):
                    with self.assertRaises((OSError, EOFError, ValueError)):
                        legacy.load_previous()
                self.assertEqual(state.read_bytes(), state_bytes)
        self.archive.write_bytes(gzip.compress(self.encoded))
        old_archive = self.archive.read_bytes()
        for bad in (b'{broken', b'{"meta":{},"items":[]}'):
            self.path.write_bytes(bad)
            for operation in (storage.prepare, storage.archive_capture):
                with self.assertRaises(ValueError): operation(self.path)
            self.assertEqual(self.path.read_bytes(), bad)
            self.assertEqual(self.archive.read_bytes(), old_archive)
        self.path.unlink()
        self.archive.unlink()
        with patch.object(legacy, 'OUTPUT', self.path):
            with self.assertRaises(FileNotFoundError): legacy.load_previous()

    def test_local_capture_and_identity_readers_accept_gzip_only(self):
        self.archive.write_bytes(gzip.compress(self.encoded))
        with patch.object(legacy, 'OUTPUT', self.path):
            self.assertEqual(legacy.load_previous(), self.payload)
        self.assertEqual(read_json(self.path), self.payload)
        light = {'meta': self.payload['meta'], 'items': [trim_item(r) for r in self.payload['items']]}
        restored = restore_authoritative_titles(light, self.path)
        self.assertEqual(restored['items'][0]['variation'], self.payload['items'][0]['variation'])
        self.assertEqual(restored['items'][0]['buy'], self.payload['items'][0]['buy'])
        self.assertFalse(self.path.exists(), 'read-only callers must not materialize or overwrite files')

    def test_strict_storage_contract_rejects_ambiguous_json_and_wrong_metadata(self):
        cases = [self.encoded.replace(b'"items": 1', b'"items": 2'),
                 self.encoded.replace(b'"items": 1', b'"items": true'),
                 self.encoded.replace(b'"generatedAt": "2026-12-10T08:00:00Z"', b'"generatedAt": ""'),
                 self.encoded.replace(b'2026-12-10T08:00:00Z', b'not-a-timestamp'),
                 self.encoded.replace(b'"productId": "123"', b'"productId": "123", "productId": "456"'),
                 self.encoded.replace(b'111', b'NaN'), self.encoded.replace(b'111', b'Infinity')]
        for encoded in cases:
            with self.subTest(encoded=encoded[:40]):
                self.archive.write_bytes(gzip.compress(self.encoded))
                previous_archive = self.archive.read_bytes()
                self.path.write_bytes(encoded)
                with self.assertRaises(ValueError): storage.archive_capture(self.path)
                self.assertEqual(self.archive.read_bytes(), previous_archive)
                self.assertEqual(self.path.read_bytes(), encoded)
                self.path.unlink()
                self.archive.write_bytes(gzip.compress(encoded))
                with self.assertRaises(ValueError): storage.prepare(self.path)
                self.assertFalse(self.path.exists())
        for encoded in cases[-3:]:
            self.archive.write_bytes(gzip.compress(encoded))
            with self.assertRaises(ValueError): storage.read_capture(self.path)

    def test_frontend_builder_reads_gzip_without_changing_capture(self):
        import build_hareruya_frontend_payload as frontend
        self.archive.write_bytes(gzip.compress(self.encoded))
        with patch.object(frontend, 'FAST_PATH', self.root / 'fast.gz'), \
                patch.object(frontend, 'LIGHT_PATH', self.root / 'light.gz'), \
                patch.object(frontend, 'CN_PATH', self.root / 'names.gz'):
            receipt = frontend.build(self.path)
        self.assertEqual(receipt['lightItems'], 1)
        self.assertEqual(receipt['fastItems'], 0)
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), self.encoded)

    def test_git_migration_keeps_runtime_and_only_commits_lossless_archive(self):
        def git(*args):
            return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True).stdout
        git('init')
        git('config', 'user.name', 'Test')
        git('config', 'user.email', 'test@example.invalid')
        self.path.write_bytes(self.encoded)
        git('add', 'hareruya_prices.json')
        git('commit', '-m', 'legacy')
        (self.root / '.gitignore').write_text('/hareruya_prices.json\n')
        storage.archive_capture(self.path)
        git('rm', '--cached', '--ignore-unmatch', 'hareruya_prices.json')
        git('add', '.gitignore', 'hareruya_prices.json.gz')
        git('commit', '-m', 'lossless storage')
        self.assertEqual(git('status', '--porcelain'), b'')
        self.assertEqual(gzip.decompress(git('show', 'HEAD:hareruya_prices.json.gz')), self.encoded)
        self.assertEqual(self.path.read_bytes(), self.encoded)
        self.assertNotIn(b'hareruya_prices.json\n', git('ls-tree', '--name-only', 'HEAD'))

    def test_all_hareruya_modes_prepare_archive_and_preserve_only_public_failure_files(self):
        workflow = (ROOT / '.github/workflows/update-hareruya.yml').read_text()
        steps = workflow.split('      - ')
        prepare = next(s for s in steps if 'id: storage_prepare' in s)
        archive = next(s for s in steps if 'id: storage_archive' in s)
        publish = next(s for s in steps if 'id: publish' in s)
        artifact = next(s for s in steps if 'name: Preserve public capture after failure' in s)
        self.assertNotIn('if:', prepare)
        self.assertNotIn('identity_only', archive)
        self.assertNotIn('catalog_only', archive)
        self.assertIn("steps.storage_prepare.outcome == 'success'", archive)
        self.assertIn("steps.storage_archive.outcome == 'success'", publish)
        self.assertLess(steps.index(prepare), next(i for i,s in enumerate(steps) if 'id: prices' in s))
        self.assertLess(steps.index(archive), steps.index(publish))
        self.assertIn('git rm --cached --ignore-unmatch hareruya_prices.json', publish)
        self.assertIn('git add hareruya_prices.json.gz ', publish)
        self.assertIn('if: failure()', artifact)
        artifact_paths = artifact.split('path: |\n', 1)[1].split('          include-hidden-files:', 1)[0]
        self.assertEqual(artifact_paths.split(), ['hareruya_prices.json.gz', '.cache/hareruya-storage/storage-receipt.json'])
        checkpoint = next(s for s in steps if 'id: catalog_checkpoint' in s)
        checkpoint_upload = next(s for s in steps if 'name: Preserve manual catalog checkpoint before derived builds' in s)
        derived = next(s for s in steps if 'id: opportunities' in s)
        for guard in ('inputs.catalog_only == true', 'inputs.identity_only != true',
                      "steps.prices.outputs.capture_started == 'true'", '!cancelled()'):
            self.assertIn(guard, checkpoint)
        self.assertLess(steps.index(checkpoint), steps.index(checkpoint_upload))
        self.assertLess(steps.index(checkpoint_upload), steps.index(derived))
        self.assertIn("steps.catalog_checkpoint.outcome == 'success'", checkpoint_upload)
        self.assertIn('retention-days: 1', checkpoint_upload)
        checkpoint_paths = checkpoint_upload.split('path: |\n', 1)[1].split('          include-hidden-files:', 1)[0]
        self.assertEqual(checkpoint_paths.split(), ['hareruya_prices.json.gz', '.cache/hareruya-storage/capture-checkpoint-receipt.json'])
        ck = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        self.assertIn('python scripts/hareruya_storage.py prepare', ck)
        self.assertNotIn('hareruya_storage.py archive', ck, 'CK does not modify shared raw prices')
        self.assertNotIn(' hareruya_prices.json ', ck)


if __name__ == '__main__':
    unittest.main()
