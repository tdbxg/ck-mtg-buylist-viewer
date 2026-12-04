"""Offline official-directory replay; never contact store websites."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from collect_japan_shops import Capture, collect, discover_bigmagic, index_prints, parse_bigmagic, resolve


SCRIPT = '''function labels(x){switch(x){case"akihabara":return"秋葉原店";case"ikebukuro":return"池袋店";default:return x}}
function banners(x){switch(x){case"akihabara":return[{src:"MTG_NON_FOIL2.png",id:1},{src:"MTG_FOIL2.png",id:901},{src:"Pokemon.png",id:170}];case"ikebukuro":return[{src:"MTG.png",id:1}];default:return[]}}'''


def item(identifier, *, store=10, type_id=1, name='カード/Card', language='英語', price=100, **changes):
    row = {'id': identifier, 'store_id': store, 'type_id': type_id,
           'name': name, 'sub_name': language, 'series': 'ABC', 'rarity': 'R',
           'card_number': '', 'buying_price': price, 'comment': ''}
    row.update(changes)
    return row


def page(rows, slug='akihabara', type_id=1, store=10, finish='nonfoil', empty=None):
    heading = 'Magic The Gathering' + (' Non Foil' if finish == 'nonfoil' else ' Foil' if finish == 'foil' else '')
    props = {'data': rows, 'typeId': str(type_id), 'storeId': store,
             'storePath': f'/{slug}/buyinglist?id={type_id}',
             'isEmpty': not bool(rows) if empty is None else empty, 'currentPage': 0}
    return heading + '<script id="__NEXT_DATA__">' + json.dumps({'props': {'pageProps': props}}) + '</script>'


class BigmagicCollectionTests(unittest.TestCase):
    def test_print_index_drops_large_unused_catalog_fields(self):
        card = {'id': 'one', 'name': 'Card', 'set': 'abc', 'lang': 'en',
                'collector_number': '123', 'finishes': ['nonfoil'],
                'image_uris': {'normal': 'https://example.invalid/normal.jpg', 'png': 'unused'},
                'oracle_text': 'unused rules' * 100000,
                'prices': {'usd': '100'}, 'legalities': {'modern': 'legal'},
                'card_faces': [{'oracle_text': 'unused face' * 100000}]}
        indexed = index_prints([card], {})['abc'][0]
        self.assertEqual(set(indexed), {'id', 'name', 'set', 'collector_number', 'finishes', 'image_uris', '_names'})
        self.assertEqual(indexed['image_uris'], {'normal': 'https://example.invalid/normal.jpg'})
        self.assertLess(len(repr(indexed)), 500)

    def test_compact_print_index_preserves_front_face_and_source_image_fallback(self):
        card = {'id': 'double', 'name': 'Front // Back', 'printed_name': '表 // 裏',
                'set': 'abc', 'lang': 'en', 'collector_number': '9', 'finishes': ['nonfoil'],
                'card_faces': [{'image_uris': {'normal': 'https://example.invalid/front.jpg'}},
                               {'image_uris': {'normal': 'https://example.invalid/back.jpg'}}]}
        row = {'name': '', 'nameJa': '表 // 裏', 'rawSet': 'ABC', 'collectorNumber': '9',
               'foil': False, 'language': 'JP', 'variant': '', 'comment': '',
               'image': 'https://example.invalid/source.jpg'}
        index = index_prints([card], {})
        result = resolve(row, index)
        self.assertEqual((result['scryfallId'], result['matchStatus']), ('double', 'verified'))
        self.assertEqual(result['image'], 'https://example.invalid/front.jpg')
        self.assertEqual(result['sourceImage'], row['image'])
        self.assertNotIn('card_faces', index['abc'][0])
        # Keep the existing root-image precedence, including missing normal size.
        card['image_uris'] = {'small': 'https://example.invalid/small.jpg'}
        self.assertEqual(resolve(row, index_prints([card], {}))['image'], row['image'])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.evidence = self.root / 'replay'; self.evidence.mkdir()
        (self.evidence / 'shops-home.js').write_text(SCRIPT)
        self.write('akihabara', 1, page([item(1, language='日・英')]))
        self.write('akihabara', 901, page([], type_id=901, finish='foil'))
        self.write('ikebukuro', 1, page([], slug='ikebukuro', store=20, finish='unknown'))
        self.output = self.root / 'extra.json.gz'

    def write(self, slug, type_id, html):
        (self.evidence / f'bigmagic-{slug}-{type_id}.html').write_text(html)

    def run_capture(self, **changes):
        with contextlib.redirect_stdout(io.StringIO()):
            return collect(from_dir=self.evidence, input_dir=self.root, output=self.output,
                           print_index={}, only_bigmagic=True, **changes)

    def test_discovery_follows_only_linked_mtg_banners(self):
        found = discover_bigmagic(SCRIPT)
        self.assertEqual([(x['store'], x['typeId']) for x in found],
                         [('bigmagic', '1'), ('bigmagic', '901'), ('bigmagic_ikebukuro', '1')])
        self.assertNotIn('/ikebukuro/buyinglist?id=901', [x['path'] for x in found])
        self.assertNotIn('170', [x['typeId'] for x in found])

    def test_replay_full_embedded_array_not_only_first_visible_page(self):
        self.write('akihabara', 1, page([item(i) for i in range(1, 151)]))
        result = self.run_capture()
        self.assertEqual(len(result['items']), 150)
        self.assertTrue(result['meta']['complete'])
        self.assertEqual(result['meta']['networkRequests'], 0)
        self.assertEqual(result['stores'][0]['catalogItems'], 150)

    def test_explicit_empty_scope_is_complete_not_network_failure(self):
        result = self.run_capture()
        store = next(x for x in result['stores'] if x['id'] == 'bigmagic_ikebukuro')
        self.assertEqual(store['coverageStatus'], 'officialEmpty')
        self.assertEqual(store['status'], 'ok')
        self.assertTrue(store['scopeComplete'])
        self.assertEqual(store['rows'], 0)
        self.assertEqual(store['scopes'][0]['status'], 'officialEmpty')

    def test_foil_and_independent_store_do_not_mix_prices(self):
        self.write('akihabara', 901, page([item(2, type_id=901, price=300)], type_id=901, finish='foil'))
        self.write('ikebukuro', 1, page([item(1, store=20, price=900)], slug='ikebukuro', store=20, finish='unknown'))
        result = self.run_capture()
        foil = next(x for x in result['items'] if x.get('sourceListId') == '901')
        other = next(x for x in result['items'] if x['store'] == 'bigmagic_ikebukuro')
        self.assertEqual((foil['finish'], foil['foil'], foil['buyJpy']), ('foil', True, 300))
        self.assertEqual((other['finish'], other['foil'], other['buyJpy']), ('unknown', None, 900))
        self.assertEqual(len(result['items']), 4)

    def test_failed_scope_retains_only_its_previous_rows(self):
        self.write('akihabara', 901, page([item(2, type_id=901, price=300)], type_id=901, finish='foil'))
        self.run_capture()
        self.write('akihabara', 1, page([item(1, language='日・英', price=200)]))
        self.write('akihabara', 901, '<html>gateway error</html>')
        result = self.run_capture()
        self.assertTrue(result['meta']['complete'])
        self.assertFalse(result['meta']['currentFetchComplete'])
        self.assertEqual(result['meta']['retainedScopes'], ['bigmagic:901'])
        self.assertEqual(next(x for x in result['items'] if x['sourceListId'] == '901')['buyJpy'], 300)
        self.assertTrue(all(x['buyJpy'] == 200 for x in result['items'] if x['sourceListId'] == '1'))

    def test_new_unavailable_scope_does_not_claim_complete(self):
        self.write('ikebukuro', 1, '<html>broken</html>')
        result = self.run_capture()
        self.assertFalse(result['meta']['complete'])
        self.assertEqual(result['meta']['unavailableScopes'], ['bigmagic_ikebukuro:1'])
        self.assertEqual(len(result['items']), 2)

    def test_official_empty_clears_outdated_quotes_but_failure_does_not(self):
        self.run_capture()
        self.write('akihabara', 1, page([]))
        result = self.run_capture()
        self.assertEqual(result['items'], [])
        self.assertTrue(result['meta']['complete'])

    def test_wrong_store_or_type_and_repeated_ids_are_rejected(self):
        for html in [page([item(1, store=20)]), page([item(1, type_id=901)]),
                     page([item(1), item(1)]), page([], empty=False)]:
            with self.subTest(html=html), self.assertRaises(ValueError):
                parse_bigmagic(html)

    def test_nonpositive_and_supply_rows_are_private_exclusions(self):
        self.write('akihabara', 1, page([item(1), item(2, price=0), item(3, price=-1), item(4, rarity='Supply')]))
        result = self.run_capture()
        self.assertEqual(len(result['items']), 1)
        scope = result['stores'][0]['scopes'][0]
        self.assertEqual(scope['catalogItems'], 4)
        self.assertEqual(scope['exclusions'], {'nonCardSupply': 1, 'nonPositivePrice': 2})

    def test_replay_hash_mismatch_preserves_previous_scope(self):
        self.run_capture()
        (self.evidence / 'bigmagic-catalogs.json').write_text(json.dumps({'catalogs': [
            {'url': 'https://stores.bigmagic.net/akihabara/buyinglist?id=1',
             'file': 'bigmagic-akihabara-1.html', 'sha256': 'incorrect'}]}))
        result = self.run_capture()
        self.assertEqual(len(result['items']), 2)
        self.assertEqual(result['meta']['retainedScopes'], ['bigmagic:1'])

    def test_unselected_prior_stores_and_unknown_finishes_are_preserved(self):
        original = {'stores': [{'id': 'other', 'name': 'Existing'}], 'items': [{'id': 'old', 'store': 'other', 'foil': None}]}
        self.output.write_bytes(gzip.compress(json.dumps(original).encode()))
        result = self.run_capture()
        self.assertIn(original['items'][0], result['items'])
        self.assertIn(original['stores'][0], result['stores'])

    def test_additional_curated_snapshot_keeps_explicit_unknown_finish(self):
        extra = {'meta': {'completePublicPage': True, 'completeDirectory': False},
                 'stores': [{'id': 'toretoku', 'status': 'ok'}],
                 'items': [{'id': 't1', 'store': 'toretoku', 'foil': None, 'finish': 'unknown', 'buyJpy': 100}]}
        path = self.root / 'toretoku.json.gz'; path.write_bytes(gzip.compress(json.dumps(extra).encode()))
        result = self.run_capture(additional_snapshot=[path])
        self.assertIn(extra['items'][0], result['items'])
        self.assertFalse(result['meta']['additionalSources'][0]['meta']['completeDirectory'])

    def test_request_budget_stops_without_an_unbounded_retry(self):
        calls = []
        capture = Capture(fetch=lambda url: calls.append(url) or b'ok', min_interval=0, max_requests=1)
        capture.get('https://example.invalid/one', 'one.html')
        with self.assertRaises(ValueError): capture.get('https://example.invalid/two', 'two.html')
        self.assertEqual(len(calls), 1)

    def test_missing_additional_snapshot_keeps_previous_quotes(self):
        prior = {'stores': [{'id': 'toretoku', 'status': 'ok'}],
                 'items': [{'id': 'old', 'store': 'toretoku', 'foil': None, 'buyJpy': 300}]}
        self.output.write_bytes(gzip.compress(json.dumps(prior).encode()))
        result = self.run_capture(additional_snapshot=[self.root / 'missing.json.gz'])
        self.assertIn(prior['items'][0], result['items'])
        self.assertFalse(result['meta']['currentFetchComplete'])
        self.assertEqual(result['meta']['additionalSources'][0]['status'], 'retained')

    def test_blocked_additional_store_is_preserved_without_inventing_quotes(self):
        extra = {'meta': {'completeDirectory': False},
                 'stores': [{'id': 'dorasuta', 'name': 'Dragon Star', 'status': 'blocked', 'httpStatus': 403}],
                 'items': []}
        path = self.root / 'blocked.json'; path.write_text(json.dumps(extra))
        result = self.run_capture(additional_snapshot=[path])
        self.assertEqual(next(x for x in result['stores'] if x['id'] == 'dorasuta')['status'], 'blocked')
        self.assertFalse(any(row['store'] == 'dorasuta' for row in result['items']))

    def test_failed_additional_refresh_does_not_look_like_fresh_snapshot(self):
        extra = {'meta': {'completePublicPage': True, 'capturedAt': '2026-12-01T00:00:00Z'},
                 'stores': [{'id': 'toretoku', 'status': 'ok', 'capturedAt': '2026-12-01T00:00:00Z'}],
                 'items': [{'id': 't1', 'store': 'toretoku', 'buyJpy': 100, 'foil': None, 'capturedAt': '2026-12-01T00:00:00Z'}]}
        path = self.root / 'toretoku-latest.json.gz'; path.write_bytes(gzip.compress(json.dumps(extra).encode()))
        for status in ('failed', 'blocked', 'blockedCooldown'):
            with self.subTest(status=status):
                (self.root / 'toretoku-status.json').write_text(json.dumps({'status': status, 'reason': 'HTTP 403', 'lastAttemptAt': '2026-12-04T00:00:00Z'}))
                result = self.run_capture(additional_snapshot=[path])
                store = next(x for x in result['stores'] if x['id'] == 'toretoku')
                self.assertEqual(store['status'], 'retained')
                self.assertEqual(store['error'], 'HTTP 403')
                self.assertEqual(store['checkedAt'], '2026-12-04T00:00:00Z')
                self.assertEqual(store['capturedAt'], '2026-12-01T00:00:00Z')
                self.assertEqual(next(x for x in result['items'] if x['store'] == 'toretoku')['capturedAt'], '2026-12-01T00:00:00Z')
                self.assertFalse(result['meta']['currentFetchComplete'])
                self.assertIn('toretoku', result['meta']['retainedScopes'])


if __name__ == '__main__':
    unittest.main()
