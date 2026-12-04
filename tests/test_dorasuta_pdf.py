import copy
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import collect_dorasuta_pdf as pdf

OLD = '2026-12-04T05:27:20+00:00'
NOW = '2026-12-04T07:00:00+00:00'
LATER = '2026-12-04T08:00:00+00:00'


def fixture():
    files = {'261203 MTG.pdf': b'%PDF-1.7\nreviewed fixture', 'notice.txt': b'NM nonfoil; displayed language; customer cap 4'}
    row = {'file': '261203 MTG.pdf', 'page': 1, 'row': 1, 'col': 1, 'rawName': '(TST)Example(0001)',
           'name': 'Example', 'nameJa': '', 'rawSet': 'TST', 'collectorNumber': '0001',
           'language': 'EN', 'finish': 'nonfoil', 'condition': 'NM', 'buyJpy': 100,
           'visualVerified': True, 'perCustomerLimit': 4}
    doc = {'file': row['file'], 'sha256': pdf.digest(files[row['file']]),
           'capturedAt': OLD, 'sourceUrl': 'https://www.dropbox.com/example.pdf?dl=1',
           'sourceDocumentDate': '2026-12-03', 'sourceUpdatedAtRaw': '12/03 更新版',
           'pages': 1, 'pagesReviewed': [1], 'expectedCellsPerPage': {'1': 1},
           'expectedPositions': [{'page': 1, 'row': 1, 'col': 1}],
           'expectedCells': 1, 'reviewedCells': 1, 'expectedQuotes': 1, 'reviewedQuotes': 1,
           'rows': [row], 'skippedCells': [], 'perCustomerLimit': 4}
    manifest = {'schemaVersion': 1, 'storeId': pdf.STORE, 'storeName': 'Official store', 'reviewedAt': NOW,
                'officialStoreUrl': 'https://dorasuta.jp/shop/detail?scd=20',
                'folderUrl': 'https://www.dropbox.com/scl/fo/official/folder?rlkey=public&dl=0',
                'disclaimer': {'file': 'notice.txt', 'sha256': pdf.digest(files['notice.txt']), 'capturedAt': OLD},
                'documents': [doc]}
    return manifest, files


def archive(files, prefix='public folder/'):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as zipped:
        for name, raw in files.items(): zipped.writestr(prefix + name, raw)
    return stream.getvalue()


def setup(root, manifest, files):
    originals = root / 'originals'; originals.mkdir()
    for name, raw in files.items(): (originals / name).write_bytes(raw)
    reviewed = root / 'reviewed.json'; reviewed.write_text(json.dumps(manifest))
    return originals, reviewed, root / 'output'


def snapshot(directory):
    return json.loads(gzip.decompress((directory / pdf.SNAPSHOT).read_bytes()))


def index():
    return {'tst': [{'id': 'exact-print', 'name': 'Example', 'collector_number': '1',
                     'finishes': ['nonfoil', 'foil'], '_names': {'example'},
                     'image_uris': {'normal': 'https://example.test/exact.jpg'}}]}


class DorasutaPdfTests(unittest.TestCase):
    def test_replay_keeps_original_capture_date_and_limit_is_not_stock(self):
        manifest, files = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            originals, reviewed, out = setup(Path(tmp), manifest, files)
            def forbidden(_): raise AssertionError('Offline replay cannot use network')
            state = pdf.collect(out, reviewed, from_dir=originals, fetch=forbidden, at=NOW, print_index=index())
            self.assertEqual((state['status'], state['networkRequests']), ('ok', 0))
            data = snapshot(out); row = data['items'][0]
            self.assertEqual((row['capturedAt'], row['sourceDocumentDate']), (OLD, '2026-12-03'))
            self.assertEqual(row['perCustomerLimit'], 4); self.assertIsNone(row['quantity'])
            self.assertEqual((row['matchStatus'], row['scryfallId']), ('verified', 'exact-print'))
            self.assertFalse(data['meta']['completeDirectory']); self.assertFalse(data['meta']['complete'])
            self.assertEqual(data['stores'][0]['coverageStatus'], 'publicPdfFiles')
            self.assertEqual((row['sourceFile'], row['sourcePage'], row['sourceRow'], row['sourceCol']), ('261203 MTG.pdf', 1, 1, 1))

    def test_live_verified_archive_updates_acquisition_time_but_not_document_date(self):
        manifest, files = fixture(); calls = []
        with tempfile.TemporaryDirectory() as tmp:
            _, reviewed, out = setup(Path(tmp), manifest, files)
            def fetch(url): calls.append(url); return archive(files)
            state = pdf.collect(out, reviewed, fetch=fetch, at=NOW, print_index={})
            self.assertEqual(state['status'], 'ok'); self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0].endswith('dl=1'))
            row = snapshot(out)['items'][0]
            self.assertEqual(row['capturedAt'], NOW); self.assertEqual(row['sourceDocumentDate'], '2026-12-03')
            self.assertIsNone(row['sourceUpdatedAt'])

    def test_changed_added_missing_pdf_and_disclaimer_retain_exact_previous_bytes(self):
        manifest, original = fixture()
        cases = [{**original, '261203 MTG.pdf': b'%PDF-1.7 new price'},
                 {**original, '261204 New MTG.pdf': b'%PDF-1.7 new list'},
                 {'notice.txt': original['notice.txt']},
                 {**original, 'notice.txt': b'changed policy'},
                 {'261203 MTG.pdf': original['261203 MTG.pdf']}]
        with tempfile.TemporaryDirectory() as tmp:
            originals, reviewed, out = setup(Path(tmp), manifest, original)
            pdf.collect(out, reviewed, from_dir=originals, at=NOW, print_index={})
            before = (out / pdf.SNAPSHOT).read_bytes()
            for files in cases:
                with self.subTest(files=sorted(files)):
                    state = pdf.collect(out, reviewed, fetch=lambda _: archive(files), at=LATER, print_index={})
                    self.assertEqual(state['status'], 'reviewRequired')
                    self.assertEqual(state['lastSuccessAt'], OLD)
                    self.assertEqual((out / pdf.SNAPSHOT).read_bytes(), before)

    def test_403_stops_after_one_request_and_cooldown_does_not_retry(self):
        manifest, files = fixture(); calls = []
        with tempfile.TemporaryDirectory() as tmp:
            originals, reviewed, out = setup(Path(tmp), manifest, files)
            pdf.collect(out, reviewed, from_dir=originals, at=NOW, print_index={})
            before = (out / pdf.SNAPSHOT).read_bytes()
            def blocked(url): calls.append(url); raise HTTPError(url, 403, 'Forbidden', {}, None)
            first = pdf.collect(out, reviewed, fetch=blocked, at=NOW, print_index={})
            second = pdf.collect(out, reviewed, fetch=blocked, at=LATER, print_index={})
            self.assertEqual(first['httpStatus'], 403); self.assertEqual(first['status'], 'retained')
            self.assertFalse(second['requestAttempted']); self.assertEqual(len(calls), 1)
            self.assertEqual((out / pdf.SNAPSHOT).read_bytes(), before)

    def test_failed_initial_fetch_does_not_create_empty_snapshot(self):
        manifest, files = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            _, reviewed, out = setup(Path(tmp), manifest, files)
            state = pdf.collect(out, reviewed, fetch=lambda _: b'not zip', at=NOW, print_index={})
            self.assertEqual(state['status'], 'error'); self.assertFalse((out / pdf.SNAPSHOT).exists())

    def test_unreviewed_or_incomplete_grid_is_rejected_before_network(self):
        original, files = fixture()
        mutations = [lambda d: d['rows'][0].update(visualVerified=False),
                     lambda d: d.update(rows=[]),
                     lambda d: d['rows'].append(dict(d['rows'][0])),
                     lambda d: d['rows'][0].update(sourcePage=2),
                     lambda d: d['rows'][0].update(sourceSha256='f' * 64),
                     lambda d: d.update(expectedPositions=[]),
                     lambda d: d.update(pagesReviewed=[])]
        for mutate in mutations:
            manifest = copy.deepcopy(original); mutate(manifest['documents'][0]); calls = []
            with tempfile.TemporaryDirectory() as tmp:
                _, reviewed, out = setup(Path(tmp), manifest, files)
                def fetch(url): calls.append(url); return archive(files)
                state = pdf.collect(out, reviewed, fetch=fetch, at=NOW, print_index={})
                self.assertEqual(state['status'], 'error'); self.assertFalse(calls)

    def test_wrong_reviewed_hash_never_admits_quotes(self):
        manifest, files = fixture(); manifest['documents'][0]['sha256'] = 'f' * 64
        with tempfile.TemporaryDirectory() as tmp:
            originals, reviewed, out = setup(Path(tmp), manifest, files)
            state = pdf.collect(out, reviewed, from_dir=originals, at=NOW, print_index={})
            self.assertEqual(state['status'], 'reviewRequired'); self.assertFalse((out / pdf.SNAPSHOT).exists())

    def test_skipped_cell_with_reason_accounts_for_grid_without_inventing_quote(self):
        manifest, _ = fixture(); doc = manifest['documents'][0]
        doc.update(expectedCells=2, expectedQuotes=2, expectedCellsPerPage={'1': 2})
        pos = {'page': 1, 'row': 1, 'col': 2}; doc['expectedPositions'].append(pos)
        doc['skippedCells'] = [{**pos, 'reason': 'unreadable identity', 'buyJpy': 500}]
        pdf.validate_manifest(manifest)
        data = pdf.make_snapshot(manifest, {}, NOW, replay=True)
        self.assertEqual((len(data['items']), data['meta']['skippedCells']), (1, 1))
        doc['skippedCells'][0].pop('reason')
        with self.assertRaises(ValueError): pdf.validate_manifest(manifest)

    def test_four_grades_preserve_raw_condition_and_distinct_quote_ids(self):
        manifest, _ = fixture(); doc = manifest['documents'][0]; row = doc['rows'][0]
        doc['rows'] = [{**row, 'condition': grade, 'buyJpy': price, 'perCustomerLimit': None}
                       for grade, price in [('NM', 1000), ('SP', 800), ('MP', 600), ('HP', 300)]]
        doc.update(expectedQuotes=4, reviewedQuotes=4, perCustomerLimit=None)
        pdf.validate_manifest(manifest)
        rows = pdf.make_snapshot(manifest, index(), NOW, replay=True)['items']
        self.assertEqual([r['condition'] for r in rows], ['NM', 'PLD', 'PLD', 'PLD'])
        self.assertEqual([r['conditionRaw'] for r in rows], ['NM', 'SP', 'MP', 'HP'])
        self.assertEqual(len({r['sourceProductId'] for r in rows}), 4)
        self.assertTrue(all(r['quantity'] is None and r['perCustomerLimit'] is None for r in rows))

    def test_conflicts_unknowns_and_manual_unverified_rows_cannot_be_upgraded(self):
        manifest, _ = fixture(); base = pdf.make_snapshot(manifest, {}, NOW, replay=True)['items'][0]
        mutations = [{'sourceConflict': 'label/image conflict'}, {'identityUnverified': True},
                     {'exactMatchEligible': False}, {'matchStatus': 'identityUnverified'},
                     {'matchStatus': 'variantUnverified'}, {'matchStatus': 'sourceConflict'},
                     {'language': 'unknown'}, {'finish': 'unknown'}, {'finish': 'etched'},
                     {'condition': 'unknown'}, {'collectorNumber': ''}, {'name': 'Wrong name'},
                     {'collectorNumber': '2'}, {'rawSet': 'OTHER'}]
        for patch in mutations:
            with self.subTest(patch=patch):
                result = pdf.resolve_strict({**base, **patch, 'scryfallId': 'stale'}, index())
                self.assertFalse(result['identityResolved']); self.assertNotEqual(result['matchStatus'], 'verified')
                self.assertNotIn('scryfallId', result)
                for k in ('language', 'finish', 'condition'):
                    if k in patch: self.assertEqual(result[k], patch[k])

    def test_unknown_finish_is_not_inferred_from_nonfoil_only_catalog(self):
        manifest, _ = fixture(); doc = manifest['documents'][0]
        doc['rows'][0].update(finish='unknown', language='unknown', exactMatchEligible=False)
        row = pdf.make_snapshot(manifest, index(), NOW, replay=True)['items'][0]
        self.assertIsNone(row['foil']); self.assertEqual(row['finish'], 'unknown'); self.assertEqual(row['language'], 'unknown')
        self.assertNotEqual(row['matchStatus'], 'verified')

    def test_japanese_aliases_still_require_number_names_and_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); cat = root / 'catalog.jsonl'
            card = {'id': 'print', 'lang': 'en', 'set': 'tst', 'name': 'Example', 'collector_number': '1',
                    'finishes': ['nonfoil'], 'image_uris': {'normal': 'https://example.test/image.jpg'}}
            cat.write_text(json.dumps(card) + '\n')
            (root / 'hareruya_prices_light.json.gz').write_bytes(gzip.compress(json.dumps({'items': [{'name': 'Example', 'nameJa': '実例'}]}).encode()))
            manifest, _ = fixture(); manifest['documents'][0]['rows'][0].update(name='', nameJa='実例', language='JP')
            rows = pdf.make_snapshot(manifest, pdf.load_index(cat, root), NOW, replay=True)['items']
            self.assertEqual(rows[0]['matchStatus'], 'verified')
            manifest['documents'][0]['rows'][0]['collectorNumber'] = ''
            self.assertEqual(pdf.make_snapshot(manifest, pdf.load_index(cat, root), NOW, replay=True)['items'][0]['matchStatus'], 'numberMissing')

    def test_duplicate_names_and_zip_traversal_are_rejected_without_extracting(self):
        _, files = fixture()
        with self.assertRaises(ValueError): pdf.archive_files(archive(files, '../'), 'notice.txt')
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as zipped:
            zipped.writestr('a/MTG.pdf', b'%PDF-one'); zipped.writestr('b/MTG.pdf', b'%PDF-two')
        with self.assertRaises(ValueError): pdf.archive_files(stream.getvalue(), 'notice.txt')

    def test_dropbox_root_entry_and_explicit_non_mtg_exclusion(self):
        manifest, files = fixture()
        manifest['excludedFiles'] = [{'file': '261203 ACGwanted.pdf', 'kind': 'nonMtg', 'reason': 'Reviewed other game'}]
        pdf.validate_manifest(manifest)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as zipped:
            zipped.writestr('/', b'')
            for name, raw in files.items(): zipped.writestr(name, raw)
            zipped.writestr('261203 ACGwanted.pdf', b'%PDF-other game')
        observed = pdf.archive_files(stream.getvalue(), 'notice.txt')
        pdf.validate_source_files(manifest, observed)
        pdf.validate_source_files(manifest, files)  # Excluded files need not exist in offline originals.
        with self.assertRaises(pdf.ReviewRequired):
            pdf.validate_source_files(manifest, {**observed, '261204 MTG new.pdf': b'%PDF-new'})
        with self.assertRaises(ValueError):
            pdf.archive_files(archive(files, '/absolute/'), 'notice.txt')

    def test_live_archive_evidence_is_saved_with_hash_and_receipt(self):
        manifest, files = fixture(); raw = archive(files)
        with tempfile.TemporaryDirectory() as tmp:
            _, reviewed, out = setup(Path(tmp), manifest, files)
            state = pdf.collect(out, reviewed, fetch=lambda _: raw, at=NOW, print_index={})
            evidence = out / state['archiveEvidenceFile']
            self.assertEqual(evidence.read_bytes(), raw)
            self.assertEqual(json.loads(evidence.with_suffix('.json').read_text())['archiveSha256'], pdf.digest(raw))


if __name__ == '__main__':
    unittest.main()
