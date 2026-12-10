import subprocess
import sys
import tempfile
import unittest
import gzip
import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PublicationTests(unittest.TestCase):
    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, repo, filename, content):
        (repo / filename).write_text(content)
        self.git(repo, "add", filename)
        self.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-m", filename)

    def scenario(self, conflict=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote, ck, other = (root / name for name in ("remote.git", "ck", "other"))
            subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(remote)],
                           check=True, capture_output=True)
            self.git(root, "clone", str(remote), str(ck))
            self.git(ck, "config", "user.name", "Test")
            self.git(ck, "config", "user.email", "test@example.invalid")
            self.commit(ck, "data.txt", "baseline\n")
            self.git(ck, "push", "origin", "main")
            self.git(root, "clone", str(remote), str(other))
            self.commit(ck, "data.txt", "fresh CK sample\n")
            self.commit(other, "data.txt" if conflict else "ui.txt", "other writer\n")
            self.git(other, "push", "origin", "main")
            before = self.git(other, "rev-parse", "HEAD")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/publish_snapshot.py")],
                                    cwd=ck, capture_output=True, text=True)
            self.git(other, "fetch", "origin")
            if conflict:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Publication conflict", result.stdout + result.stderr)
                self.assertEqual(self.git(other, "rev-parse", "origin/main"), before)
            else:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.git(other, "show", "origin/main:data.txt"), "fresh CK sample")
                self.assertEqual(self.git(other, "show", "origin/main:ui.txt"), "other writer")

    def test_advanced_remote_keeps_new_sample_and_other_writer(self):
        self.scenario()

    def test_overlapping_data_conflict_never_overwrites_remote(self):
        self.scenario(conflict=True)

    def test_queued_workflow_checks_out_latest_main(self):
        workflow = (ROOT / ".github/workflows/update-buylist.yml").read_text()
        self.assertIn("ref: main", workflow)

    def test_ck_full_update_is_hourly_without_a_second_scheduler(self):
        workflow = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        schedules = re.findall(r'^    - cron: "([^"]+)"$', workflow, re.M)
        self.assertEqual(schedules, ['20 * * * *'])
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertIn('  group: update-card-kingdom-buylist', workflow)
        self.assertIn('  cancel-in-progress: false', workflow)

    def test_main_page_reports_the_hourly_full_update_cadence(self):
        html = (ROOT / 'index.html').read_text()
        self.assertIn('id="dataRefreshStatus">每小时完整更新', html)
        self.assertNotIn('每6小时完整更新', html)

    def test_ck_update_publishes_only_its_own_outputs(self):
        workflow = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        staged = {name for line in re.findall(r'^          git add (.+)$', workflow, re.M)
                  for name in shlex.split(line)}
        self.assertEqual(staged, {
            'data.json.gz', 'data_fast.json.gz', 'movers.json', 'last_update.json',
            'exports/ck_buylist_top5000.csv', 'exports/ck_buylist_fast_high_recent.csv',
            'exports/ck_buylist_full.csv.gz', 'exports/manifest.json', 'watch/catalog.json.gz',
        })
        self.assertFalse('python scripts/build_hareruya_opportunities.py' in workflow,
                         'CK must not build a competing shared Hareruya snapshot')
        self.assertIn('python -m unittest discover -s tests -q', workflow)
        self.assertIn('CK_NATIVE_CAPTURE_ENABLED:', workflow)
        self.assertIn('fetch-depth: 600', workflow)
        self.assertIn('filter: blob:none', workflow)

    def test_workflow_preserves_concurrent_hareruya_catalog_and_publishes_ck(self):
        workflow = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        staged = [name for line in re.findall(r'^          git add (.+)$', workflow, re.M)
                  for name in shlex.split(line)]
        shared = 'hareruya_opportunity_catalog.json.gz'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote, ck, other = (root / name for name in ('remote.git', 'ck', 'other'))
            subprocess.run(['git', 'init', '--bare', '--initial-branch=main', str(remote)],
                           check=True, capture_output=True)
            self.git(root, 'clone', str(remote), str(ck))
            self.git(ck, 'config', 'user.name', 'Test')
            self.git(ck, 'config', 'user.email', 'test@example.invalid')
            for name in set(staged) | {shared}:
                path = ck / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(gzip.compress(b'baseline') if name.endswith('.gz') else b'baseline')
            self.git(ck, 'add', '.')
            self.git(ck, 'commit', '-m', 'baseline')
            self.git(ck, 'push', 'origin', 'main')
            self.git(root, 'clone', str(remote), str(other))
            (ck / 'data.json.gz').write_bytes(gzip.compress(b'fresh CK capture'))
            if 'python scripts/build_hareruya_opportunities.py\n' in workflow:
                (ck / shared).write_bytes(gzip.compress(b'old shared builder output'))
            self.git(ck, 'add', *staged)
            self.git(ck, 'commit', '-m', 'CK projection')
            (other / shared).write_bytes(gzip.compress(b'new catalog with quote age gates removed'))
            self.commit(other, 'hareruya-opportunities.js', 'new frontend rules\n')
            self.git(other, 'add', shared)
            self.git(other, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                     'commit', '-m', 'preserve new Hareruya catalog')
            self.git(other, 'push', 'origin', 'main')
            expected_catalog = self.git(other, 'rev-parse', 'HEAD:' + shared)
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/publish_snapshot.py')],
                                    cwd=ck, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-2500:])
            self.git(other, 'fetch', 'origin')
            self.assertEqual(self.git(other, 'rev-parse', 'origin/main:' + shared), expected_catalog)
            self.assertEqual(self.git(other, 'show', 'origin/main:hareruya-opportunities.js'),
                             'new frontend rules')
            raw = subprocess.run(['git', '-C', str(other), 'show', 'origin/main:data.json.gz'],
                                 check=True, capture_output=True).stdout
            self.assertEqual(gzip.decompress(raw), b'fresh CK capture')


if __name__ == "__main__":
    unittest.main()
