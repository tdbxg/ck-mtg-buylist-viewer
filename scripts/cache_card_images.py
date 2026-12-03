"""Cache exact public card images without changing their bytes or print identity."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'


def image_path(url, sid):
    parsed = urlparse(url)
    match = re.fullmatch(r'/normal/front/[0-9a-f]/[0-9a-f]/(' + UUID + r')\.jpg', parsed.path)
    if parsed.scheme != 'https' or parsed.netloc != 'cards.scryfall.io' or not match or match[1] != sid:
        raise ValueError('Image must match the exact Scryfall printing')
    version = hashlib.sha256(url.encode()).hexdigest()[:12]
    return f'card-images/{sid}-{version}.jpg'


def cache(set_code):
    payload = json.loads(gzip.decompress((ROOT / 'data.json.gz').read_bytes()))
    rows = [r for r in payload['cards'] if r.get('scryfallSet') == set_code]
    if not rows or len(rows) > 2000:
        raise ValueError('Expected a bounded existing series')
    manifest_path = ROOT / 'card-images.json'
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {'images': {}}
    (ROOT / 'card-images').mkdir(exist_ok=True)
    jobs = {r['image']: r['scryfallId'] for r in rows if r.get('image')}
    def capture(item):
        url, sid = item
        target = image_path(url, sid)
        path = ROOT / target
        prior = previous['images'].get(url, {})
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == prior.get('sha256'):
            return url, prior
        time.sleep(.15)
        with urlopen(Request(url, headers={'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'image/jpeg'}), timeout=25) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            if response.headers.get_content_type() != 'image/jpeg' or not raw.startswith(b'\xff\xd8') or not raw.endswith(b'\xff\xd9') or len(raw) > 2 * 1024 * 1024:
                raise ValueError('Not a complete bounded JPEG')
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(raw)
        temporary.replace(path)
        return url, {'path': target, 'scryfallId': sid, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, (url, result) in enumerate(pool.map(capture, jobs.items()), 1):
            previous['images'][url] = result
            if i % 25 == 0:
                manifest_path.write_text(json.dumps(previous, ensure_ascii=False, separators=(',', ':')) + '\n')
                print(f'Cached {i}/{len(jobs)} exact images', flush=True)
    previous['updatedAt'] = datetime.now(timezone.utc).isoformat()
    manifest_path.write_text(json.dumps(previous, ensure_ascii=False, separators=(',', ':')) + '\n')
    print(json.dumps({'set': set_code, 'rows': len(rows), 'images': len(jobs), 'bytes': sum(v['bytes'] for v in previous['images'].values())}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--set', required=True)
    cache(parser.parse_args().set)
