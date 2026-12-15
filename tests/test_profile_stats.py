from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from email.message import Message
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_profile_stats.py"
spec = importlib.util.spec_from_file_location("profile_stats", SCRIPT)
profile_stats = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(profile_stats)


class ProfileStatsTests(unittest.TestCase):
    def test_month_range_handles_leap_february(self):
        self.assertEqual(profile_stats.month_range(2028, 2), ("2028-02-01", "2028-02-29"))

    def test_grades_are_self_relative_and_future_months_are_ungraded(self):
        months = [
            {"commits": 10, "merged_prs": 2},
            {"commits": 20, "merged_prs": 4},
            {"commits": 10, "merged_prs": 2},
            *[{"commits": 0, "merged_prs": 0} for _ in range(8)],
        ]
        grades, ytd = profile_stats.calculate_grades(months, current_month=3, today=15, year=2026)
        self.assertEqual(grades[0], "C+")
        self.assertEqual(grades[1], "A")
        self.assertEqual(grades[2], "A")  # current month is pace-adjusted
        self.assertTrue(all(grade == "—" for grade in grades[3:]))
        self.assertTrue(ytd)

    def test_month_activity_queries_commit_and_merged_pr_totals(self):
        with patch.object(profile_stats, "get_json", side_effect=[
            {"total_count": 37, "incomplete_results": False},
            {"total_count": 5, "incomplete_results": False},
        ]) as get_json:
            self.assertEqual(profile_stats.fetch_month_activity(2026, 4), {"commits": 37, "merged_prs": 5})
        self.assertIn("2026-04-01..2026-04-30", get_json.call_args_list[0].args[0])
        self.assertIn("merged%3A2026-04-01..2026-04-30", get_json.call_args_list[1].args[0])

    def test_incomplete_search_is_rejected(self):
        with patch.object(profile_stats, "get_json", return_value={"total_count": 1001, "incomplete_results": True}):
            with self.assertRaisesRegex(RuntimeError, "incomplete commit search"):
                profile_stats.fetch_commit_count(2026, 1)

    def test_secondary_rate_limit_is_retried_without_exposing_response(self):
        headers = Message()
        headers["Retry-After"] = "1"
        error = profile_stats.urllib.error.HTTPError(
            "https://api.github.com/user", 403, "Forbidden", headers,
            io.BytesIO(b'{"message":"You have exceeded a secondary rate limit."}'),
        )
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"ok":true}'
        with (
            patch.object(profile_stats.urllib.request, "urlopen", side_effect=[error, response]),
            patch.object(profile_stats.time, "sleep") as sleep,
        ):
            self.assertEqual(profile_stats.get_json("https://api.github.com/user"), {"ok": True})
        sleep.assert_called_once_with(1.0)

    def test_generator_writes_valid_year_to_date_cards_with_direct_counts(self):
        activity = [{"commits": month * 3, "merged_prs": month % 4} for month in range(1, 13)]
        with tempfile.TemporaryDirectory() as output_dir:
            with (
                patch.object(profile_stats, "TOKEN", "test-token"),
                patch.object(profile_stats, "OUT", Path(output_dir)),
                patch.object(profile_stats, "fetch_repositories", return_value=[{"stargazers_count": 3, "languages_url": "fixture"}]),
                patch.object(profile_stats, "fetch_language_bytes", return_value={"Python": 500, "TypeScript": 1000}),
                patch.object(profile_stats, "fetch_month_activity", side_effect=activity[:4]),
            ):
                profile_stats.main(datetime(2026, 4, 15, tzinfo=ZoneInfo("Asia/Shanghai")))

            stats = Path(output_dir, "github-stats.svg").read_text(encoding="utf-8")
            languages = Path(output_dir, "top-languages.svg").read_text(encoding="utf-8")
            monthly = Path(output_dir, "activity.svg").read_text(encoding="utf-8")
            for svg in (stats, languages, monthly):
                ET.fromstring(svg)
            self.assertIn("2026 at a glance", stats)
            self.assertIn(">30</text>", stats)  # 3 + 6 + 9 + 12 commits
            self.assertIn(">6</text>", stats)   # 1 + 2 + 3 + 0 merged PRs
            self.assertIn("12 commits", monthly)
            self.assertIn("0 merged PRs", monthly)
            self.assertIn("Counts through Apr 15", monthly)
            self.assertIn("YEAR-TO-DATE GRADE", monthly)


if __name__ == "__main__":
    unittest.main()
