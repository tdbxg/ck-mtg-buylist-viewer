import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('image_cache', ROOT / 'scripts/cache_card_images.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SID = '85daec42-c0a4-451b-9072-cdc50488657c'
URL = f'https://cards.scryfall.io/normal/front/8/5/{SID}.jpg?1787661669'


class ImageCacheTests(unittest.TestCase):
    def test_exact_print_and_revision(self):
        self.assertTrue(module.image_path(URL, SID).startswith('card-images/' + SID))
        self.assertNotEqual(module.image_path(URL, SID), module.image_path(URL + '1', SID))

    def test_other_print_and_other_hosts_are_rejected(self):
        for url, sid in [(URL, 'a' * 36), (URL.replace('cards.scryfall.io', 'evil.test'), SID),
                         (URL.replace('https:', 'http:'), SID), (URL.replace('/normal/', '/../../'), SID)]:
            with self.assertRaises(ValueError):
                module.image_path(url, sid)
