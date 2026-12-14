import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('notify_public_sync', ROOT / 'scripts/notify_public_sync.py')
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class PublicSyncNotificationTests(unittest.TestCase):
    def test_completed_ck_success_is_required_and_notification_cannot_write_repo(self):
        workflow = (ROOT / '.github/workflows/sync-public-site.yml').read_text()
        for expected in ('workflow_run:', 'types: [completed]', 'branches: [main]',
                         'workflows: ["Update Card Kingdom buylist", "CK hourly *"]',
                         "github.event.workflow_run.conclusion == 'success'",
                         'github.event.workflow_run.workflow_id == 310059644',
                         'head_repository.full_name == github.repository', 'contents: read'):
            self.assertIn(expected, workflow)
        self.assertNotIn('update_site_data.py', workflow)
        self.assertNotIn('publish_snapshot.py', workflow)
        self.assertNotIn('CK_NATIVE_CAPTURE_SSH_KEY', workflow)

    def test_no_key_configuration_does_not_start_ssh(self):
        with patch.object(notify.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                notify.notify('', '')
            run.assert_not_called()

    def test_notification_key_is_given_only_to_agent_stdin_and_receiver_ack_is_checked(self):
        calls = []
        def run(command, **kwargs):
            calls.append((command, kwargs))
            if command == ['ssh-agent', '-s']:
                return subprocess.CompletedProcess(command, 0, 'SSH_AUTH_SOCK=/tmp/fixture;\nSSH_AGENT_PID=123;\n')
            if command[0] == 'ssh':
                self.assertIn('StrictHostKeyChecking=yes', command)
                self.assertEqual(command[-1], 'request-public-sync')
                return subprocess.CompletedProcess(command, 0, 'PUBLIC_SYNC_ACCEPTED\n')
            return subprocess.CompletedProcess(command, 0, b'')
        with patch.object(notify.subprocess, 'run', side_effect=run):
            notify.notify('synthetic-test-key', '118.178.183.118 ssh-ed25519 synthetic-public-key')
        self.assertEqual(calls[1][1]['input'], b'synthetic-test-key\n')
        self.assertTrue(all('synthetic-test-key' not in ' '.join(cmd) for cmd, _ in calls))
        self.assertEqual(calls[-1][0], ['ssh-agent', '-k'])

    def test_sync_display_distinguishes_old_complete_data_from_ready_data(self):
        program = """
const assert = require('node:assert/strict');
const {describe} = require('./cloud-sync-status.js');
assert.equal(describe({status:'FAILED'}), null);
const pending = describe({status:'SYNCED',japanDataset:{generatedAt:'old',refresh:{state:'pending'}}});
assert.equal(pending.generatedAt,'old');
assert.match(pending.message,/上次完整结果/);
assert.equal(describe({status:'SYNCED',japanDataset:{generatedAt:'new',refresh:{state:'ready'}}}).message,'');
assert.match(describe({status:'SYNCED',japanDataset:{refresh:{state:'failed'}}}).message,/暂未完成/);
const split={status:'SYNCED',japanDataset:{generatedAt:'shop-generation',refresh:{state:'pending',targetCkGeneratedAt:'ck-new'},opportunities:{generatedAt:'new-spreads',ckObservedAt:'ck-new'}}};
assert.equal(describe(split,'opportunities').generatedAt,'new-spreads');
assert.match(describe(split,'opportunities').message,/最新 CK 价格/);
assert.equal(describe(split,'buylist').generatedAt,'shop-generation');
"""
        subprocess.run(['node', '-e', program], cwd=ROOT, check=True, capture_output=True)

    def test_same_ck_metadata_on_an_older_release_is_not_accepted_as_new_publication(self):
        raw = b'{"generatedAt":"2026-12-10T15:58:22Z"}'
        def release(commit):
            return {'status':'SYNCED', 'repository':'tdbxg/ck-mtg-buylist-viewer',
                    'commit':commit, 'syncedAt':'2026-12-11T00:00:00Z',
                    'files':{'last_update.json':{'gitBlobSha':notify.blob_sha(raw)}}}
        bodies = [json.dumps(release('a'*40)).encode(), raw, b'{"status":"behind"}',
                  json.dumps(release('b'*40)).encode(), raw]
        with patch.object(notify, 'urlopen', side_effect=[io.BytesIO(body) for body in bodies]) as opened:
            with patch.object(notify.time, 'sleep'):
                result = notify.verify(raw, 'b'*40)
        self.assertEqual(result['commit'], 'b'*40)
        self.assertEqual(opened.call_count, 5)

    def test_completed_batches_refresh_even_when_newer_quotes_are_still_queued(self):
        program = """
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const events = [], versions = ['old-complete', 'new-complete', 'new-complete'];
const banner = {hidden:true,setAttribute(){},classList:{toggle(){}}};
const document = {hidden:false,createElement:()=>banner,getElementById:()=>({className:'status',after(){}}),
  addEventListener(){},dispatchEvent(event){events.push(event.detail);}};
const context = {document, AbortSignal, setInterval(){}, CustomEvent:class{constructor(type,options){this.detail=options.detail;}},
  fetch:async()=>({ok:true,status:200,json:async()=>({status:'SYNCED',japanDataset:{generatedAt:versions.shift(),refresh:{state:'pending'}}})})};
context.window = context;
vm.runInNewContext(fs.readFileSync('cloud-sync-status.js','utf8'),context);
(async()=>{
  await new Promise(setImmediate);
  await context.MtgCloudSync.check();
  await context.MtgCloudSync.check();
  assert.deepEqual(events.map(e=>e.generatedAt),['old-complete','new-complete']);
  assert.equal(banner.hidden,false);
  assert.match(banner.textContent,/后台重算/);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
        subprocess.run(['node','-e',program],cwd=ROOT,check=True,capture_output=True)


if __name__ == '__main__':
    unittest.main()
