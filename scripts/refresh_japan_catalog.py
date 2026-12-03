"""Atomically refresh the official print archive used by the cloud price matcher."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def refresh(directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    headers = {'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'application/json'}
    with urlopen(Request('https://api.scryfall.com/bulk-data', headers=headers), timeout=30) as response:
        record = next(r for r in json.load(response)['data'] if r['type'] == 'default_cards')
    url = record.get('jsonl_download_uri')
    if not url or urlsplit(url).scheme != 'https' or urlsplit(url).hostname not in {'data.scryfall.io', 'data.scryfall.com'}:
        raise ValueError('A trusted official JSONL archive is required')
    path = directory / 'default.jsonl.gz'; meta_path = directory / 'default-meta.json'
    old = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    if old.get('updated_at') == record['updated_at'] and old.get('validated') is True and path.exists():
        if old.get('sha256') == hashlib.sha256(path.read_bytes()).hexdigest():
            print('CATALOG_UNCHANGED'); return
    temporary = directory / 'default.download.gz'
    try:
        digest = hashlib.sha256(); size = 0
        with urlopen(Request(url, headers=headers), timeout=120) as response, temporary.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > 256 * 1024 * 1024: raise ValueError('Unexpected archive size')
                digest.update(chunk); output.write(chunk)
        identifiers = set()
        with gzip.open(temporary, 'rt') as stream:
            for line in stream:
                if not line.strip(): continue
                row = json.loads(line)
                if not all(row.get(k) for k in ('id', 'set', 'lang', 'collector_number', 'finishes')) or row['id'] in identifiers:
                    raise ValueError('Incomplete or duplicate official print record')
                identifiers.add(row['id'])
        if len(identifiers) < 1000: raise ValueError('Truncated official print catalog')
        meta = {'file': path.name, 'source': url, 'updated_at': record['updated_at'],
                'acquiredAt': datetime.now(timezone.utc).isoformat(), 'validated': True,
                'sha256': digest.hexdigest(), 'bytes': size, 'cards': len(identifiers)}
        meta_temp = meta_path.with_suffix('.tmp'); meta_temp.write_text(json.dumps(meta) + '\n')
        temporary.replace(path); meta_temp.replace(meta_path)
        print(json.dumps(meta))
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--directory', type=Path, required=True)
    refresh(parser.parse_args().directory)
