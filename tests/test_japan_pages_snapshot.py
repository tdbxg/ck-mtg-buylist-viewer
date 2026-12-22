import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_japan_market as market


class PagesSnapshot(unittest.TestCase):
    def test_pages_snapshot_never_shadows_a_server_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with patch.object(market, "ROOT", root):
                choose = market.pages_bigweb_snapshot
                self.assertIsNone(choose(root, None, None, None))
                path = root / "japan-bigweb-reviewed.json.gz"
                path.touch()
                self.assertEqual(choose(root, None, None, None), path)
                self.assertIsNone(choose(root / "release", None, None, None))
                self.assertIsNone(choose(root, "complete.gz", None, None))
                self.assertIsNone(choose(root, None, "progress.json", None))
                self.assertEqual(choose(root, None, None, "new.gz"), "new.gz")
