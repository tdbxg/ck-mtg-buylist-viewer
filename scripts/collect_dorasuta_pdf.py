"""Refresh visually reviewed Otaroad MTG PDF quotes through the official public archive.

No OCR runs here. A changed/missing/new document or disclaimer requires a new
review manifest; until then the previous snapshot remains byte-for-byte intact.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import fcntl
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import zipfile

from collect_japan_shops import ALIASES, index_prints
from build_hareruya_opportunities import name_key, number
from hareruya_bulk_prints import read_cards

STORE = 'dorasuta_otaroad_mtg'
SNAPSHOT = STORE + '.json.gz'
STATUS = STORE + '-status.json'
MAX_ARCHIVE = 128 * 1024 * 1024
MAX_EXPANDED = 256 * 1024 * 1024


class ReviewRequired(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Source timestamp must include a timezone')
    return stamp


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if path.suffix == '.gz': raw = gzip.compress(raw, mtime=0)
    temporary = path.with_name(path.name + '.tmp')
    try:
        temporary.write_bytes(raw); temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def basename(value):
    if not isinstance(value, str) or not value or Path(value).name != value or '/' in value or '\\' in value or value in ('.', '..'):
        raise ValueError('Expected a plain source filename')
    return value


def position(row):
    values = tuple(row.get(k) for k in ('page', 'row', 'col'))
    if any(type(value) is not int or value < 1 for value in values):
        raise ValueError('Invalid reviewed page/grid position')
    for key, value in zip(('sourcePage', 'sourceRow', 'sourceCol'), values):
        if key in row and row[key] != value:
            raise ValueError('Source position aliases disagree')
    return values


def validate_manifest(manifest):
    if manifest.get('schemaVersion') != 1 or manifest.get('storeId') != STORE:
        raise ValueError('Unexpected reviewed manifest schema or store')
    timestamp(manifest['reviewedAt'])
    documents = manifest['documents']
    if not isinstance(documents, list) or not documents:
        raise ValueError('Reviewed documents are absent')
    names = [basename(doc['file']) for doc in documents]
    if len(set(names)) != len(names) or any(not name.lower().endswith('.pdf') for name in names):
        raise ValueError('Reviewed PDF filenames are duplicated or invalid')
    excluded = manifest.get('excludedFiles', [])
    excluded_names = [basename(entry['file']) for entry in excluded]
    if (len(set(excluded_names)) != len(excluded_names) or set(names) & set(excluded_names)
            or any(entry.get('kind') != 'nonMtg' or not entry.get('reason') for entry in excluded)):
        raise ValueError('Excluded source files need explicit non-MTG review and unique names')
    for entry in [manifest['disclaimer'], *documents]:
        basename(entry['file'])
        if not re.fullmatch('[0-9a-f]{64}', entry['sha256']): raise ValueError('Invalid reviewed document hash')
        timestamp(entry['capturedAt'])
    for doc in documents:
        pages = doc['pages']
        if type(pages) is not int or pages < 1 or doc.get('pagesReviewed') != list(range(1, pages + 1)):
            raise ValueError('Not every declared PDF page was reviewed')
        date.fromisoformat(doc['sourceDocumentDate'])
        expected = [position(p) for p in doc['expectedPositions']]
        if len(set(expected)) != len(expected) or any(p[0] > pages for p in expected):
            raise ValueError('Duplicated or out-of-range expected cells')
        counts = {str(page): count for page, count in Counter(p[0] for p in expected).items()}
        if counts != doc['expectedCellsPerPage'] or len(expected) != doc['expectedCells']:
            raise ValueError('Expected page/grid counts disagree')
        seen, identities = set(), set()
        for row in doc['rows']:
            pos = position(row); seen.add(pos)
            if row.get('visualVerified') is not True: raise ValueError('Row has no visual review')
            if row.get('file') != doc['file'] or row.get('sourceFile', doc['file']) != doc['file']:
                raise ValueError('Reviewed row belongs to another document')
            if row.get('sourceSha256', doc['sha256']) != doc['sha256']:
                raise ValueError('Row evidence hash differs from its document')
            if row.get('sourceDocumentDate', doc['sourceDocumentDate']) != doc['sourceDocumentDate']:
                raise ValueError('Row evidence date differs from its document')
            if type(row.get('buyJpy')) is not int or row['buyJpy'] <= 0:
                raise ValueError('Reviewed quote is not a positive integer price')
            if not str(row.get('rawName') or '').strip(): raise ValueError('Reviewed source label is absent')
            grade = str(row.get('conditionRaw') or row.get('condition') or 'unknown')
            identity = (*pos, grade, row.get('language'), row.get('finish'))
            if identity in identities: raise ValueError('Repeated source cell/condition quote')
            identities.add(identity)
            limit = row.get('perCustomerLimit', doc.get('perCustomerLimit'))
            if limit is not None and (type(limit) is not int or limit < 1): raise ValueError('Invalid per-customer limit')
        skipped = [position(row) for row in doc.get('skippedCells', [])]
        if len(set(skipped)) != len(skipped) or seen & set(skipped) or seen | set(skipped) != set(expected):
            raise ValueError('Reviewed/skipped cells do not cover exactly the expected page grid')
        if any(not row.get('reason') for row in doc.get('skippedCells', [])):
            raise ValueError('Skipped cell has no reason')
        if len(seen) != doc['reviewedCells'] or len(doc['rows']) != doc['reviewedQuotes']:
            raise ValueError('Reviewed quote/cell counts disagree')
        if doc['expectedQuotes'] != len(doc['rows']) + sum(row.get('expectedQuotes', 1) for row in doc.get('skippedCells', [])):
            raise ValueError('Expected quote count is not accounted for')
    return manifest


def archive_url(manifest):
    parts = urlsplit(manifest['folderUrl'])
    if parts.scheme != 'https' or parts.hostname != 'www.dropbox.com' or not parts.path.startswith('/scl/fo/'):
        raise ValueError('Expected the officially reviewed public Dropbox folder')
    query = dict(parse_qsl(parts.query)); query['dl'] = '1'
    return urlunsplit(parts._replace(query=urlencode(query), fragment=''))


def download(url):
    with urlopen(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0'}), timeout=60) as response:
        if response.status != 200: raise ValueError('Archive download did not return HTTP 200')
        raw = response.read(MAX_ARCHIVE + 1)
    if len(raw) > MAX_ARCHIVE: raise ValueError('Official archive exceeds the download limit')
    return raw


def archive_files(raw, disclaimer):
    if len(raw) > MAX_ARCHIVE: raise ValueError('Official archive exceeds the download limit')
    files = {}; total = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            # Dropbox's ordinary public ZIP includes a root directory sentinel.
            # This is not an absolute file and no archive paths are extracted.
            if entry.is_dir() and entry.filename == '/': continue
            if path.is_absolute() or '..' in path.parts: raise ValueError('Unsafe public archive path')
            if entry.is_dir(): continue
            name = path.name
            if not name.lower().endswith('.pdf') and name != disclaimer: continue
            total += entry.file_size
            if total > MAX_EXPANDED: raise ValueError('Expanded PDF archive exceeds the memory limit')
            if name in files: raise ValueError('Duplicate PDF basename in public archive')
            files[name] = archive.read(entry)
    return files


def offline_files(directory, disclaimer):
    root = Path(directory); result = {}
    for path in root.iterdir():
        if not path.name.lower().endswith('.pdf') and path.name != disclaimer: continue
        if path.is_symlink() or not path.is_file(): raise ValueError('Replay source is not an ordinary file')
        if sum(map(len, result.values())) + path.stat().st_size > MAX_EXPANDED:
            raise ValueError('Replay input exceeds the memory limit')
        result[path.name] = path.read_bytes()
    return result


def validate_source_files(manifest, files):
    expected = {doc['file']: doc['sha256'] for doc in [manifest['disclaimer'], *manifest['documents']]}
    excluded = {entry['file'] for entry in manifest.get('excludedFiles', [])}
    observed = set(files) - excluded
    if observed != set(expected):
        raise ReviewRequired('Public file set changed: new=' + repr(sorted(observed - set(expected))) + '; missing=' + repr(sorted(set(expected) - observed)))
    for name, sha in expected.items():
        if digest(files[name]) != sha: raise ReviewRequired('Visual review required for changed file: ' + name)
        if name.lower().endswith('.pdf') and not files[name].startswith(b'%PDF-'):
            raise ValueError('Reviewed source is not a PDF: ' + name)


def load_index(catalog=None, input_dir=None):
    if not catalog: return {}
    aliases = defaultdict(set)
    if input_dir:
        path = Path(input_dir) / 'hareruya_prices_light.json.gz'
        if path.exists():
            data = json.loads(gzip.decompress(path.read_bytes()))
            for row in data.get('items', data.get('cards', [])):
                if row.get('name') and row.get('nameJa'):
                    aliases[name_key(row['name'])].add(name_key(row['nameJa']))
    return index_prints(read_cards(Path(catalog)), aliases)


def resolve_strict(row, index):
    row = dict(row)
    row.pop('scryfallId', None)
    row['identityResolved'] = False
    if row.get('sourceConflict') or row.get('identityUnverified'):
        row['matchStatus'] = 'sourceConflict' if row.get('sourceConflict') else 'identityUnverified'; return row
    if row.get('exactMatchEligible') is False or row.get('matchStatus') in ('variantUnverified', 'identityUnverified', 'sourceConflict', 'specialFinish'):
        row['matchStatus'] = row.get('matchStatus') or 'identityUnverified'; return row
    if row['language'] not in ('EN', 'JP'):
        row['matchStatus'] = 'languageUnverified'; return row
    if row['finish'] not in ('foil', 'nonfoil'):
        row['matchStatus'] = 'finishUnspecified'; return row
    if row['condition'] not in ('NM', 'PLD', 'DAMAGED'):
        row['matchStatus'] = 'conditionUnverified'; return row
    code = str(row.get('rawSet') or '')
    if not re.fullmatch('[A-Za-z0-9]{2,6}', code) or code.lower() == 'unknown':
        row['matchStatus'] = 'variantUnverified'; return row
    if not row.get('collectorNumber'):
        row['matchStatus'] = 'numberMissing'; return row
    code = ALIASES.get(code.upper(), code.lower())
    # Both names, when supplied, must agree with the same exact printing.
    names = {name_key(row.get(k)) for k in ('name', 'nameJa') if row.get(k)}
    candidates = [card for card in index.get(code, [])
                  if names and names.issubset(card['_names'])
                  and number(card.get('collector_number')) == number(row['collectorNumber'])
                  and row['finish'] in card.get('finishes', [])]
    if len(candidates) != 1:
        row['matchStatus'] = 'ambiguousPrint' if candidates else 'unmatched'; return row
    card = candidates[0]
    row.update(set=code, scryfallId=card['id'], name=card['name'], image=card['image_uris'].get('normal') or '',
               identityResolved=True, matchStatus='verified',
               matchEvidence='Reviewed official PDF hash/cell and exact catalog set, names, collector number, language evidence and finish; no inferred old printing or border')
    return row


def make_snapshot(manifest, index, at, replay=False):
    rows = []
    for doc in manifest['documents']:
        captured = doc['capturedAt'] if replay else at
        for reviewed in doc['rows']:
            row = dict(reviewed); page, y, x = position(row)
            grade = str(row.get('conditionRaw') or row.get('condition') or 'unknown')
            condition = 'NM' if grade == 'NM' else 'PLD' if grade in ('SP', 'MP', 'HP', 'PLD', 'LP', 'EX') else 'DAMAGED' if grade in ('DMG', 'DAMAGED') else 'unknown'
            key = [doc['file'], page, y, x, grade, row.get('language', 'unknown'), row.get('finish', 'unknown')]
            pid = 'pdf-' + digest(json.dumps(key, ensure_ascii=False, separators=(',', ':')).encode())[:24]
            row.update(id=pid, sourceProductId=pid, store=STORE, productType='card', unit='card',
                       name=row.get('name') or '', nameJa=row.get('nameJa') or '',
                       language=row.get('language', 'unknown'), finish=row.get('finish', 'unknown'),
                       condition=condition, conditionRaw=grade,
                       conditionBasis='Explicit source grade or visually reviewed official mint-price disclaimer',
                       quantity=None, perCustomerLimit=row.get('perCustomerLimit', doc.get('perCustomerLimit')),
                       sourceFile=doc['file'], sourcePage=page, sourceRow=y, sourceCol=x,
                       sourceDocumentDate=doc['sourceDocumentDate'], sourceUpdatedAtRaw=doc['sourceUpdatedAtRaw'],
                       sourceUpdatedAt=None, sourceSha256=doc['sha256'], sourceUrl=doc['sourceUrl'],
                       capturedAt=captured, image=row.get('image') or '')
            row['foil'] = row['finish'] == 'foil' if row['finish'] in ('foil', 'nonfoil') else None
            rows.append(resolve_strict(row, index))
    if len({row['id'] for row in rows}) != len(rows): raise ValueError('Duplicate reviewed quote ID')
    cells = sum(doc['reviewedCells'] for doc in manifest['documents'])
    skipped = sum(len(doc.get('skippedCells', [])) for doc in manifest['documents'])
    captured = min(row['capturedAt'] for row in rows) if replay else at
    store = {'id': STORE, 'name': manifest['storeName'], 'url': manifest['officialStoreUrl'],
             'status': 'ok', 'checkedAt': at, 'capturedAt': captured, 'sourceUpdatedAt': None,
             'coverageStatus': 'publicPdfFiles', 'completeDirectory': False, 'completePublicFileSet': True,
             'coverage': f'门店官方公开PDF清单：{len(manifest["documents"])}份、{len(rows)}条状态报价；{skipped}格待识读；不代表全店完整目录',
             'rows': len(rows), 'displayQuotes': len(rows), 'cardQuotes': len(rows), 'sealedQuotes': 0,
             'catalogItems': cells, 'reviewedCells': cells, 'skippedCells': skipped,
             'verified': sum(row['matchStatus'] == 'verified' for row in rows),
             'documents': [{k: doc[k] for k in ('file', 'sha256', 'sourceUrl', 'sourceDocumentDate', 'sourceUpdatedAtRaw', 'pages', 'reviewedCells', 'reviewedQuotes')} for doc in manifest['documents']]}
    return {'meta': {'schemaVersion': 2, 'generatedAt': at, 'capturedAt': captured,
                     'source': manifest['folderUrl'], 'coverage': 'reviewedOfficialPublicPdfQuotes',
                     'complete': False, 'completeDirectory': False, 'completePublicFileSet': True,
                     'mode': 'replay' if replay else 'live', 'reviewedAt': manifest['reviewedAt'],
                     'rows': len(rows), 'reviewedCells': cells, 'skippedCells': skipped,
                     'quantityMeaning': 'Unknown store demand; perCustomerLimit is only a customer/title cap'},
            'stores': [store], 'items': rows}


def collect(output_dir, reviewed_manifest, catalog=None, from_dir=None, input_dir=None, fetch=None, at=None, print_index=None):
    directory = Path(output_dir); directory.mkdir(parents=True, exist_ok=True)
    at = at or datetime.now(timezone.utc).isoformat(timespec='seconds'); timestamp(at)
    target = directory / SNAPSHOT
    with (directory / (STORE + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = {'store': STORE, 'checkedAt': at, 'lastAttemptAt': at, 'requestAttempted': False,
                 'networkRequests': 0, 'completeDirectory': False, 'snapshotAvailable': target.exists()}
        try:
            prior = json.loads(gzip.decompress(target.read_bytes())) if target.exists() else None
            if prior: state['lastSuccessAt'] = prior['meta']['capturedAt']
            manifest_raw = Path(reviewed_manifest).read_bytes()
            manifest = validate_manifest(json.loads(manifest_raw))
            state['reviewedManifestSha256'] = digest(manifest_raw)
            old_status = directory / STATUS
            if not from_dir and old_status.exists():
                old = json.loads(old_status.read_text())
                if old.get('blockedUntil') and timestamp(at) < timestamp(old['blockedUntil']):
                    state.update(status='retained' if target.exists() else 'error', reason='Official HTTP 403 cooldown; no request attempted', blockedUntil=old['blockedUntil'])
                    atomic_json(directory / STATUS, state); return state
            if from_dir:
                files = offline_files(from_dir, manifest['disclaimer']['file'])
                state['mode'] = 'replay'
            else:
                url = archive_url(manifest)
                state.update(requestAttempted=True, networkRequests=1, url=url, mode='live')
                raw = (fetch or download)(url)
                state.update(archiveSha256=digest(raw), archiveBytes=len(raw))
                evidence = directory / 'evidence'; evidence.mkdir(exist_ok=True)
                archive_path = evidence / ('archive-' + state['archiveSha256'] + '.zip')
                if not archive_path.exists():
                    pending = archive_path.with_suffix('.tmp'); pending.write_bytes(raw); pending.replace(archive_path)
                state['archiveEvidenceFile'] = str(archive_path.relative_to(directory))
                atomic_json(archive_path.with_suffix('.json'), {k: state[k] for k in
                            ('url', 'checkedAt', 'archiveSha256', 'archiveBytes', 'archiveEvidenceFile')})
                files = archive_files(raw, manifest['disclaimer']['file'])
            state['discoveredFiles'] = [{'file': name, 'sha256': digest(raw), 'bytes': len(raw)} for name, raw in sorted(files.items())]
            state['excludedFiles'] = [entry for entry in manifest.get('excludedFiles', []) if entry['file'] in files]
            validate_source_files(manifest, files)
            index = print_index if print_index is not None else load_index(catalog, input_dir)
            payload = make_snapshot(manifest, index, at, replay=bool(from_dir))
            payload['meta']['reviewedManifestSha256'] = state['reviewedManifestSha256']
            atomic_json(target, payload)
            state.update(status='ok', rows=len(payload['items']), capturedAt=payload['meta']['capturedAt'],
                         lastSuccessAt=payload['meta']['capturedAt'], snapshotAvailable=True)
        except Exception as error:
            state.update(status='reviewRequired' if isinstance(error, ReviewRequired) else 'retained' if target.exists() else 'error',
                         retained=target.exists(), reason=type(error).__name__ + ': ' + str(error))
            if isinstance(error, HTTPError):
                state['httpStatus'] = error.code
                if error.code == 403: state['blockedUntil'] = (timestamp(at) + timedelta(hours=24)).isoformat()
                error.close()
        atomic_json(directory / STATUS, state)
        return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--reviewed-manifest', type=Path, required=True)
    parser.add_argument('--catalog', type=Path)
    parser.add_argument('--input-dir', type=Path, help='Optional existing public Hareruya English/Japanese name aliases')
    parser.add_argument('--from-dir', type=Path, help='Offline originals; preserve reviewed source acquisition timestamps')
    result = collect(**vars(parser.parse_args()))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['snapshotAvailable'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
