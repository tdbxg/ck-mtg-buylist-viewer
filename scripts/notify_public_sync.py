"""Notify the canonical mirror over restricted SSH, then read back CK metadata.

The key only reaches an ephemeral ssh-agent; no private key is written to disk.
This workflow never collects prices, modifies source files or publishes Git.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen

BASE = 'http://118.178.183.118'


def notify(key, known_hosts):
    if not key.strip() or not known_hosts.strip():
        raise ValueError('Public sync SSH configuration is missing')
    agent = subprocess.run(['ssh-agent', '-s'], check=True, capture_output=True, text=True, timeout=10)
    agent_vars = dict(re.findall(r'(SSH_AUTH_SOCK|SSH_AGENT_PID)=([^;\n]+);', agent.stdout))
    if set(agent_vars) != {'SSH_AUTH_SOCK', 'SSH_AGENT_PID'}:
        raise ValueError('Unable to start the temporary SSH agent')
    environment = {**os.environ, **agent_vars}
    try:
        subprocess.run(['ssh-add', '-'], input=(key.strip() + '\n').encode(), env=environment,
                       check=True, capture_output=True, timeout=10)
        with tempfile.TemporaryDirectory(prefix='public-sync-') as temp:
            hosts = Path(temp) / 'known_hosts'
            hosts.write_text(known_hosts.strip() + '\n')
            hosts.chmod(0o600)
            command = ['ssh', '-F', '/dev/null', '-T', '-o', 'BatchMode=yes',
                       '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={hosts}',
                       '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'ConnectTimeout=15',
                       '-o', 'ClearAllForwardings=yes', '-o', 'ForwardAgent=no',
                       '-o', 'IdentityFile=none', '-o', 'IdentitiesOnly=no',
                       'mtg-sync-trigger@118.178.183.118', 'request-public-sync']
            result = subprocess.run(command, env=environment, check=True, capture_output=True, text=True, timeout=30)
            if result.stdout.strip() != 'PUBLIC_SYNC_ACCEPTED':
                raise ValueError('Cloud receiver did not acknowledge the notification')
    finally:
        subprocess.run(['ssh-agent', '-k'], env=environment, capture_output=True, timeout=10)


def blob_sha(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()


def verify(expected, expected_commit, timeout=180):
    expected_sha = blob_sha(expected)
    if not re.fullmatch('[0-9a-f]{40}', expected_commit):
        raise ValueError('Invalid expected publication commit')
    revisions = {expected_commit: True}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(Request(BASE + '/cloud-release.json', headers={'Cache-Control': 'no-cache'}), timeout=10) as response:
                release = json.load(response)
            with urlopen(Request(BASE + '/last_update.json', headers={'Cache-Control': 'no-cache'}), timeout=10) as response:
                raw = response.read(128 * 1024)
            revision = release.get('commit', '')
            if (release.get('status') == 'SYNCED' and release.get('repository') == 'tdbxg/ck-mtg-buylist-viewer'
                    and release.get('files', {}).get('last_update.json', {}).get('gitBlobSha') == expected_sha
                    and blob_sha(raw) == expected_sha):
                if not re.fullmatch('[0-9a-f]{40}', revision):
                    raise ValueError('Invalid cloud commit')
                if revision not in revisions:
                    url = f'https://api.github.com/repos/tdbxg/ck-mtg-buylist-viewer/compare/{expected_commit}...{revision}'
                    with urlopen(Request(url, headers={'User-Agent': 'MTG-public-sync-verification'}), timeout=10) as response:
                        revisions[revision] = json.load(response).get('status') in {'ahead', 'identical'}
                if not revisions[revision]:
                    time.sleep(3)
                    continue
                return {'status': 'VERIFIED_PUBLIC_CK_METADATA', 'commit': release['commit'],
                        'syncedAt': release['syncedAt'], 'generatedAt': json.loads(raw)['generatedAt'],
                        'japanState': release.get('japanDataset', {}).get('refresh', {}).get('state', 'unknown')}
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(3)
    raise TimeoutError('Cloud notification was accepted but the expected CK metadata did not arrive in time')


def main():
    started = time.monotonic()
    expected = (Path(__file__).resolve().parents[1] / 'last_update.json').read_bytes()
    expected_commit = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True, capture_output=True,
                                    text=True, timeout=10).stdout.strip()
    notify(os.environ.get('CK_PUBLIC_SYNC_SSH_KEY', ''), os.environ.get('CK_PUBLIC_SYNC_KNOWN_HOSTS', ''))
    result = verify(expected, expected_commit)
    result.update(checkedAt=datetime.now(timezone.utc).isoformat(), elapsedSeconds=round(time.monotonic() - started, 3))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        # Command arguments, environment and SSH diagnostics never enter logs.
        raise SystemExit('Public website notification or verification failed: ' + type(error).__name__) from None
