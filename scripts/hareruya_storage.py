"""Lossless storage for the full Hareruya capture, including rotation state.

The tracked .json.gz is authoritative between runs. A present working JSON
always wins: it may contain capture progress not yet archived. Neither prepare
nor a reader replaces it with an older archive. Corruption fails closed.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "hareruya_prices.json"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate capture JSON key: " + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Non-JSON numeric constant: " + value)


def _load(stream):
    return json.load(stream, object_pairs_hook=_unique_object, parse_constant=_reject_constant)


def capture_paths(path=DEFAULT_PATH):
    path = Path(path)
    runtime = path.with_suffix("") if path.suffix == ".gz" else path
    return runtime, Path(str(runtime) + ".gz")


def resolve_capture_path(path=DEFAULT_PATH):
    runtime, archive = capture_paths(path)
    return runtime if runtime.exists() else archive if archive.exists() else runtime


def read_capture(path=DEFAULT_PATH):
    source = resolve_capture_path(path)
    opener = gzip.open if source.suffix == ".gz" else open
    with opener(source, "rt", encoding="utf-8") as stream:
        return _load(stream)


def digest(path, compressed=False):
    result, size = hashlib.sha256(), 0
    with (gzip.open(path, "rb") if compressed else open(path, "rb")) as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
            size += len(block)
    return result.hexdigest(), size


def inspect_capture(path):
    # Explicit path: validation must not silently choose a sibling file.
    opener = gzip.open if Path(path).suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        data = _load(stream)
    if (not isinstance(data, dict) or not isinstance(data.get("meta"), dict)
            or not isinstance(data.get("items"), list) or not data["items"]
            or not all(isinstance(row, dict) for row in data["items"])):
        raise ValueError("Missing or empty Hareruya capture; recover the previous snapshot before continuing")
    if type(data["meta"].get("items")) is not int or data["meta"]["items"] != len(data["items"]):
        raise ValueError("Hareruya metadata count does not match the complete capture")
    generated_at = data["meta"].get("generatedAt")
    if not isinstance(generated_at, str) or not generated_at:
        raise ValueError("Hareruya capture requires its original generatedAt timestamp")
    try:
        timestamp = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Invalid Hareruya capture generatedAt timestamp") from error
    if timestamp.tzinfo is None:
        raise ValueError("Hareruya capture generatedAt must include its timezone")
    return {"items": len(data["items"]), "generatedAt": data["meta"].get("generatedAt"),
            "languages": dict(sorted(Counter(str(row.get("language", "")) for row in data["items"]).items())),
            "metadataSha256": hashlib.sha256(json.dumps(data["meta"], sort_keys=True,
                ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}


def prepare(path=DEFAULT_PATH):
    runtime, archive = capture_paths(path)
    if runtime.exists():
        return {"operation": "retainedWorkingJson", **inspect_capture(runtime)}
    # Validate the archive before touching the runtime file. Missing/corrupt
    # input is an error, never an instruction to initialize an empty capture.
    info = inspect_capture(archive)
    runtime.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=runtime.name + ".", suffix=".tmp", dir=runtime.parent)
    try:
        with os.fdopen(fd, "wb") as output, gzip.open(archive, "rb") as source:
            shutil.copyfileobj(source, output, 1024 * 1024)
        raw_sha, raw_bytes = digest(temporary)
        if (raw_sha, raw_bytes) != digest(archive, compressed=True):
            raise ValueError("Decompressed snapshot does not match its archive")
        os.replace(temporary, runtime)
        return {"operation": "preparedWorkingJson", **info, "rawSha256": raw_sha, "rawBytes": raw_bytes}
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def archive_capture(path=DEFAULT_PATH):
    runtime, archive = capture_paths(path)
    info = inspect_capture(runtime)
    raw_sha, raw_bytes = digest(runtime)
    fd, temporary = tempfile.mkstemp(prefix=archive.name + ".", suffix=".tmp", dir=archive.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            with gzip.GzipFile(filename="", mode="wb", fileobj=output, compresslevel=9, mtime=0) as zipped:
                with runtime.open("rb") as source:
                    shutil.copyfileobj(source, zipped, 1024 * 1024)
        if digest(temporary, compressed=True) != (raw_sha, raw_bytes) or digest(runtime) != (raw_sha, raw_bytes):
            raise ValueError("Capture changed during archival; previous archive retained")
        compressed_sha, compressed_bytes = digest(temporary)
        os.replace(temporary, archive)
        return {"schemaVersion": 1, "storage": "lossless-gzip", "operation": "archivedWorkingJson",
                "runtimeFile": runtime.name, "archiveFile": archive.name, **info,
                "rawSha256": raw_sha, "rawBytes": raw_bytes,
                "archiveSha256": compressed_sha, "archiveBytes": compressed_bytes}
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "archive"))
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    result = prepare(args.path) if args.operation == "prepare" else archive_capture(args.path)
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(encoded, encoding="utf-8")
    print(encoded, end="")


if __name__ == "__main__":
    main()
