# Server-owned CK Hourly Trigger

The server timer requests the existing CK workflow every hour at minute 47.
GitHub still collects CK and publishes the same nine CK-owned data files.
The existing restricted notification script and atomic server publisher are
reused. No Mac or logged-in desktop session is required.

The completion notification accepts both the original workflow name and the
`CK hourly *` run title. Its job also checks the fixed CK workflow ID before
using the existing restricted sync receiver; unrelated workflows cannot notify it.
The live regression found that the relayed run's completion event did not start
that second workflow, even after the title filter was expanded. Hourly runs
therefore call the same restricted notifier directly in a separate read-only
job, after a successful capture or a freshness-covered skip. This does not add
a collector, key or publication implementation. The original notification and
server polling timer remain as fallbacks.

The server uses a new, explicitly authorized deploy key for this repository.
The private key remains root-only on the server and is passed to the restricted
service through systemd LoadCredential. A writable deploy key grants repository
write access, not cryptographically branch-limited access. The implementation
only pushes `ck-hourly-trigger`, preserving current main's tree plus a single
public `ck-hourly/request.json`. It never pushes main. A future migration to a
dedicated Actions-only App/token can narrow this credential capability.

The push relay has Contents:read and Actions:write only for its ephemeral token.
It validates the fixed repository, workflow, UTC slot, deterministic request ID
and request age before dispatching `update-buylist.yml` on main. Existing or
active CK requests are not blindly duplicated. Git transport uses GitHub's SSH
443 endpoint with its officially published Ed25519 host key pinned.

The original GitHub hourly cron remains as fallback. A freshness job runs after
the original shared concurrency lock has been acquired; it suppresses redundant
fallback captures and already-covered explicit slots. Manual refreshes without
an hourly slot remain available. Capture, native archival settings, validation,
the 600-commit weekly history and nine-file publication ownership are unchanged.

The server stores a pending push before sending it. An unclear push outcome is
reconciled against the remote branch, not blindly retried. Requests and actual
publication are separate states. Success requires the verified public metadata
and the comparison page to reference the same new CK generation. Failure or an
unverified publication leaves a non-success state and an actionable journal
record; it never fabricates a successful data update or rewrites source times.

Operations:

```sh
systemctl status mtg-ck-hourly.timer mtg-ck-hourly.service
journalctl -u mtg-ck-hourly.service --no-pager -n 30
cat /var/lib/mtg-ck-hourly/state.json
```

Rollback: disable only `mtg-ck-hourly.timer`, revoke only its dedicated repository
deploy key, and remove the added relay/freshness wiring with a scoped revert.
Do not stop the shared publisher or Japan collectors and do not delete history,
notice/email state, previous releases or existing keys. GitHub fallback remains.
