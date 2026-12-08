"""Local mocks only: no provider call or SSH session is attempted."""
from __future__ import annotations
from datetime import datetime
import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import ModuleType
from contextlib import ExitStack
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import ck_native_capture as native
from scripts import update_site_data as current

# Preserve whitespace, escaped vs UTF-8 text, zero-price and missing-quantity
# rows. Re-serializing parsed JSON would yield different exact bytes.
RAW = b'{  "meta": {"created_at":"2026-12-07 18:11:14","base_url":"https://example.invalid/","extra":null},\n "data": [{"sku":"0123","name":"\\u6d4b","price_buy":"0", "qty_buying":0},{"sku":"0124","price_buy":null},{"sku":"0125","price_buy":"4.00","qty_buying":19}] }\n'
PARSED = json.loads(RAW)
BASE = Path(__file__).resolve().parents[2] / "baseline/scripts/update_site_data.py"
# The candidate tests also run when merged into the producer repository,
# where the immutable audit baseline is not present.
if Path(__file__).resolve().parents[1].name == "candidate" and BASE.is_file():
    spec = importlib.util.spec_from_file_location("baseline_ck", BASE)
    assert spec and spec.loader
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
else:
    baseline = current

ORIGINAL_CURL = [
    "curl", "-sS", "-L", "--fail", "--retry", "5", "--retry-delay", "2",
    "--retry-all-errors", "--max-time", "120", "-H",
    "User-Agent: ck-mtg-buylist-viewer-github-actions/1.0",
    "-H", "Accept: application/json", native.SOURCE
]



class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.cfg = native.CaptureConfig(
            "TEST PRIVATE SECRET DO NOT PRINT",
            "test.invalid ssh-ed25519 TESTPIN",
            "ck-native-ingest@test.invalid",
            self.root,
            12345, 2, "a" * 40,
        )
        self.calls = []
        self.frames = []
        self.private_files = []
        self.ack = "STORED"
        self.http_code = "200"
        self.effective_url = native.SOURCE
        self.transport_error = False
        self.transfer_error = False
        self.raw = RAW

    def run_mock(self, command, **kwargs):
        self.calls.append(command)
        executable = command[0]
        if executable == "curl":
            if self.transport_error:
                raise subprocess.CalledProcessError(22, command)
            if "--output" not in command:
                assert kwargs.get("text") is True
                return subprocess.CompletedProcess(command, 0, self.raw.decode("utf-8"), "")
            output = Path(command[command.index("--output") + 1])
            self.assertEqual(output.parent.parent, self.root)
            self.assertFalse(output.is_relative_to(current.ROOT))
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertEqual(output.parent.stat().st_mode & 0o777, 0o700)
            self.private_files.append(output.parent)
            output.write_bytes(self.raw)
            return subprocess.CompletedProcess(command, 0, f"{self.http_code}\n{self.effective_url}\n".encode(), b"")
        elif executable == "ssh":
            frame = kwargs["stdin"].read()
            self.frames.append(frame)
            n = struct.unpack(">I", frame[:4])[0]
            receipt = frame[4 : 4 + n]
            capture = hashlib.sha256(receipt).hexdigest()
            self.assertEqual(command[-2:], [self.cfg.destination, native.REMOTE_COMMAND])
            self.assertIn("StrictHostKeyChecking=yes", command)
            self.assertIn("BatchMode=yes", command)
            self.assertIn("ClearAllForwardings=yes", command)
            self.assertTrue(kwargs["capture_output"])
            key_path = Path(command[command.index("-i") + 1])
            self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(key_path.read_text().rstrip(), self.cfg.key)
            self.assertNotIn(self.cfg.key.encode(), frame)
            self.assertNotIn(self.cfg.key, " ".join(command))
            if self.transfer_error:
                raise subprocess.TimeoutExpired(command, 180)
            if self.ack == "BAD":
                stdout = b"secret stdout message not safe to print\n"
            else:
                ack = {"status": "STORED" if self.ack in {"WRONG_ID","EXTRA_STDOUT","WRONG_TIME","DUPLICATE","NONZERO_EXIT"} else self.ack, "capture_id": capture, "received_at": "2026-12-08T03:04:24Z"}
                if self.ack == "WRONG_ID":
                    ack["capture_id"] = "0" * 64
                if self.ack == "WRONG_TIME":
                    ack["received_at"] = "not-a-timestampZ"
                stdout = json.dumps(ack, separators=(",", ":")).encode() + b"\n"
                if self.ack == "EXTRA_STDOUT":
                    stdout += b"another line must fail\n"
                if self.ack == "DUPLICATE":
                    stdout = b'{"status":"STORED",' + stdout[1:]
            return subprocess.CompletedProcess(command, 1 if self.ack == "NONZERO_EXIT" else 0, stdout, b"secret stderr never log")
        else:
            raise AssertionError("unrecognized mock subprocess")

    def _run(self, cfg):
        out = io.StringIO()
        with patch.object(subprocess, "run", side_effect=self.run_mock), contextlib.redirect_stdout(out):
            payload = native.fetch_singles(
                cfg=cfg,
                curl_command=current.json_curl_command(native.SOURCE),
                original_fetch=lambda: current.fetch_json(native.SOURCE),
            )
        self.assertNotIn("secret", out.getvalue().lower())
        self.assertFalse(any(p.exists() for p in self.private_files))
        return payload, out.getvalue()

    def test_baseline_and_candidate_request_command_equivalent(self):
        with patch.object(subprocess, "run", side_effect=self.run_mock):
            self.assertEqual(baseline.fetch_json(native.SOURCE), PARSED)
        old_command = self.calls.pop()
        self.assertEqual(old_command, ORIGINAL_CURL)
        self.assertEqual(current.json_curl_command(native.SOURCE), old_command)
        payload, _ = self._run(None)
        self.assertEqual(payload, PARSED)
        self.assertEqual(self.calls, [old_command])
        self.calls.clear()
        payload, _ = self._run(self.cfg)
        self.assertEqual(payload, PARSED)
        self.assertEqual([cmd[0] for cmd in self.calls], ["curl", "ssh"])
        command = self.calls[0]
        self.assertEqual(command[:-5] + command[-1:], old_command)

    def test_round_trip_exact_receipt_and_deterministic_archive(self):
        payload, out = self._run(self.cfg)
        self.assertEqual(payload, PARSED)
        self.assertIn("CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_ACK", out)
        frame = self.frames[0]
        receipt_len = struct.unpack(">I", frame[:4])[0]
        receipt_bytes = frame[4 : 4 + receipt_len]
        archive = frame[4 + receipt_len :]
        receipt = json.loads(receipt_bytes)
        self.assertEqual(receipt["source_url"], native.SOURCE)
        self.assertEqual(receipt["effective_url"], native.SOURCE)
        self.assertEqual(receipt["http_status"], 200)
        self.assertEqual(receipt["transport_exit"], 0)
        self.assertEqual(receipt["raw_sha256"], hashlib.sha256(RAW).hexdigest())
        self.assertEqual(receipt["raw_bytes"], len(RAW))
        self.assertEqual(receipt["row_count"], 3)
        self.assertEqual(receipt["provider_created_at_raw"], PARSED["meta"]["created_at"])
        self.assertEqual(receipt["gzip_sha256"], hashlib.sha256(archive).hexdigest())
        self.assertEqual(receipt["gzip_bytes"], len(archive))
        self.assertEqual(receipt["producer_repository"], native.REPOSITORY)
        self.assertEqual(receipt["producer_run_id"], "12345")
        self.assertEqual(receipt["producer_run_attempt"], 2)
        self.assertEqual(receipt["producer_commit"], "a" * 40)
        self.assertEqual(receipt["producer_ref"], native.REF)
        self.assertEqual(receipt["producer_workflow"], native.WORKFLOW)
        self.assertTrue(receipt["complete"])
        self.assertEqual(receipt["kind"], "CK_NATIVE_PRODUCER_CAPTURE")
        self.assertEqual(receipt["schema_version"], 1)
        self.assertEqual(set(receipt), {
            "schema_version", "kind", "source_url", "effective_url", "http_status", "transport_exit", "started_at", "finished_at",
            "raw_sha256", "raw_bytes", "row_count", "provider_created_at_raw", "gzip_sha256", "gzip_bytes",
            "producer_repository", "producer_run_id", "producer_run_attempt", "producer_commit", "producer_ref", "producer_workflow", "complete"
        })
        self.assertGreaterEqual(datetime.fromisoformat(receipt["finished_at"]), datetime.fromisoformat(receipt["started_at"]))
        self.assertTrue(receipt["started_at"].endswith("Z"))
        self.assertTrue(receipt["finished_at"].endswith("Z"))
        self.assertEqual(gzip.decompress(archive), RAW)
        self.assertIn(hashlib.sha256(receipt_bytes).hexdigest(), out)
        # Same raw bytes => same gzip bytes despite different collection times.
        self.ack = "ALREADY_STORED"
        _, out2 = self._run(self.cfg)
        n2 = struct.unpack(">I", self.frames[1][:4])[0]
        self.assertEqual(self.frames[1][4+n2:], archive)
        self.assertIn("CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_ACK", out2)

    def test_private_upload_failure_keeps_public_input_no_provider_retry(self):
        for mode in ("timeout", "bad_ack"):
            with self.subTest(mode=mode):
                self.calls.clear()
                self.transfer_error = mode == "timeout"
                self.ack = "BAD" if mode == "bad_ack" else "STORED"
                payload, out = self._run(self.cfg)
                self.assertEqual(payload, PARSED)
                self.assertEqual([c[0] for c in self.calls], ["curl", "ssh"])
                self.assertIn("CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_UNCONFIRMED", out)
                self.assertNotIn("ACK capture_id", out)

    def test_receiver_ack_is_strict_and_failure_no_retry(self):
        for mode in ("WRONG_ID","EXTRA_STDOUT","WRONG_TIME","DUPLICATE","NONZERO_EXIT"):
            with self.subTest(mode=mode):
                self.calls.clear()
                self.ack = mode
                payload, out = self._run(self.cfg)
                self.assertEqual(payload, PARSED)
                self.assertEqual([c[0] for c in self.calls], ["curl","ssh"])
                self.assertIn("CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_UNCONFIRMED", out)
                self.assertNotIn("ACK capture_id", out)

    def test_invalid_complete_data_not_archived(self):
        for raw in (b'{"meta":{},"data":[{}]}', b'{"meta":{"created_at":"stamp"},"data":[]}', b'{"meta":{"created_at":"stamp"},"data":[0]}'):
            with self.subTest(raw=raw):
                self.raw = raw
                self.calls.clear()
                payload, out = self._run(self.cfg)
                self.assertEqual(payload, json.loads(raw))
                self.assertEqual([c[0] for c in self.calls], ["curl"])
                self.assertIn("NOT_ARCHIVED_RESPONSE_VALIDATION", out)
                self.assertEqual(self.frames, [])

    def test_unverified_transport_never_uploaded_public_input_unchanged(self):
        for code, url in [("206", native.SOURCE), ("200", "https://example.invalid/")]:
            with self.subTest(code=code,url=url):
                self.calls.clear()
                self.http_code = code
                self.effective_url = url
                payload, out = self._run(self.cfg)
                self.assertEqual(payload, PARSED)
                self.assertEqual([c[0] for c in self.calls], ["curl"])
                self.assertIn("NOT_ARCHIVED_RESPONSE_VALIDATION", out)
                self.assertEqual(self.frames, [])

    def test_curl_failure_never_retries_by_archiver(self):
        self.transport_error = True
        with self.assertRaises(subprocess.CalledProcessError):
            self._run(self.cfg)
        self.assertEqual([c[0] for c in self.calls], ["curl"])
        self.assertEqual(self.frames, [])

    def test_main_projection_inputs_and_outputs_equivalent(self):
        from unittest.mock import Mock

        def exercise(module, cfg):
            self.calls.clear()
            self.frames.clear()
            previous = {"prior": "frozen"}
            projection = {"meta":{"cards":1}, "cards":[{"sku":"0125","cashUsd":4.0}]}
            def build(*args):
                self.assertEqual(args[0], PARSED)
                return projection
            retail = ModuleType("build_retail_watch_catalog")
            retail.build_catalog_from_api_rows = Mock()
            with ExitStack() as stack:
                stack.enter_context(patch.dict(sys.modules, {"build_retail_watch_catalog": retail}))
                stack.enter_context(patch.object(subprocess, "run", side_effect=self.run_mock))
                stack.enter_context(patch.object(native, "consume_config", return_value=cfg))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                public_root = self.root / "public"
                public_root.mkdir(exist_ok=True)
                stack.enter_context(patch.object(module, "ROOT", public_root))
                replacements = {
                    "load_previous_payload": Mock(return_value=previous),
                    "previous_indexes": Mock(return_value=({}, {}, {})),
                    "mtgch_indexes": Mock(return_value=({}, {})),
                    "fetch_missing_scryfall": Mock(return_value={}),
                    "build_payload": Mock(side_effect=build),
                    "enrich_market_reference_resilient": Mock(side_effect=lambda value, _: value),
                    "enrich_sealed_images": Mock(side_effect=lambda value, _: value),
                    "write_payload_files": Mock(),
                    "write_fast_payload": Mock(),
                    "write_exports": Mock(),
                    "load_historical_payload": Mock(return_value=previous),
                    "write_movers": Mock(),
                }
                for name, mock in replacements.items():
                    stack.enter_context(patch.object(module,name,mock))
                self.assertEqual(module.main(),0)
            return {
                "curl_requests":[c[-1] for c in self.calls if c[0]=="curl"],
                "build":replacements["build_payload"].call_args,
                "payload":replacements["write_payload_files"].call_args,
                "fast":replacements["write_fast_payload"].call_args,
                "exports":replacements["write_exports"].call_args,
                "movers":replacements["write_movers"].call_args,
                "retail":retail.build_catalog_from_api_rows.call_args,
            }

        old = exercise(baseline, None)
        self.assertEqual(old["curl_requests"].count(native.SOURCE), 1)
        self.assertEqual(exercise(current, self.cfg), old)
        self.ack = "BAD"
        self.assertEqual(exercise(current, self.cfg), old)

    def test_config_requires_scoped_identity_and_removes_secrets(self):
        root = self.root / "repo"
        root.mkdir()
        names = native.SECRET_NAMES
        env = {
            names[0]: self.cfg.key, names[1]: self.cfg.known_hosts, names[2]: self.cfg.destination,
            native.ENABLE_NAME:"1",
            "RUNNER_TEMP": str(self.root), "GITHUB_ACTIONS":"true", "GITHUB_REPOSITORY": native.REPOSITORY,
            "GITHUB_REF":native.REF, "GITHUB_WORKFLOW_REF":f"{native.REPOSITORY}/{native.WORKFLOW}@{native.REF}",
            "GITHUB_RUN_ID":"12345", "GITHUB_RUN_ATTEMPT":"2"
        }
        out = io.StringIO()
        def git_mock(cmd, **kwargs):
            self.assertEqual(cmd, ["git","rev-parse","HEAD"])
            self.assertFalse(any(k in os.environ for k in names))
            return subprocess.CompletedProcess(cmd,0,"a"*40+"\n","")
        with patch.dict(os.environ,env,clear=True), patch.object(subprocess,"run",side_effect=git_mock), contextlib.redirect_stdout(out):
            cfg = native.consume_config(root)
            self.assertEqual(cfg, self.cfg)
            self.assertFalse(any(k in os.environ for k in names))
        self.assertNotIn(self.cfg.key, out.getvalue())
        invalid = [
            {names[2]:"root@test.invalid"}, {names[2]:""}, {"RUNNER_TEMP":str(root)},
            {"GITHUB_REF":"refs/heads/untrusted"}, {native.ENABLE_NAME:""}, {native.ENABLE_NAME:"true"},
        ]
        for change in invalid:
            with self.subTest(change=change), patch.dict(os.environ,env|change,clear=True), patch.object(subprocess,"run",side_effect=AssertionError("unexpected git")), contextlib.redirect_stdout(out):
                self.assertIsNone(native.consume_config(root))
                self.assertFalse(any(k in os.environ for k in names))
        self.assertNotIn(self.cfg.key, out.getvalue())


if __name__ == "__main__":
    unittest.main()
