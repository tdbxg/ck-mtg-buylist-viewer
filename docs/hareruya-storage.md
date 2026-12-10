# Full Hareruya snapshot storage

`hareruya_prices.json.gz` stores the complete capture in Git. It is a lossless
gzip of the original JSON bytes, including every quote, original timestamp,
identity field, history field and catalog rotation checkpoint. The compact
`hareruya_prices_light.json.gz` and `hareruya_prices_fast.json.gz` are separate
browser projections and must never replace this full source.

Before capture or identity-only rebuilding:

```sh
python scripts/hareruya_storage.py prepare
```

This validates and decompresses the tracked snapshot to the ignored runtime
`hareruya_prices.json`. If a working JSON already exists, it is retained and
validated: it may contain unfinished capture progress newer than the archive.
Readers also accept a gzip-only checkout without writing a runtime file. A bad
or missing snapshot raises an error; it never initializes an empty capture.
When updating a local checkout that already has runtime JSON, inspect its
capture time and progress before choosing a different snapshot. Do not overwrite
unpublished progress merely because another archive is present.

After producing and validating a snapshot:

```sh
python scripts/hareruya_storage.py archive --receipt .cache/hareruya-storage/storage-receipt.json
```

Archival streams the original bytes into a deterministic gzip temporary file,
checks the complete decompressed SHA-256 and byte count, then atomically replaces
the archive. It also checks that the runtime file did not change during archival.
Malformed JSON, duplicate keys, non-JSON numeric values, missing timestamps and
metadata row-count mismatches are rejected. The receipt contains raw/compressed
hashes and sizes, row/language counts, original capture time and a metadata hash.

The Hareruya workflow runs prepare/archive in normal, catalog-only and
identity-only modes. It stages the gzip and removes the old JSON from the Git
index while keeping the working file. The CK workflow only prepares the shared
snapshot for its existing readers; it does not modify or archive Hareruya raw
data, and CK state and scheduling are unchanged.

If a future Hareruya run fails after successful archival, Actions retains a
14-day `hareruya-capture-<run_id>-<run_attempt>` artifact containing only the full
public raw gzip and its storage receipt. To recover, download that artifact to a
separate directory, compare the archive and decompressed hashes with its receipt,
and inspect the capture time and rotation state against the current branch before
resuming. Do not blindly replace a newer capture. Email/notice state, credentials,
private configuration and unrelated files are never included in this artifact.

The initial tracked-data migration must wait until old workflow writers finish;
otherwise their JSON updates can conflict with the deletion during publication.
The migration changes representation only, not any row or field. Historical Git
commits and external notice state are untouched.
