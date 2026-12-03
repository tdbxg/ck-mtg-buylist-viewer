import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class HareruyaPublicationTests(unittest.TestCase):
    def test_generated_chinese_names_are_published_with_the_price_snapshot(self):
        workflow = (ROOT / ".github/workflows/update-hareruya.yml").read_text()
        additions = re.findall(r"^          git add (.+)$", workflow, re.M)
        paths = sorted(p for p in set(" ".join(additions).split()) if not p.startswith('-'))
        paths = [p + '/snapshot.json.gz' if p == 'japan-data' else p for p in paths]
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)
            git("init")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            # This file was changed by add_hareruya_cn.py but omitted by publication.
            for path in set(paths) | {"hareruya_cn.json.gz"}:
                (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / path).write_text("before")
            obsolete = Path(tmp) / 'japan-data' / 'obsolete.json.gz'
            obsolete.write_text('old shard')
            git("add", ".")
            git("commit", "-m", "baseline")
            for path in set(paths) | {"hareruya_cn.json.gz"}:
                (Path(tmp) / path).write_text("after")
            obsolete.unlink()
            for addition in additions:
                git("add", *addition.split())
            git("diff", "--exit-code")
            git("commit", "-m", "snapshot")
            self.assertEqual(git("show", "HEAD:hareruya_cn.json.gz").stdout, b"after")
            self.assertNotIn(b'obsolete.json.gz', git('ls-tree', '-r', '--name-only', 'HEAD').stdout)
        self.assertIn("python scripts/publish_snapshot.py", workflow)
        self.assertIn("ref: ${{ github.ref }}", workflow)
        self.assertNotIn("--autostash", workflow)
        self.assertNotIn("--force", workflow)
