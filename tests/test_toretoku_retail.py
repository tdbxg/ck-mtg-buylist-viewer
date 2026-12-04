import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import collect_toretoku_retail as c

AT = '2026-12-04T17:00:00+00:00'
POLICY_RAW = ('<div class="rankSupplementBlock">MTG（マジック：ザ・ギャザリング）について'
              '<li>ニアミント（NM）→ ランクA</li><li>エクセレント（EX）→ ランクB</li>'
              '<li>プレイド（PLD）→ ランクC</li><li>ヘビープレイド（HPLD）→ランクD</li></div>').encode()
POLICY = c.policy_evidence(POLICY_RAW)


def card(sku='126401jat', grade='A', stock='在庫数:13', title='リスティックの研究', model='PCY-45', lang='日本語', badge='', price='4,270', hidden='3882'):
    return f'''<li><div class="js_cartInsertArea"><p class="name"><a href="{c.ORIGIN}/item/details/34541" title="{title}">short...</a></p>
    <img src="https://imgw.yamatoku-api.jp/a.jpg"><p class="modelNumber">{model}</p><p class="language">{lang}</p>{badge}
    <div class="price"><span class="rankIcon">{grade}</span>{price}<small>円</small></div>
    <p class="stock">{stock}</p><select name="quantity"><option>99</option></select>
    <input class="js_itemId" value="{sku}"><input class="js_notaxPrice" value="{hidden}">
    <input class="js_category" value="MTG/プロフェシー(PCY)"></div></li>'''


def page(cards=None, phase=0, next_page=None, selected=None):
    selected = phase if selected is None else selected
    next_link = f'<a class="js_paginate" href="{c.STARTS[phase]}&amp;page={next_page}" rel="next">Next</a>' if next_page else ''
    return (f'<input name="genre" value="2" checked><input name="stock" value="1" checked>'
            f'<input name="stock" value="1" checked><input name="selectFoil2" value="" checked>'
            f'<input name="selectFoil2" value="{selected}" checked>'
            '<ul class="resultList">' + (card() if cards is None else cards) + '</ul>' + next_link).encode()


class ToretokuRetailTests(unittest.TestCase):
    def parse(self, html=None, phase=0):
        return c.parse_listing(page() if html is None else html, c.STARTS[phase], AT, POLICY)

    def test_visible_tax_inclusive_price_not_analytics_and_exact_stock_not_cart(self):
        row = self.parse()['items'][0]
        self.assertEqual((row['saleJpy'], row['quantity']), (4270, 13))
        self.assertEqual((row['condition'], row['conditionRaw']), ('NM', 'A'))
        self.assertEqual((row['nameJa'], row['name']), ('リスティックの研究', ''))
        self.assertEqual((row['rawSet'], row['collectorNumber'], row['modelNumber']), ('PCY', '45', 'PCY-45'))
        self.assertEqual(row['sourceProductId'], '126401jat')
        self.assertEqual(row['sourceSha256'], c.sha256(page()))

    def test_grade_skus_and_languages_are_not_collapsed(self):
        rows = self.parse(page(card() + card('126401jbt', 'B') + card('126401ect', 'C', lang='英語') + card('126401edt', 'D', lang='英語')))['items']
        self.assertEqual([r['condition'] for r in rows], ['NM', 'PLD', 'PLD', 'PLD'])
        self.assertEqual([r['conditionRaw'] for r in rows], ['A', 'B', 'C', 'D'])
        self.assertEqual(rows[-1]['language'], 'EN')
        self.assertEqual(len({r['sourceProductId'] for r in rows}), 4)

    def test_quantity_zero_unknown_and_availability_are_distinct(self):
        for source, quantity, status in [('在庫数:0', 0, 'out_of_stock'), ('在庫あり', None, 'in_stock'), ('お一人様4枚まで', None, 'unknown'), ('', None, 'unknown'), ('在庫数:1,000', 1000, 'in_stock')]:
            row = self.parse(page(card(stock=source)))['items'][0]
            self.assertEqual((row['quantity'], row['stockStatus']), (quantity, status))

    def test_finish_requires_filter_and_preserves_special_treatment(self):
        self.assertEqual(self.parse()['items'][0]['finish'], 'nonfoil')
        row = self.parse(page(card(title='リスティックの研究(エッチング)', badge='<p class="foil">Foil</p>'), phase=1), phase=1)['items'][0]
        self.assertEqual(row['finish'], 'etched')
        row = self.parse(page(card(title='Primal Surge', lang='英語'), phase=1), phase=1)['items'][0]
        self.assertEqual((row['finish'], row['name']), ('foil', 'Primal Surge'))
        with self.assertRaises(ValueError): self.parse(page(card(badge='<p class="foil">Foil</p>')))
        with self.assertRaises(ValueError): self.parse(page(selected=1))

    def test_unknown_foil_annotation_mana_and_facets_are_not_ordinary_foil(self):
        for annotation in ['マナFoil', 'ファセットFoil', '未知の加工Foil', 'mana foil']:
            row = self.parse(page(card(title='Black Lotus(' + annotation + ')'), phase=1), phase=1)['items'][0]
            self.assertEqual(row['finish'], 'special'); self.assertIsNone(row['foil'])
        for title in ['Black Lotus(Foil)', 'Etched Oracle', 'Primal Surge', 'Mana Drain']:
            row = self.parse(page(card(title=title, lang='英語'), phase=1), phase=1)['items'][0]
            self.assertEqual(row['finish'], 'foil')

    def test_policy_requires_mtg_specific_mapping(self):
        with self.assertRaises(ValueError): c.policy_evidence(POLICY_RAW.replace(b'MTG', b'Pokemon'))
        with self.assertRaises(ValueError): c.policy_evidence(POLICY_RAW.replace(b'(NM)', b'(EX)') if b'(NM)' in POLICY_RAW else POLICY_RAW.replace('（NM）'.encode(), '（EX）'.encode()))
        row = c.parse_listing(page(), c.STARTS[0], AT, None)['items'][0]
        self.assertEqual(row['condition'], 'unknown')

    def test_no_box_or_ambiguous_price_becomes_a_card_quote(self):
        result = self.parse(page(card(model='FRA', title='FRA BOX')))
        self.assertEqual(result['items'], [])
        self.assertEqual(len(result['exclusions']), 1)
        with self.assertRaises(ValueError): self.parse(page(card(price='4,000円 3,000')))
        with self.assertRaises(ValueError): self.parse(page(card() + card()))

    def test_pagination_requires_exact_same_scope_and_complete_page(self):
        cards = ''.join(card(str(n)) for n in range(250))
        result = self.parse(page(cards, next_page=2))
        self.assertEqual(result['nextUrl'], c.STARTS[0] + '&page=2')
        with self.assertRaises(ValueError): self.parse(page(card(), next_page=2))
        with self.assertRaises(ValueError): self.parse(page(cards, next_page=3))
        with self.assertRaises(ValueError): self.parse(page(cards, next_page=2).replace(b'genre=2&stock', b'genre=1&stock'))

    def test_external_and_wrong_filter_urls_rejected(self):
        for url in ['https://evil.example/item', c.STARTS[0].replace('stock=1', 'stock=0'), c.STARTS[0] + '&genre=1', c.STARTS[0].replace('number=250', 'number=9999')]:
            with self.assertRaises(ValueError): c.official_url(url, listing=True)

    def test_resume_refresh_and_absent_sku_not_invented_zero(self):
        with tempfile.TemporaryDirectory() as d:
            requests = []
            def fetch(url):
                requests.append(url)
                return POLICY_RAW if url == c.POLICY_URL else page(card('first')) if 'selectFoil2=0' in url else page(card('foil'), phase=1)
            r = c.collect(d, max_pages=1, min_interval=0, fetch=fetch)
            self.assertEqual(r['status'], 'partial'); self.assertEqual(r['nextUrl'], c.STARTS[1])
            self.assertEqual(requests, [c.POLICY_URL, c.STARTS[0]])
            r = c.collect(d, min_interval=0, fetch=fetch)
            self.assertEqual(r['status'], 'ok'); self.assertEqual(r['items'], 2)
            self.assertEqual(c.collect(d, min_interval=0, fetch=lambda _: self.fail('Fresh snapshot must not request'))['status'], 'fresh')
            state_path = Path(d) / 'toretoku-retail-state.json.gz'
            state = c.read_state(state_path); state['completedAt'] = '2020-01-01T00:00:00Z'; c.save_json(state_path, state)
            def changed(url): return POLICY_RAW if url == c.POLICY_URL else page(card('new')) if url == c.STARTS[0] else page('', phase=1)
            r = c.collect(d, min_interval=0, fetch=changed)
            data = json.loads(gzip.decompress((Path(d) / 'toretoku-retail.json.gz').read_bytes()))
            self.assertEqual(r['items'], 1); self.assertEqual(data['items'][0]['sourceProductId'], 'new')
            self.assertTrue(data['meta']['complete']); self.assertEqual(data['meta']['scope'], 'inStockPublicDirectory')

    def test_403_stops_and_preserves_old_quote_capture_time(self):
        with tempfile.TemporaryDirectory() as d:
            def first(url): return POLICY_RAW if url == c.POLICY_URL else page()
            c.collect(d, max_pages=1, min_interval=0, fetch=first)
            p = Path(d) / 'toretoku-retail.json.gz'; original = json.loads(gzip.decompress(p.read_bytes()))['items'][0]
            attempts = []
            def blocked(url):
                attempts.append(url)
                if url == c.POLICY_URL: return POLICY_RAW
                raise HTTPError(url, 403, 'Forbidden', {}, None)
            result = c.collect(d, min_interval=0, fetch=blocked)
            self.assertEqual(result['status'], 'blocked'); self.assertEqual(attempts, [c.POLICY_URL, c.STARTS[1]])
            saved = json.loads(gzip.decompress(p.read_bytes()))
            self.assertEqual(saved['items'][0]['capturedAt'], original['capturedAt'])
            self.assertEqual(saved['items'][0]['quantity'], original['quantity'])
            self.assertFalse(saved['meta']['complete'])
            self.assertEqual(c.collect(d, min_interval=0, fetch=lambda _: self.fail('Must not retry blocked host'))['status'], 'cooldown')

    def test_parse_failure_keeps_old_page_and_cursor(self):
        with tempfile.TemporaryDirectory() as d:
            c.collect(d, max_pages=1, min_interval=0, fetch=lambda u: POLICY_RAW if u == c.POLICY_URL else page())
            p = Path(d) / 'toretoku-retail.json.gz'; original = json.loads(gzip.decompress(p.read_bytes()))['items']
            r = c.collect(d, min_interval=0, fetch=lambda u: POLICY_RAW if u == c.POLICY_URL else b'<html>maintenance</html>')
            saved = json.loads(gzip.decompress(p.read_bytes()))
            self.assertEqual((r['status'], r['nextUrl']), ('retained', c.STARTS[1]))
            self.assertEqual(saved['items'], original)

    def test_cross_page_duplicate_and_page_count_drift_do_not_claim_complete(self):
        with tempfile.TemporaryDirectory() as d:
            first = page(''.join(card(str(i)) for i in range(250)), next_page=2)
            first += f'<a class="js_paginate" href="{c.STARTS[0]}&amp;page=3">3</a>'.encode()
            def fetch(url):
                if url == c.POLICY_URL: return POLICY_RAW
                if url == c.STARTS[0]: return first
                if url.endswith('page=2'): return page(card('0'))
                return page(card('foil'), phase=1)
            result = c.collect(d, min_interval=0, fetch=fetch)
            data = json.loads(gzip.decompress((Path(d) / 'toretoku-retail.json.gz').read_bytes()))
            self.assertEqual(result['status'], 'ok')
            self.assertTrue(data['meta']['scanFinished']); self.assertFalse(data['meta']['complete'])
            self.assertEqual({x['code'] for x in data['meta']['issues']}, {'repeatedSourceSku', 'sourcePageCountChanged'})

    def test_evidence_pruning_keeps_two_cycles_and_referenced_older_rows(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            hashes = [str(i) * 64 for i in range(1, 6)]
            for directory, suffix in [('evidence', '.html.gz'), ('receipts', '.json')]:
                (out / directory).mkdir()
                for digest in hashes: (out / directory / (digest + suffix)).write_bytes(b'evidence')
                (out / directory / ('user-note' + suffix)).write_bytes(b'keep')
            state = {'cycleHashes': [hashes[0]], 'previousCycleHashes': [hashes[1]],
                     'rows': {'old': {'sourceSha256': hashes[2], 'conditionPolicySha256': hashes[3]}}}
            c.prune_evidence(out, state)
            for directory, suffix in [('evidence', '.html.gz'), ('receipts', '.json')]:
                self.assertEqual({p.name for p in (out / directory).iterdir()}, {h + suffix for h in hashes[:4]} | {'user-note' + suffix})

    def test_gzip_transport_yields_original_html_for_hashing(self):
        from unittest.mock import MagicMock
        response = MagicMock(); response.__enter__.return_value = response
        response.status = 200; response.geturl.return_value = c.STARTS[0]
        response.headers = {'Content-Encoding': 'gzip'}; response.read.return_value = gzip.compress(page())
        opener = MagicMock(); opener.open.return_value = response
        with patch.object(c, 'build_opener', return_value=opener):
            self.assertEqual(c.fetch_html(c.STARTS[0]), page())
            self.assertEqual(opener.open.call_args.args[0].get_header('Accept-encoding'), 'gzip')

    def test_five_distinct_failed_pages_keep_only_two_error_bodies(self):
        with tempfile.TemporaryDirectory() as d:
            c.collect(d, max_pages=1, min_interval=0, fetch=lambda u: POLICY_RAW if u == c.POLICY_URL else page())
            out = Path(d); original = c.read_state(out / 'toretoku-retail-state.json.gz')
            for n in range(5):
                bad = f'<html>dynamic maintenance {n}</html>'.encode()
                c.collect(d, min_interval=0, fetch=lambda u: POLICY_RAW if u == c.POLICY_URL else bad)
            final = c.read_state(out / 'toretoku-retail-state.json.gz')
            self.assertEqual(final['cycleHashes'], original['cycleHashes'])
            self.assertEqual(len(final['failedResponseHashes']), 2)
            self.assertEqual(final['rows'], original['rows'])
            self.assertEqual(len(list((out / 'evidence').glob('*.html.gz'))), 4)  # policy + accepted page + two errors
            self.assertEqual(len(list((out / 'receipts').glob('*.json'))), 1)


if __name__ == '__main__': unittest.main()
