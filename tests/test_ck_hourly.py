import json
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


class HourlyGateTests(unittest.TestCase):
    def setUp(self):
        import ck_hourly_gate
        self.gate = ck_hourly_gate
        self.now = datetime(2026, 12, 14, 19, 47, 10, tzinfo=timezone.utc)

    def meta(self, age):
        return {'generatedAt': (self.now - timedelta(minutes=age)).isoformat(),
                'cardKingdomCreatedAt': '2026-12-14 10:10:31', 'cards': 155417}

    def test_manual_refresh_is_not_silently_skipped(self):
        self.assertTrue(self.gate.decide(self.meta(2), 'workflow_dispatch', now=self.now)['refresh'])

    def test_github_fallback_does_not_duplicate_recent_capture(self):
        self.assertFalse(self.gate.decide(self.meta(54), 'schedule', now=self.now)['refresh'])
        self.assertTrue(self.gate.decide(self.meta(55), 'schedule', now=self.now)['refresh'])

    def test_explicit_server_slot_has_durable_inclusive_coverage(self):
        slot = '2026-12-14T19:47:00Z'
        self.assertTrue(self.gate.decide(self.meta(40), 'workflow_dispatch', slot, self.now)['refresh'])
        self.assertFalse(self.gate.decide(self.meta(4), 'workflow_dispatch', slot, self.now)['refresh'])

    def test_invalid_previous_metadata_cannot_suppress_capture(self):
        self.assertTrue(self.gate.decide([], 'schedule', now=self.now)['refresh'])
        for patch in [{'cards': 0}, {'cards': True}, {'generatedAt': '2026-12-14 19:46:00'},
                      {'generatedAt': '2099-01-01T00:00:00Z'}, {'cardKingdomCreatedAt': ''}]:
            self.assertTrue(self.gate.decide(self.meta(2) | patch, 'schedule', now=self.now)['refresh'])

    def test_invalid_future_or_expired_requests_are_rejected(self):
        for slot in ['2026-12-14T19:20:00Z', '2026-12-14T20:47:00Z',
                     '2026-12-14T15:47:00Z', '$(secret)', '2026-12-14T19:47:00',
                     '2026-12-14T19:47:00+00:00']:
            with self.assertRaises(ValueError):
                self.gate.decide(self.meta(60), 'workflow_dispatch', slot, self.now)


class RelayTests(unittest.TestCase):
    def setUp(self):
        import ck_hourly_relay
        import ck_hourly_trigger
        self.relay, self.trigger = ck_hourly_relay, ck_hourly_trigger
        self.now = datetime(2026, 12, 14, 19, 48, tzinfo=timezone.utc)
        self.request = self.trigger.make_request(self.now)

    def test_request_is_fixed_to_this_repository_and_one_slot(self):
        self.assertEqual(self.request['slot'], '2026-12-14T19:47:00Z')
        self.relay.validate_request(self.request, self.now)
        for patch in [{'repository': 'other/repo'}, {'workflow': 'other.yml'},
                      {'source': 'unknown'}, {'requestId': 'bad'}, {'schemaVersion': 2}]:
            with self.assertRaises(ValueError):
                self.relay.validate_request(self.request | patch, self.now)

    def test_timer_slot_before_minute_47_is_previous_hour(self):
        request = self.trigger.make_request(self.now.replace(minute=12))
        self.assertEqual(request['slot'], '2026-12-14T18:47:00Z')

    def test_same_slot_is_not_dispatched_again_even_after_failure(self):
        title = 'CK hourly ' + self.request['slot']
        for conclusion in ['success', 'failure', None]:
            runs = [{'id': 1, 'display_title': title, 'status': 'completed', 'conclusion': conclusion}]
            self.assertEqual(self.relay.dispatch_decision(runs, self.request), 'already_requested')

    def test_active_capture_is_not_duplicated(self):
        for status in ['queued', 'in_progress', 'waiting', 'pending']:
            self.assertEqual(self.relay.dispatch_decision([{'status': status}], self.request), 'active_capture')
        self.assertEqual(self.relay.dispatch_decision([], self.request), 'dispatch')


class GitRequestTests(unittest.TestCase):
    def git(self, path, *args, input=None):
        return subprocess.check_output(['git', '--git-dir', str(path), *args], input=input, text=True).strip()

    def test_request_commit_changes_only_request_not_main_tree(self):
        from ck_hourly_trigger import build_request_commit, make_request
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo.git'
            subprocess.run(['git', 'init', '--bare', str(repo)], check=True, capture_output=True)
            self.git(repo, 'config', 'user.name', 'Test')
            self.git(repo, 'config', 'user.email', 'test@example.invalid')
            blob = self.git(repo, 'hash-object', '-w', '--stdin', input='preserved')
            tree = self.git(repo, 'mktree', input=f'100644 blob {blob}\tmain-file.txt\n')
            parent = self.git(repo, 'commit-tree', tree, input='main\n')
            self.git(repo, 'update-ref', 'refs/heads/main', parent)
            request = make_request(datetime(2026, 12, 14, 19, 48, tzinfo=timezone.utc))
            commit = build_request_commit(repo, parent, parent, request)
            self.assertEqual(self.git(repo, 'diff', '--name-only', parent, commit), 'ck-hourly/request.json')
            self.assertEqual(self.git(repo, 'rev-parse', 'refs/heads/main'), parent)
            self.assertEqual(self.git(repo, 'show', commit + ':main-file.txt'), 'preserved')
            actual = json.loads(self.git(repo, 'show', commit + ':ck-hourly/request.json'))
            self.assertEqual(actual, request)

    def test_push_uncertainty_is_reconciled_not_blindly_retried(self):
        from ck_hourly_trigger import reconcile_push
        self.assertEqual(reconcile_push('old', 'new', 'new'), 'accepted')
        self.assertEqual(reconcile_push('old', 'new', 'old'), 'not_accepted')
        with self.assertRaises(ValueError):
            reconcile_push('old', 'new', 'unexpected')

    def test_promised_existing_blobs_are_not_downloaded_to_write_request_tree(self):
        from ck_hourly_trigger import build_request_commit, make_request
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo.git'
            subprocess.run(['git', 'init', '--bare', str(repo)], check=True, capture_output=True)
            self.git(repo, 'config', 'user.name', 'Test')
            self.git(repo, 'config', 'user.email', 'test@example.invalid')
            blob = self.git(repo, 'hash-object', '-w', '--stdin', input='existing remote-only blob')
            tree = self.git(repo, 'mktree', input=f'100644 blob {blob}\tlarge-snapshot.gz\n')
            parent = self.git(repo, 'commit-tree', tree, input='main\n')
            (repo / 'objects' / blob[:2] / blob[2:]).unlink()
            request = make_request(datetime(2026, 12, 14, 19, 48, tzinfo=timezone.utc))
            commit = build_request_commit(repo, parent, parent, request)
            self.assertIn(blob, self.git(repo, 'ls-tree', commit, 'large-snapshot.gz'))
            self.assertFalse((repo / 'objects' / blob[:2] / blob[2:]).exists())


class WiringTests(unittest.TestCase):
    def test_hourly_run_directly_notifies_after_capture_or_freshness_skip(self):
        text = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        self.assertIn('notify-hourly-publication:', text)
        self.assertIn('needs: [freshness, update]', text)
        self.assertIn("always() && inputs.hourly_slot != ''", text)
        self.assertIn("needs.freshness.result == 'success'", text)
        self.assertIn("needs.update.result == 'success' || needs.freshness.outputs.refresh == 'false'", text)
        self.assertIn('run: python3 scripts/notify_public_sync.py', text)

    def test_public_notification_accepts_hourly_titles_and_checks_workflow_id(self):
        text = (ROOT / '.github/workflows/sync-public-site.yml').read_text()
        self.assertIn('"Update Card Kingdom buylist", "CK hourly *"', text)
        self.assertIn('github.event.workflow_run.workflow_id == 310059644', text)

    def test_original_workflow_remains_locked_and_gates_before_capture(self):
        text = (ROOT / '.github/workflows/update-buylist.yml').read_text()
        self.assertIn('hourly_slot:', text)
        self.assertIn('needs: freshness', text)
        self.assertIn('group: update-card-kingdom-buylist', text)
        self.assertIn('cancel-in-progress: false', text)
        self.assertIn('fetch-depth: 600', text)
        self.assertIn('20 * * * *', text)

    def test_relay_uses_ephemeral_actions_permission_not_personal_token(self):
        text = (ROOT / '.github/workflows/ck-hourly-dispatch.yml').read_text()
        self.assertIn('ck-hourly-trigger', text)
        self.assertIn('ck-hourly/request.json', text)
        self.assertIn('actions: write', text)
        self.assertIn('contents: read', text)
        self.assertIn('github.token', text)
        self.assertNotIn('secrets.', text)

    def test_cloud_clock_has_a_single_hourly_slot_and_protected_credentials(self):
        timer = (ROOT / 'deploy/ck-hourly/mtg-ck-hourly.timer').read_text()
        unit = (ROOT / 'deploy/ck-hourly/mtg-ck-hourly.service').read_text()
        self.assertIn('OnCalendar=*-*-* *:47:00', timer)
        self.assertIn('Persistent=true', timer)
        self.assertIn('LoadCredential=deploy_key:', unit)
        self.assertIn('User=mtg-ck-clock', unit)
        self.assertIn('ProtectSystem=strict', unit)


class PublicationTests(unittest.TestCase):
    def fixture(self, root, mismatch=False, wrong_hash=False, wrong_commit=False):
        from ck_hourly_trigger import make_request
        now = datetime.now(timezone.utc)
        request = make_request(now)
        meta = {'generatedAt': now.isoformat(), 'cards': 155417,
                'cardKingdomCreatedAt': '2026-12-14 10:10:31'}
        raw = json.dumps(meta).encode()
        status = {'commit': 'b' if wrong_commit else 'a', 'japanDataset': {'opportunities': {
            'ckObservedAt': 'old' if mismatch else meta['generatedAt']}}}
        status_raw = json.dumps(status).encode()
        release = {'commit': 'a', 'status': 'SYNCED', 'repository': 'tdbxg/ck-mtg-buylist-viewer',
                   'files': {'last_update.json': {'gitBlobSha': 'bad' if wrong_hash else
                             hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()},
                             'cloud-sync-status.json': {'sha256': hashlib.sha256(status_raw).hexdigest()}}}
        (root / 'last_update.json').write_bytes(raw)
        (root / 'cloud-sync-status.json').write_bytes(status_raw)
        (root / 'cloud-release.json').write_text(json.dumps(release))
        return request

    def test_success_requires_same_ck_batch_in_main_and_comparisons(self):
        from ck_hourly_trigger import published
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.fixture(root)
            self.assertIsNotNone(published(root, request))
            request = self.fixture(root, mismatch=True)
            self.assertIsNone(published(root, request))

    def test_success_requires_verified_metadata_and_release_commit(self):
        from ck_hourly_trigger import published
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for flag in ['wrong_hash', 'wrong_commit']:
                request = self.fixture(root, **{flag: True})
                self.assertIsNone(published(root, request))


if __name__ == '__main__':
    unittest.main()
