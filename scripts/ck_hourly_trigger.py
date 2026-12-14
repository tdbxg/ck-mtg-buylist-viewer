"""Server clock: submit one request branch commit and verify the public result."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from ck_hourly_gate import MINUTE, REPOSITORY, WORKFLOW, timestamp, valid_previous
from ck_hourly_relay import request_id

BRANCH = 'ck-hourly-trigger'
REMOTE = 'ssh://git@ssh.github.com:443/' + REPOSITORY + '.git'
REQUEST_PATH = 'ck-hourly/request.json'


def make_request(now):
    slot = now.astimezone(timezone.utc).replace(minute=MINUTE, second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(hours=1)
    value = slot.strftime('%Y-%m-%dT%H:%M:%SZ')
    return {'schemaVersion': 1, 'repository': REPOSITORY, 'workflow': WORKFLOW,
            'source': 'ecs-ck-hourly', 'slot': value, 'requestId': request_id(value),
            'requestedAt': now.isoformat()}


def git(repo, *args, input=None, check=True, env=None):
    result = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '--git-dir', str(repo), *args],
                            input=input, capture_output=True, text=True, timeout=120, env=env)
    if result.returncode and check:
        raise RuntimeError('Git ' + args[0] + ' failed with code ' + str(result.returncode))
    return result.stdout.strip() if result.returncode == 0 else ''


def build_request_commit(repo, parent, main, request):
    descriptor, index = tempfile.mkstemp(prefix='.clock-index-', dir=Path(repo).parent)
    os.close(descriptor)
    Path(index).unlink()
    env = dict(os.environ, GIT_INDEX_FILE=index, GIT_AUTHOR_NAME='CK server clock',
               GIT_AUTHOR_EMAIL='ck-clock@example.invalid', GIT_COMMITTER_NAME='CK server clock',
               GIT_COMMITTER_EMAIL='ck-clock@example.invalid')
    try:
        git(repo, 'read-tree', main, env=env)
        body = json.dumps(request, sort_keys=True, separators=(',', ':')) + '\n'
        blob = git(repo, 'hash-object', '-w', '--stdin', input=body, env=env)
        git(repo, 'update-index', '--add', '--cacheinfo', '100644,' + blob + ',' + REQUEST_PATH, env=env)
        # Existing main blobs are already on GitHub; only the new request is local.
        tree = git(repo, 'write-tree', '--missing-ok', env=env)
        parents = ['-p', parent] + (['-p', main] if parent != main else [])
        return git(repo, 'commit-tree', tree, *parents, input='CK hourly request ' + request['slot'] + '\n', env=env)
    finally:
        Path(index).unlink(missing_ok=True)
        Path(index + '.lock').unlink(missing_ok=True)


def reconcile_push(old, proposed, observed):
    if observed == proposed:
        return 'accepted'
    if observed == old:
        return 'not_accepted'
    raise ValueError('Unexpected request branch change; manual review required')


def write_state(path, value):
    descriptor, name = tempfile.mkstemp(prefix='.state-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(value, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def published(root, request):
    try:
        root = root.resolve(strict=True)
        raw = (root / 'last_update.json').read_bytes()
        meta = json.loads(raw)
        release = json.loads((root / 'cloud-release.json').read_bytes())
        status_raw = (root / 'cloud-sync-status.json').read_bytes()
        status = json.loads(status_raw)
        generation = valid_previous(meta, datetime.now(timezone.utc))
        boundary = timestamp(request['slot']) - timedelta(minutes=5)
        expected_blob = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        if (generation is None or generation < boundary or release.get('repository') != REPOSITORY
                or release.get('status') != 'SYNCED' or status.get('commit') != release.get('commit')
                or release['files']['cloud-sync-status.json']['sha256'] != hashlib.sha256(status_raw).hexdigest()
                or release['files']['last_update.json']['gitBlobSha'] != expected_blob):
            return None
        if status.get('japanDataset', {}).get('opportunities', {}).get('ckObservedAt') != meta['generatedAt']:
            return None
        return {'generatedAt': meta['generatedAt'], 'providerCreatedAtRaw': meta['cardKingdomCreatedAt'],
                'commit': release['commit']}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run(args):
    directory = args.state_dir
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.is_symlink():
        raise ValueError('State directory must not be a symlink')
    lock = (directory / 'clock.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    request = make_request(datetime.now(timezone.utc))
    state_path = directory / 'state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    before = published(args.public_root, request)
    if before:
        state.update(status='PUBLICATION_ALREADY_CURRENT', request=request, publication=before)
        write_state(state_path, state)
        print(json.dumps({'marker': 'CK_HOURLY_ALREADY_CURRENT', **before}), flush=True)
        return

    credentials = Path(os.environ['CREDENTIALS_DIRECTORY']) / 'deploy_key'
    os.environ['GIT_SSH_COMMAND'] = (
        'ssh -F /dev/null -i ' + str(credentials) + ' -o IdentitiesOnly=yes -o BatchMode=yes'
        ' -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/etc/mtg-ck-hourly/known_hosts'
        ' -o ConnectTimeout=15')
    os.environ['GIT_TERMINAL_PROMPT'] = '0'
    repo = directory / 'request.git'
    if not repo.exists():
        subprocess.run(['git', 'init', '--bare', str(repo)], check=True, capture_output=True)
        git(repo, 'remote', 'add', 'origin', REMOTE)
        git(repo, 'config', 'remote.origin.promisor', 'true')
        git(repo, 'config', 'remote.origin.partialclonefilter', 'blob:none')
    if repo.is_symlink() or git(repo, 'config', '--get', 'remote.origin.url') != REMOTE:
        raise ValueError('Unexpected request repository')
    git(repo, 'fetch', '--filter=blob:none', '--depth=2', 'origin',
        '+refs/heads/main:refs/remotes/origin/main',
        '+refs/heads/' + BRANCH + ':refs/remotes/origin/' + BRANCH)
    parent = git(repo, 'rev-parse', 'refs/remotes/origin/' + BRANCH)
    main = git(repo, 'rev-parse', 'refs/remotes/origin/main')
    pending = state.get('pending')
    if pending:
        outcome = reconcile_push(pending['parent'], pending['commit'], parent)
        state['previousPushReconciled'] = outcome
        state.pop('pending', None)
        write_state(state_path, state)
    old_raw = git(repo, 'show', parent + ':' + REQUEST_PATH, check=False)
    old = json.loads(old_raw) if old_raw else {}
    if old.get('requestId') == request['requestId']:
        state.update(status='REQUEST_ALREADY_DELIVERED', request=request, requestCommit=parent)
        write_state(state_path, state)
    else:
        if old.get('slot') and timestamp(old['slot']) > timestamp(request['slot']):
            raise ValueError('Clock moved backwards; refusing old request')
        commit = build_request_commit(repo, parent, main, request)
        state.update(status='PUSH_PENDING', request=request, pending={'parent': parent, 'commit': commit})
        write_state(state_path, state)
        try:
            git(repo, 'push', 'origin', commit + ':refs/heads/' + BRANCH)
        except (RuntimeError, subprocess.TimeoutExpired):
            observed = git(repo, 'ls-remote', '--exit-code', 'origin', 'refs/heads/' + BRANCH).split()[0]
            if reconcile_push(parent, commit, observed) != 'accepted':
                state.update(status='PUSH_NOT_ACCEPTED')
                write_state(state_path, state)
                raise RuntimeError('Request push not accepted; no blind retry')
        state.pop('pending', None)
        state.update(status='REQUEST_DELIVERED', requestCommit=commit)
        write_state(state_path, state)
        print(json.dumps({'marker': 'CK_HOURLY_REQUEST_DELIVERED', 'slot': request['slot'],
                          'commit': commit}), flush=True)

    deadline = time.monotonic() + args.wait_seconds
    while True:
        result = published(args.public_root, request)
        if result:
            state.update(status='PUBLICATION_VERIFIED', publication=result,
                         verifiedAt=datetime.now(timezone.utc).isoformat())
            write_state(state_path, state)
            print(json.dumps({'marker': 'CK_HOURLY_PUBLICATION_VERIFIED', **result}), flush=True)
            return
        if time.monotonic() >= deadline:
            state.update(status='PUBLICATION_NOT_YET_VERIFIED')
            write_state(state_path, state)
            raise RuntimeError('No matching main and comparison publication within observation window')
        time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=Path('/var/lib/mtg-ck-hourly'))
    parser.add_argument('--public-root', type=Path, default=Path('/srv/mtg/web/current'))
    parser.add_argument('--wait-seconds', type=int, default=1500)
    args = parser.parse_args()
    try:
        run(args)
    except Exception as error:
        raise SystemExit('CK_HOURLY_CLOCK_FAILED: ' + type(error).__name__ + ': ' + str(error))


if __name__ == '__main__':
    main()
