import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hareruya_catalog_mode as mode
import hareruya_catalog_rotation as rotation

CATCHUP = "2026-12-10T00:11:00Z"


def complete_meta():
    at = "2026-12-10T08:00:00Z"
    state = {"partitions": [{"id": "223", "name": "SLD", "language": language}
                            for language in ("EN", "JP")]}
    campaign = rotation.ensure_campaign(state, at)
    for part in state["partitions"]:
        part["lastVerifiedPass"] = {"verified": True, "campaignId": campaign["id"],
                                    "scopeSha256": rotation.scope_digest(part), "completedAt": at}
        part["lastPassSummary"] = {"verified": True}
        part["lastPageAttempt"] = {"httpStatus": 200}
    return {"catalogRotation": state, "catalogCoverage": rotation.coverage(state, at)}


class CatalogModeTests(unittest.TestCase):
    def test_missing_legacy_or_partial_coverage_uses_catchup(self):
        for meta in (None, {}, {"catalogCoverage": {}},
                     {"catalogCoverage": {"verifiedCoverage": {"complete": False}}}):
            with self.subTest(meta=meta):
                self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])

    def test_consistent_completed_campaign_restores_normal_rotation(self):
        meta = complete_meta()
        before = copy.deepcopy(meta)
        for minute in (11, 41, 71):
            at = datetime(2026, 12, 10, tzinfo=timezone.utc) + timedelta(minutes=minute)
            result = mode.choose_mode("schedule", "false", meta, at)
            self.assertFalse(result["unfinishedOnly"])
            self.assertTrue(result["coverageComplete"])
            self.assertEqual(result["reason"], "scheduled_normal_rotation")
        self.assertEqual(meta, before)

    def test_manual_choice_is_respected_regardless_of_coverage(self):
        for meta in (None, {}, complete_meta()):
            for value in ("true", "false"):
                with self.subTest(value=value, has_meta=bool(meta)):
                    self.assertEqual(mode.choose_mode("workflow_dispatch", value, meta),
                                     {"unfinishedOnly": value == "true", "reason": "manual_choice"})

    def test_manual_boolean_parsing_is_strict(self):
        for value in ("True", "FALSE", "1", "", None, True, False, "true\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mode.choose_mode("workflow_dispatch", value, {})

    def test_invalid_complete_flag_or_counts_cannot_claim_completion(self):
        for changes in ({"complete": "true"}, {"complete": 1}, {"partitions": 0},
                        {"partitions": -1}, {"partitions": "2"}, {"partitions": True},
                        {"verifiedPartitions": 1}, {"verifiedPartitions": 2.0},
                        {"unresolvedPartitions": 1}, {"unresolvedPartitions": False}):
            with self.subTest(changes=changes):
                meta = complete_meta()
                meta["catalogCoverage"]["verifiedCoverage"].update(changes)
                self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])

    def test_empty_directory_cannot_claim_completion(self):
        meta = complete_meta()
        meta["catalogRotation"]["partitions"] = []
        proof = meta["catalogCoverage"]["verifiedCoverage"]
        proof.update(partitions=0, verifiedPartitions=0, unresolvedPartitions=0, complete=True)
        self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])

    def test_stale_summary_does_not_hide_new_scope_or_unfinished_pass(self):
        mutations = [
            lambda r: r["partitions"].append({"id": "431", "name": "SLZ", "language": "EN"}),
            lambda r: r["partitions"][0].update(auditPass={"nextExpectedPage": 2}),
            lambda r: r["partitions"][0].update(lastPageAttempt={"status": "unresolved"}),
            lambda r: r["partitions"][0].update(sort="default", order="ASC"),
            lambda r: r["campaign"].update(id="new-campaign"),
        ]
        for mutation in mutations:
            meta = complete_meta()
            mutation(meta["catalogRotation"])
            self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])

    def test_malformed_nested_structures_fall_back_to_catchup(self):
        for value in (None, [], "complete", 2):
            for field in ("catalogCoverage", "catalogRotation"):
                with self.subTest(field=field, value=value):
                    meta = complete_meta()
                    meta[field] = value
                    self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])
        meta = complete_meta()
        meta["catalogRotation"]["partitions"] = [None]
        self.assertTrue(mode.choose_mode("schedule", "false", meta, CATCHUP)["unfinishedOnly"])

    def test_long_lived_unresolved_scope_cannot_starve_freshness_slots(self):
        meta = complete_meta()
        state = meta["catalogRotation"]
        state["partitions"][0]["lastPageAttempt"] = {"status": "unresolved", "httpStatus": 404}
        meta["catalogCoverage"] = rotation.coverage(state, CATCHUP)
        before = copy.deepcopy(meta)
        start = datetime(2026, 12, 10, 0, 11, tzinfo=timezone.utc)
        choices = [mode.choose_mode("schedule", "false", meta, start + timedelta(minutes=30 * n))
                   for n in range(9)]
        self.assertEqual([x["unfinishedOnly"] for x in choices], [True, True, False] * 3)
        self.assertEqual([x["cyclePosition"] for x in choices], [1, 2, 3] * 3)
        self.assertTrue(all(x["coverageComplete"] is False for x in choices))
        self.assertEqual([x["reason"] for x in choices[2::3]], ["scheduled_freshness_rotation"] * 3)
        self.assertEqual(meta, before)

    def test_missing_coverage_still_keeps_freshness_slot_without_complete_claim(self):
        result = mode.choose_mode("schedule", "false", {}, "2026-12-10T01:11:00Z")
        self.assertFalse(result["unfinishedOnly"])
        self.assertFalse(result["coverageComplete"])
        self.assertEqual(result["reason"], "scheduled_freshness_rotation")

    def test_absent_time_uses_current_utc_not_old_quote_or_campaign_time(self):
        meta = {"generatedAt": CATCHUP, "lastAttemptAt": CATCHUP,
                "catalogRotation": {"campaign": {"startedAt": CATCHUP}}}
        now = datetime(2026, 12, 10, 1, 11, tzinfo=timezone.utc)
        with patch.object(mode, "now_utc", return_value=now) as clock:
            result = mode.choose_mode("schedule", "false", meta)
        clock.assert_called_once_with()
        self.assertEqual(result["slotStartAt"], "2026-12-10T01:00:00+00:00")
        self.assertEqual(result["reason"], "scheduled_freshness_rotation")

    def test_slot_is_utc_stable_and_rejects_naive_or_invalid_time(self):
        self.assertEqual(mode.utc_slot("2026-12-10T09:11:00+08:00"),
                         mode.utc_slot("2026-12-10T01:11:00Z"))
        for at in ("2026-12-10T01:11:00", "not-a-time", datetime(2026, 12, 10), 42):
            with self.subTest(at=at), self.assertRaises(ValueError):
                mode.choose_mode("schedule", "false", {}, at)

    def test_manual_choice_ignores_freshness_slot_and_does_not_need_clock(self):
        with patch.object(mode, "now_utc", side_effect=AssertionError("manual must not read time")):
            for value in ("true", "false"):
                self.assertEqual(mode.choose_mode("workflow_dispatch", value, {}, "invalid-time"),
                                 {"unfinishedOnly": value == "true", "reason": "manual_choice"})

    def test_cli_uses_prepared_snapshot_and_appends_only_mode_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "hareruya_prices.json"
            output = Path(temp) / "github-output"
            source.write_text(json.dumps({"meta": complete_meta(), "items": [{"buy": {"EN": 700}}]}))
            original = source.read_bytes()
            output.write_text("other_output=preserved\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(mode.main(["--source", str(source), "--event", "schedule",
                                            "--github-output", str(output)]), 0)
            self.assertEqual(output.read_text(), "other_output=preserved\nunfinished_only=false\n")
            self.assertEqual(source.read_bytes(), original)

    def test_cli_invalid_json_or_missing_file_uses_catchup(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "snapshot.json"
            for content in (None, "broken json", "[]"):
                if content is not None:
                    source.write_text(content)
                result = io.StringIO()
                with contextlib.redirect_stdout(result):
                    mode.main(["--source", str(source), "--event", "schedule", "--at", CATCHUP])
                self.assertTrue(json.loads(result.getvalue())["unfinishedOnly"])

    def test_cli_rejects_invalid_manual_input(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            mode.main(["--event", "workflow_dispatch", "--manual-unfinished-only", "yes"])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
