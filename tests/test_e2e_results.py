import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

import e2e_results
import repo_summary as rs
from e2e_results import E2eRun, e2e_row, fetch_e2e_runs, run_result
from qa_metrics import UTC

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
MOBILE = {"workflow": "mobile-e2e.yml", "branch": "main", "event": "schedule", "jobs": ["ios-e2e", "android-e2e"], "label": "nightly"}
WINDOWS = {"workflow": "build.yml", "branch": "main", "event": "schedule", "jobs": ["build"], "step": "Run the UI suite", "label": "nightly"}


def run(run_id=1, days_ago=0):
    return {"id": run_id, "run_started_at": (NOW - timedelta(days=days_ago)).isoformat(), "html_url": f"https://gh/runs/{run_id}"}


def job(name, conclusion, steps=None):
    return {"name": name, "conclusion": conclusion, "steps": steps or []}


def e2e_run(days_ago, passed, failed_jobs=()):
    return E2eRun(NOW - timedelta(days=days_ago), passed, f"https://gh/runs/{days_ago}", failed_jobs)


class RunResultTests(unittest.TestCase):
    def test_passes_when_every_suite_job_succeeded(self):
        jobs = [job("validate (ubuntu-latest)", "failure"), job("ios-e2e", "success"), job("android-e2e", "success")]
        self.assertTrue(run_result(run(), jobs, MOBILE).passed)

    def test_fails_naming_the_failed_jobs(self):
        result = run_result(run(), [job("ios-e2e", "success"), job("android-e2e", "timed_out")], MOBILE)
        self.assertFalse(result.passed)
        self.assertEqual(result.failed_jobs, ("android-e2e",))

    def test_suite_that_did_not_run_is_left_out(self):
        jobs = [job("ios-e2e", "skipped"), job("android-e2e", "cancelled"), job("E2E not run (self-hosted Mac offline)", "success")]
        self.assertIsNone(run_result(run(), jobs, MOBILE))

    def test_step_suite_reads_the_step_not_the_job(self):
        build_failed_elsewhere = job("build", "failure", [{"name": "Compile", "conclusion": "failure"},
                                                         {"name": "Run the UI suite (full)", "conclusion": "success"}])
        self.assertTrue(run_result(run(), [build_failed_elsewhere], WINDOWS).passed)
        suite_skipped = job("build", "success", [{"name": "Run the UI suite (none)", "conclusion": "skipped"}])
        self.assertIsNone(run_result(run(), [suite_skipped], WINDOWS))

    def test_job_names_match_by_prefix(self):
        mac = {"jobs": ["XCUITest suite (macOS"]}
        self.assertFalse(run_result(run(), [job("XCUITest suite (macOS, regression)", "failure")], mac).passed)


class FetchTests(unittest.TestCase):
    def test_no_suite_is_unknown(self):
        self.assertIsNone(fetch_e2e_runs("Focus-Bear/chrome_extension", None, NOW))

    def test_newest_first_and_filters_the_query(self):
        runs = Mock(status_code=200, json=lambda: {"workflow_runs": [run(1, days_ago=3), run(2, days_ago=1)]})
        jobs = Mock(status_code=200, json=lambda: {"jobs": [job("ios-e2e", "success"), job("android-e2e", "failure")]})
        with patch.object(e2e_results.github_api, "rest_get", side_effect=[runs, jobs, jobs]) as rest_get:
            results = fetch_e2e_runs("Focus-Bear/mobile-app", MOBILE, NOW - timedelta(days=7))
        self.assertEqual([result.url for result in results], ["https://gh/runs/2", "https://gh/runs/1"])
        params = rest_get.call_args_list[0].args[1]
        self.assertEqual((params["branch"], params["event"], params["created"]), ("main", "schedule", ">=2026-12-17"))

    def test_api_error_is_unknown_not_a_failure(self):
        with patch.object(e2e_results.github_api, "rest_get", return_value=Mock(status_code=403)):
            self.assertIsNone(fetch_e2e_runs("Focus-Bear/mobile-app", MOBILE, NOW))


class RowTests(unittest.TestCase):
    def test_latest_result_and_tally(self):
        runs = [e2e_run(0, False, ("android-e2e",)), e2e_run(1, True), e2e_run(2, True)]
        row = e2e_row(runs, MOBILE, NOW - timedelta(days=7))
        self.assertEqual(row["e2e_latest_passed"], 0)
        self.assertEqual((row["e2e_passed"], row["e2e_runs"]), (2, 3))
        self.assertEqual(row["e2e_latest_url"], "https://gh/runs/0")
        self.assertEqual(row["e2e_detail"], "android-e2e · 2 of 3 nightly runs passed")

    def test_single_job_suite_does_not_name_the_job(self):
        row = e2e_row([e2e_run(0, False, ("build",))], WINDOWS, NOW - timedelta(days=7))
        self.assertEqual(row["e2e_detail"], "0 of 1 nightly runs passed")

    def test_only_runs_in_the_window_count(self):
        row = e2e_row([e2e_run(3, True)], MOBILE, NOW - timedelta(days=1))
        self.assertIsNone(row["e2e_latest_passed"])

    def test_report_row_leaves_windows_longer_than_the_fetch_unknown(self):
        mac = next(repo for repo in rs.REPOS if repo["short_name"] == "Mac-App")
        inputs = rs.SummaryInputs(
            fetched_at=NOW, e2e_since=NOW - timedelta(days=7), e2e_by_repo={"Mac-App": [e2e_run(1, False)]}
        )
        self.assertEqual(rs.build_repo_row(mac, 7, inputs)["e2e_latest_passed"], 0)
        self.assertIsNone(rs.build_repo_row(mac, 30, inputs)["e2e_latest_passed"])


class ConfigTests(unittest.TestCase):
    def test_every_app_repo_has_an_e2e_source(self):
        for short_name in ("web_dashboard", "backend", "mobile-app", "Mac-App", "windows-app-v2"):
            suite = next(repo for repo in rs.REPOS if repo["short_name"] == short_name)["e2e"]
            for key in ("workflow", "branch", "event", "jobs", "label"):
                self.assertTrue(suite[key], (short_name, key))


if __name__ == "__main__":
    unittest.main()
