import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from collect_additional_japan import capture, finish_fields, parse_toretoku_page

CAPTURED = '2026-12-04T03:35:17+00:00'


def card(name='Card ABC-1', number='ABC-1', price='1200', language='英語', image='/card.jpg'):
    return f'<li data-modelnumber="{number}" data-language="{language}" data-name="{name}" data-price="{price}" data-rarity="レア" data-pack="Example Set" data-date="2024-06-14"><img alt="Card" src="{image}"></li>'


def page(rows=None, suffix=''):
    return ('<input type="hidden" id="cardtitle" value="mtg"><input type="hidden" id="date" value="2026年12月04日更新">'
            '買取価格 完品・美品でない場合や市場価値がない場合などは減額対象となります。'
            + (card() if rows is None else rows) + suffix).encode()


class AdditionalJapanTests(unittest.TestCase):
    def test_preserves_exact_source_identity_and_distinct_dates(self):
        raw = page()
        result = parse_toretoku_page(raw, CAPTURED)
        row = result['items'][0]
        self.assertEqual(row['id'], hashlib.sha256('Card ABC-1EN'.encode()).hexdigest()[:20])
        self.assertEqual((row['rawSet'], row['collectorNumber'], row['language'], row['buyJpy']), ('ABC', '1', 'EN', 1200))
        self.assertEqual(row['capturedAt'], CAPTURED)
        self.assertEqual(row['sourceUpdatedAtRaw'], '2026年12月04日更新')
        self.assertIsNone(row['sourceUpdatedAt'])
        self.assertEqual(row['cardReleasedAtRaw'], '2024-06-14')
        self.assertEqual(row['sourceSha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(row['image'], 'https://kaitori-toretoku.jp/card.jpg')
        self.assertEqual((row['foil'], row['finish'], row['matchStatus']), (None, 'unknown', 'unmatched'))
        self.assertTrue(result['meta']['completePublicPage'])
        self.assertFalse(result['meta']['completeDirectory'])

    def test_does_not_infer_finish_from_absence_or_special_markers(self):
        cases = {'Card': (None, 'unknown'), 'Card Foil': (True, 'foil'), 'Card Non-Foil': (False, 'nonfoil'),
                 'Card エッチングFoil': (None, 'etched'), 'Card Textured Foil': (None, 'special')}
        for name, expected in cases.items():
            self.assertEqual(finish_fields(name), expected)
        unknown = parse_toretoku_page(page().replace('完品・美品でない場合'.encode(), b''), CAPTURED)['items'][0]
        self.assertEqual(unknown['condition'], 'unknown')

    def test_zero_quotes_accounted_without_fabrication(self):
        result = parse_toretoku_page(page(card() + card(name='Other ABC-2', number='ABC-2', price='0', image='')), CAPTURED)
        self.assertEqual((result['meta']['sourceRows'], result['meta']['validQuotes'], result['meta']['excludedNonPositive']), (2, 1, 1))
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(parse_toretoku_page(page(card(image='')), CAPTURED)['items'][0]['image'], '')

    def test_rejects_retail_or_truncated_or_duplicate_pages(self):
        cases = [b'<h1>MTG retail inventory</h1>', page(''), page(card(price='ask')), page(card(number='unknown')),
                 page(card() + card()), page(suffix='<a rel="next" href="/next">Next</a>'),
                 page(suffix='<a href="?page=2">2</a>')]
        for raw in cases:
            with self.assertRaises(ValueError): parse_toretoku_page(raw, CAPTURED)

    def test_preserves_previous_snapshot_when_new_capture_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            good = capture('toretoku', directory, captured_at=CAPTURED, fetcher=lambda _: (200, page()))
            target = Path(directory) / 'toretoku-latest.json.gz'
            before = target.read_bytes()
            failed = capture('toretoku', directory, fetcher=lambda _: (200, page(card(price='invalid'))))
            self.assertEqual(good['status'], 'ok')
            self.assertEqual(failed['status'], 'failed')
            self.assertEqual(failed['lastSuccessAt'], CAPTURED)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual(len(json.loads(gzip.decompress(before))['items']), 1)

    def test_blocked_source_is_not_retried_and_has_no_quotes(self):
        calls = []
        def blocked(url):
            calls.append(url)
            return 403, b'Forbidden'
        with tempfile.TemporaryDirectory() as directory:
            first = capture('dorasuta', directory, fetcher=blocked)
            second = capture('dorasuta', directory, fetcher=blocked)
            self.assertEqual(first['status'], 'blocked')
            self.assertEqual(second['status'], 'blockedCooldown')
            self.assertFalse(second['requestAttempted'])
            self.assertEqual(len(calls), 1)
            self.assertFalse((Path(directory) / 'dorasuta-latest.json.gz').exists())

    def test_imports_saved_http_block_without_network(self):
        def never(_): raise AssertionError('Network must not run for a saved response')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'saved.html'
            source.write_bytes(b'Forbidden')
            result = capture('dorasuta', directory, source, CAPTURED, 403, fetcher=never)
            self.assertFalse(result['requestAttempted'])
            self.assertEqual((result['status'], result['capturedAt']), ('blocked', CAPTURED))

    def test_accessible_unreviewed_directory_never_fabricates_quotes(self):
        with tempfile.TemporaryDirectory() as directory:
            result = capture('dorasuta', directory, fetcher=lambda _: (200, b'<h1>Buy prices</h1>'))
            self.assertEqual(result['status'], 'adapterRequired')
            self.assertFalse(result['completeDirectory'])
            self.assertFalse((Path(directory) / 'dorasuta-latest.json.gz').exists())


if __name__ == '__main__':
    unittest.main()
