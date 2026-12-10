"""Choose catch-up for scheduled runs without changing manual capture choices."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from hareruya_catalog_rotation import verified_coverage


def parse_bool(value):
    if value not in ("true", "false"):
        raise ValueError("manual unfinished-only must be exactly true or false")
    return value == "true"


def complete_counts(value):
    if not isinstance(value, dict) or value.get("complete") is not True:
        return False
    counts = [value.get(k) for k in ("partitions", "verifiedPartitions", "unresolvedPartitions")]
    return (all(type(n) is int for n in counts) and counts[0] > 0
            and counts[1] == counts[0] and counts[2] == 0)


def proven_complete(meta):
    if not isinstance(meta, dict):
        return False
    coverage = meta.get("catalogCoverage")
    saved = coverage.get("verifiedCoverage") if isinstance(coverage, dict) else None
    if not complete_counts(saved):
        return False
    rotation = meta.get("catalogRotation")
    if not isinstance(rotation, dict):
        return False
    try:
        current = verified_coverage(rotation)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    if not complete_counts(current):
        return False
    # A stale complete summary must not hide new scopes or an interrupted pass.
    for key in ("campaignId", "scopeSha256", "partitions", "verifiedPartitions", "unresolvedPartitions", "byLanguage"):
        if saved.get(key) != current.get(key):
            return False
    return bool(current.get("campaignId")) and bool(current.get("scopeSha256"))


def now_utc():
    return datetime.now(timezone.utc)


def utc_slot(at=None):
    """Fixed UTC half-hour slots; positions 1/2 catch up and 3 refreshes."""
    at = now_utc() if at is None else at
    if isinstance(at, str):
        at = datetime.fromisoformat(at.replace("Z", "+00:00"))
    if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("catalog mode time must include a UTC offset")
    at = at.astimezone(timezone.utc)
    ordinal = int(at.timestamp() // 1800)
    return {"evaluatedAt": at.isoformat(timespec="seconds"),
            "slotStartAt": datetime.fromtimestamp(ordinal * 1800, timezone.utc).isoformat(timespec="seconds"),
            "slotOrdinal": ordinal, "cyclePosition": ordinal % 3 + 1}


def choose_mode(event_name, manual_unfinished_only, meta, at=None):
    manual = parse_bool(manual_unfinished_only)
    if event_name != "schedule":
        return {"unfinishedOnly": manual, "reason": "manual_choice"}
    complete = proven_complete(meta)
    slot = utc_slot(at)
    freshness_turn = slot["cyclePosition"] == 3
    # Failed/empty-unproven scopes must not starve already-verified prices.
    # This choice never clears cooldowns or declares the directory complete.
    reason = ("scheduled_normal_rotation" if complete else
              "scheduled_freshness_rotation" if freshness_turn else "scheduled_unfinished_catalog")
    return {"unfinishedOnly": not complete and not freshness_turn, "reason": reason,
            "coverageComplete": complete, **slot}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("hareruya_prices.json"))
    parser.add_argument("--event", required=True)
    parser.add_argument("--manual-unfinished-only", choices=("true", "false"), default="false")
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--at", help="Timezone-aware evaluation time; defaults to current UTC, never quote time")
    args = parser.parse_args(argv)
    meta = None
    if args.event == "schedule":
        try:
            payload = json.loads(args.source.read_text(encoding="utf-8"))
            meta = payload.get("meta") if isinstance(payload, dict) else None
        except (OSError, ValueError):
            # Missing/legacy/malformed coverage never becomes a complete claim.
            # The collector still validates its own source; this does not repair it.
            pass
    result = choose_mode(args.event, args.manual_unfinished_only, meta, args.at)
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write("unfinished_only=" + str(result["unfinishedOnly"]).lower() + "\n")
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
