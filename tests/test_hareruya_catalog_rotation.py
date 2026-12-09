import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hareruya_catalog_rotation as rotation


def listing(product, page=1, last=1):
    return f'''<p class="count_number">{last * 60}</p><li class="itemList">
    <a class="itemName" href="/ja/purchase/detail/{product}?lang=EN">【Foil】(001)《甲/Example Card》[SLD]</a>
    <p class="itemDetail__price">¥ 1,200</p></li>
    <a class="page_last" href="/ja/purchase/search?cardset=223&amp;language%5B%5D=2&amp;purchaseFlg=1&amp;sort=price&amp;order=DESC&amp;page={last}">最後</a>'''


def series_form(ids=range(1, 105)):
    return '<select name="cardset">' + ''.join(f'<option value="{i}">Series {i}</option>' for i in ids) + '</select>'


class RotationTests(unittest.TestCase):
    def test_series_form_placeholder_without_value_is_ignored(self):
        html = '<select name="cardset"><option value>none</option>' + ''.join(f'<option value="{i}">Series {i}</option>' for i in range(1, 105)) + '</select>'
        self.assertEqual(len(rotation.discover_partitions(html)["partitions"]), 104)

    def test_daily_discovery_preserves_split_cursors_current_position_and_history(self):
        state = {"version":2, "cursor":1, "partitions":[
            {"id":"2", "name":"Old Name", "foil":0, "nextPage":5, "completedPasses":9,
             "completedAt":"2026-12-08T00:00:00Z"},
            {"id":"2", "name":"Old Name", "foil":1, "nextPage":7},
            {"id":"999", "name":"Disappeared series", "nextPage":3}],
            "lastRun":{"rows":70}, "blockedUntil":"2026-12-09T00:00:00Z"}
        before = deepcopy(state)
        result = rotation.merge_discovered_partitions(state, series_form(), "2026-12-10T00:00:00Z")
        self.assertEqual(state, before)
        self.assertEqual(result["cursor"], 1)
        for index, part in enumerate(before["partitions"]):
            for field in ("nextPage", "foil", "completedAt", "completedPasses"):
                self.assertEqual(result["partitions"][index].get(field), part.get(field))
        self.assertEqual(result["partitions"][0]["name"], "Series 2")
        self.assertFalse(result["partitions"][2]["listedInLatestCatalog"])
        self.assertEqual(sum(p["id"] == "2" for p in result["partitions"]), 2)
        self.assertEqual(result["lastRun"], before["lastRun"])
        self.assertEqual(result["blockedUntil"], before["blockedUntil"])
        self.assertEqual(result["discovery"]["retainedUnlistedSeries"], ["999"])
        self.assertEqual(len(result["discovery"]["addedSeries"]), 103)
        self.assertEqual(len(result["discovery"]["sourceSha256"]), 64)

    def test_discovery_due_daily_and_failure_backoff(self):
        self.assertTrue(rotation.discovery_due({}, "2026-12-10T00:00:00Z"))
        state = {"discovery":{"lastAttemptAt":"2026-12-09T12:00:00Z", "error":None}}
        self.assertFalse(rotation.discovery_due(state, "2026-12-10T00:00:00Z"))
        self.assertTrue(rotation.discovery_due(state, "2026-12-10T12:00:00Z"))
        state["discovery"]["error"] = "ValueError: incomplete form"
        self.assertFalse(rotation.discovery_due(state, "2026-12-09T17:59:00Z"))
        self.assertTrue(rotation.discovery_due(state, "2026-12-09T18:00:00Z"))

    def test_malformed_or_duplicate_discovery_cannot_mutate_old_state(self):
        state = self.state(); before = deepcopy(state)
        for html in ['<html>maintenance</html>', series_form([1] * 104)]:
            with self.assertRaises(ValueError):
                rotation.merge_discovered_partitions(state, html, "2026-12-10T00:00:00Z")
            self.assertEqual(state, before)

    def test_coverage_distinguishes_old_passes_current_progress_and_english_scope(self):
        state = {"partitions":[
            {"id":"1", "nextPage":1, "completedAt":"2026-12-01T00:00:00Z", "completedPasses":5},
            {"id":"2", "nextPage":3, "completedAt":"2026-12-09T23:00:00Z"},
            {"id":"3", "nextPage":7}]}
        report = rotation.coverage(state, "2026-12-10T00:00:00Z")
        self.assertFalse(report["complete"]); self.assertEqual(report["languages"], ["EN"])
        self.assertEqual(report["everCompletedPartitions"], 2)
        self.assertEqual(report["completedWithin24Hours"], 1)
        self.assertEqual(report["neverCompletedPartitions"], 1)
        self.assertEqual(report["pendingContinuationPartitions"], 2)

    def test_catalog_cooldown_prevents_even_the_first_page_request(self):
        state = self.state(); state["blockedUntil"] = "2026-12-10T06:00:00Z"
        with patch.object(rotation, "fetch") as fetch:
            rows, state, report = rotation.capture(state, 90, "2026-12-10T00:00:00Z")
        fetch.assert_not_called(); self.assertEqual(rows, [])
        self.assertEqual(report["pagesAttempted"], 0)
        self.assertFalse(report["coverage"]["complete"])

    def state(self):
        return {"version":1, "partitions":[{"id":"223", "name":"Secret Lair Series", "nextPage":1}], "cursor":0}

    def test_pages_resume_and_retain_all_old_quotes(self):
        state = self.state()
        with patch.object(rotation, "fetch", side_effect=[listing(1, 1, 3), listing(2, 2, 3)]), patch.object(rotation.time, "sleep"):
            rows, state, report = rotation.capture(state, 2, "2026-11-15T10:00:00Z")
        self.assertEqual([r["productId"] for r in rows], ["1", "2"])
        self.assertEqual(state["partitions"][0]["nextPage"], 3)
        self.assertEqual(report["pagesCompleted"], 2)
        with patch.object(rotation, "fetch", return_value=listing(3, 3, 3)), patch.object(rotation.time, "sleep"):
            rows, state, report = rotation.capture(state, 1, "2026-11-15T11:00:00Z")
        self.assertEqual(rows[0]["productId"], "3")
        self.assertEqual(state["partitions"][0]["nextPage"], 1)
        self.assertEqual(state["partitions"][0]["completedPasses"], 1)

    def test_failure_never_advances_cursor_or_stamps_quotes(self):
        from urllib.error import HTTPError
        state = self.state()
        with patch.object(rotation, "fetch", side_effect=HTTPError("https://www.hareruyamtg.com/", 403, "Forbidden", {}, None)), patch.object(rotation.time, "sleep"):
            rows, new, report = rotation.capture(deepcopy(state), 20, "2026-11-15T10:00:00Z")
        self.assertEqual(rows, [])
        self.assertEqual(new["partitions"][0]["nextPage"], 1)
        self.assertTrue(report["blockedUntil"])
        self.assertEqual(report["pagesAttempted"], 1)

    def test_pagination_ignores_recommendations_and_other_filters(self):
        html = listing(1, last=3) + '<a href="/ja/purchase/search?cardset=999&page=500">other</a>'
        self.assertEqual(rotation.page_info(html, "223")["lastPage"], 3)

    def test_real_pagination_uses_php_indexed_language_arrays(self):
        html = '<p class="count_number">4239</p><a class="page_last" href="https://www.hareruyamtg.com/ja/purchase/search?cardset=223&amp;language%5B0%5D=2&amp;purchaseFlg=1&amp;sort=price&amp;order=DESC&amp;page=71">last</a>'
        self.assertEqual(rotation.page_info(html, "223")["lastPage"], 71)

    def test_too_many_results_is_not_a_successful_empty_page(self):
        html = '<p class="search_results_exceeded">too many</p>'
        with patch.object(rotation, "fetch", return_value=html), patch.object(rotation.time, "sleep"):
            rows, state, report = rotation.capture(self.state(), 1, "2026-11-15T10:00:00Z")
        self.assertEqual(rows, [])
        self.assertEqual(report["pagesCompleted"], 0)
        self.assertIn("refine", report["failures"][0])
