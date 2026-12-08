"""Opt-in preservation of the *existing* official CK singles response.

The public producer is not an archive. Keep transport bytes, keys and framed
upload outside its repository, and never create a public artifact. Failure of
the optional private archive does not replay the request or stop the public
projection after its successful collection.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from typing import Any, Callable

SOURCE = "https://api.cardkingdom.com/api/v2/pricelist"
REPOSITORY = "tdbxg/ck-mtg-buylist-viewer"
REF = "refs/heads/main"
WORKFLOW = ".github/workflows/update-buylist.yml"
REMOTE_COMMAND = "ingest-ck-native-v1"
ENABLE_NAME = "CK_NATIVE_CAPTURE_ENABLED"
SECRET_NAMES = (
    "CK_NATIVE_CAPTURE_SSH_KEY",
    "CK_NATIVE_CAPTURE_SSH_KNOWN_HOSTS",
    "CK_NATIVE_CAPTURE_SSH_DESTINATION",
)


@dataclass(frozen=True)
class CaptureConfig:
    key: str = field(repr=False)
    known_hosts: str = field(repr=False)
    destination: str = field(repr=False)
    runner_temp: Path
    run_id: int
    run_attempt: int
    commit: str


def _warn(code: str) -> None:
    # Constant classifications only. Never print exception, transport response,
    # frame, command containing transport details, private host or credentials.
    print(f"::warning title=CK native private archive::{code}", flush=True)


def consume_config(root: Path) -> CaptureConfig | None:
    """Consume scoped secrets before starting any child subprocess."""
    values = tuple(os.environ.pop(name, "") for name in SECRET_NAMES)
    enabled = os.environ.pop(ENABLE_NAME, "")
    if enabled != "1":
        _warn("CK_NATIVE_CAPTURE_DISABLED_EXPLICIT_OPT_IN_REQUIRED")
        return None
    if not any(values):
        _warn("CK_NATIVE_CAPTURE_DISABLED_NO_SCOPED_CONFIGURATION")
        return None
    key, known_hosts, destination = values
    try:
        if not all(values):
            raise ValueError("partial configuration")
        if not re.fullmatch(r"ck-native-ingest@[A-Za-z0-9][A-Za-z0-9.\-]*", destination):
            raise ValueError("dedicated receiver required")
        if not key.strip() or not known_hosts.strip():
            raise ValueError("empty credentials")
        runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        if not runner_temp.is_dir() or runner_temp.is_relative_to(root.resolve()):
            raise ValueError("private runner directory required")
        if (
            os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != REPOSITORY
            or os.environ.get("GITHUB_REF") != REF
            or os.environ.get("GITHUB_WORKFLOW_REF") != f"{REPOSITORY}/{WORKFLOW}@{REF}"
        ):
            raise ValueError("unexpected producer identity")
        run_id = int(os.environ["GITHUB_RUN_ID"])
        run_attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
        if run_id <= 0 or run_attempt <= 0:
            raise ValueError("invalid run identity")
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            cwd=root,
            timeout=10,
        ).stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("invalid checkout commit")
        return CaptureConfig(key, known_hosts, destination, runner_temp, run_id, run_attempt, commit)
    except (KeyError, ValueError, OSError, subprocess.SubprocessError):
        _warn("CK_NATIVE_CAPTURE_DISABLED_INVALID_SCOPED_CONFIGURATION")
        return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_hash(path: Path) -> tuple[str, int]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
            total += len(chunk)
    return hasher.hexdigest(), total


def _write_private(path: Path, data: bytes) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(data)


def _archive_response(
    cfg: CaptureConfig,
    workdir: Path,
    raw: bytes,
    payload: Any,
    transport: subprocess.CompletedProcess[bytes],
    started: str,
    finished: str,
) -> tuple[Path, bytes]:
    """Validate transport and assemble receipt plus byte-preserving archive."""
    lines = transport.stdout.decode("ascii").splitlines()
    if transport.returncode != 0 or lines != ["200", SOURCE]:
        raise ValueError("unexpected final HTTP status or effective URL")
    if not isinstance(payload, dict):
        raise ValueError("unexpected response")
    meta = payload.get("meta")
    rows = payload.get("data")
    if not isinstance(meta, dict) or not isinstance(rows, list) or not rows:
        raise ValueError("incomplete response shape")
    if not isinstance(meta.get("created_at"), str) or not meta["created_at"].strip():
        raise ValueError("missing provider timestamp")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("unexpected row shape")

    gzip_path = workdir / "raw.json.gz"
    with gzip_path.open("xb") as gz_out:
        # The temporary directory is private; set the file mode explicitly too.
        os.chmod(gzip_path, 0o600)
        with gzip.GzipFile(filename="", mode="wb", fileobj=gz_out, mtime=0, compresslevel=6) as archive:
            archive.write(raw)
    gzip_sha, gzip_bytes = _file_hash(gzip_path)
    receipt = {
        "schema_version": 1,
        "kind": "CK_NATIVE_PRODUCER_CAPTURE",
        "source_url": SOURCE,
        "effective_url": SOURCE,
        "http_status": 200,
        "transport_exit": 0,
        "started_at": started,
        "finished_at": finished,
        "raw_sha256": _sha(raw),
        "raw_bytes": len(raw),
        "row_count": len(rows),
        "provider_created_at_raw": meta["created_at"],
        "gzip_sha256": gzip_sha,
        "gzip_bytes": gzip_bytes,
        "producer_repository": REPOSITORY,
        "producer_run_id": str(cfg.run_id),
        "producer_run_attempt": cfg.run_attempt,
        "producer_commit": cfg.commit,
        "producer_ref": REF,
        "producer_workflow": WORKFLOW,
        "complete": True,
    }
    receipt_bytes = json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return gzip_path, receipt_bytes


def _upload(cfg: CaptureConfig, workdir: Path, gzip_path: Path, receipt: bytes) -> str:
    capture_id = _sha(receipt)
    key_path = workdir / "private_receiver_key"
    hosts_path = workdir / "private_receiver_known_hosts"
    frame_path = workdir / "private_receiver_frame"
    _write_private(key_path, (cfg.key.rstrip("\r\n") + "\n").encode("utf-8"))
    _write_private(hosts_path, (cfg.known_hosts.rstrip("\r\n") + "\n").encode("utf-8"))
    with os.fdopen(os.open(frame_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as frame:
        frame.write(struct.pack(">I", len(receipt)))
        frame.write(receipt)
        with gzip_path.open("rb") as archive:
            shutil.copyfileobj(archive, frame)

    command = [
        "ssh", "-F", "/dev/null", "-T",
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "IdentityAgent=none",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", f"UserKnownHostsFile={hosts_path}",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "ClearAllForwardings=yes",
        "-o", "PermitLocalCommand=no",
        "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=10",
        "-o", "ServerAliveCountMax=2",
        "-o", "LogLevel=ERROR",
        "-i", str(key_path),
        cfg.destination,
        REMOTE_COMMAND,
    ]
    with frame_path.open("rb") as frame:
        result = subprocess.run(command, stdin=frame, capture_output=True, timeout=180)
    # Require one exact acknowledgement object from this receiver. An
    # ambiguous response, including extra stdout, never proves durability.
    if result.returncode != 0:
        raise RuntimeError("private receiver exited unsuccessfully")
    try:
        if not result.stdout.endswith(b"\n") or len(result.stdout.splitlines()) != 1 or len(result.stdout) > 1024:
            raise ValueError("unexpected acknowledgement framing")
        def unique_fields(pairs):
            out = {}
            for name, value in pairs:
                if name in out:
                    raise ValueError("duplicate acknowledgement field")
                out[name] = value
            return out
        ack = json.loads(result.stdout, object_pairs_hook=unique_fields)
        if (
            not isinstance(ack, dict)
            or set(ack) != {"status", "capture_id", "received_at"}
            or ack["status"] not in ("STORED", "ALREADY_STORED")
            or ack["capture_id"] != capture_id
            or not isinstance(ack["received_at"], str)
            or not ack["received_at"].endswith("Z")
        ):
            raise ValueError("unexpected acknowledgement")
        received = datetime.fromisoformat(ack["received_at"].replace("Z", "+00:00"))
        if received.tzinfo is None or received.utcoffset() != timezone.utc.utcoffset(received):
            raise ValueError("unexpected receipt timestamp")
    except (TypeError, ValueError):
        raise RuntimeError("private receiver did not acknowledge the capture") from None
    return capture_id


def fetch_singles(
    *,
    cfg: CaptureConfig | None,
    curl_command: list[str],
    original_fetch: Callable[[], Any],
) -> Any:
    """Exactly one existing curl collection path, with or without archive.

    Once curl is invoked, never fall back to another fetch. Archive/transfer
    errors cannot discard a parsed successful response needed for publication.
    """
    if cfg is None:
        return original_fetch()
    try:
        private = tempfile.TemporaryDirectory(prefix="ck-native-private-", dir=cfg.runner_temp)
    except OSError:
        _warn("CK_NATIVE_CAPTURE_DISABLED_PRIVATE_TEMP_UNAVAILABLE")
        return original_fetch()
    with private as directory:
        workdir = Path(directory)
        raw_path = workdir / "raw.json"
        try:
            _write_private(raw_path, b"")
        except OSError:
            _warn("CK_NATIVE_CAPTURE_DISABLED_PRIVATE_TEMP_UNAVAILABLE")
            return original_fetch()
        # Keep all existing request and retry flags. Only separate output bytes
        # from curl's final HTTP/effective-URL metadata, without an extra call.
        capture_command = [
            *curl_command[:-1],
            "--output", str(raw_path),
            "--write-out", "%{http_code}\\n%{url_effective}\\n",
            curl_command[-1],
        ]
        started = _utc_now()
        transport = subprocess.run(capture_command, check=True, capture_output=True)
        finished = _utc_now()
        raw = raw_path.read_bytes()
        payload = json.loads(raw)
        # From this point, public projection can proceed even if archival fails.
        try:
            gzip_path, receipt = _archive_response(cfg, workdir, raw, payload, transport, started, finished)
        except (ValueError, OSError):
            _warn("CK_NATIVE_CAPTURE_NOT_ARCHIVED_RESPONSE_VALIDATION_OR_IO_FAILED")
            return payload
        try:
            capture_id = _upload(cfg, workdir, gzip_path, receipt)
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            _warn("CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_UNCONFIRMED")
            return payload
        print(f"CK_NATIVE_CAPTURE_PRIVATE_UPLOAD_ACK capture_id={capture_id}", flush=True)
        return payload
