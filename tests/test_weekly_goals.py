import unittest
from unittest.mock import patch

import cliq_notify
import repo_summary
import weekly_goals
from weekly_goals import Status, evaluate_goal, evaluate_goals, format_exception_report

CONFIG = {
    "overall_team": "All teams",
    "snapshot": [
        {"label": "PRs merged", "key": "prs_merged"},
        {"label": "QA passed", "key": "issues_qa_completed"},
        {"label": "QA failed", "key": "issues_qa_failed"},
    ],
    "teams": {
        "Mac": [{"label": "PRs merged", "key": "prs_merged", "direction": "at_least", "target": 15}],
        "Mobile": [{"label": "PRs merged", "key": "prs_merged", "direction": "at_least", "target": 30}],
    },
    "overall": [
        {"label": "Product backlog", "key": "backlog_issues", "direction": "decrease", "previous_key": "backlog_issues_prev"},
    ],
}
URL = "https://dora.example"


def repo(name, **values):
    return {"display_name": name, **values}


def report(rows, config=CONFIG):
    return format_exception_report(config, rows, 7, URL, "Fri 18 Dec")


class EvaluateGoalTests(unittest.TestCase):
    def test_at_least_met_and_missed(self):
        goal = CONFIG["teams"]["Mac"][0]
        self.assertIs(evaluate_goal("Mac", goal, {"prs_merged": 15}).status, Status.ON_TRACK)
        missed = evaluate_goal("Mac", goal, {"prs_merged": 13})
        self.assertIs(missed.status, Status.MISSED)
        self.assertEqual(missed.detail, "PRs merged 13 (goal 15)")

    def test_at_most(self):
        goal = {"label": "Open", "key": "n", "direction": "at_most", "target": 5}
        self.assertIs(evaluate_goal("T", goal, {"n": 5}).status, Status.ON_TRACK)
        self.assertEqual(evaluate_goal("T", goal, {"n": 6}).detail, "Open 6 (goal max 5)")

    def test_decrease_needs_strictly_lower(self):
        goal = CONFIG["overall"][0]
        self.assertIs(evaluate_goal("A", goal, {"backlog_issues": 9, "backlog_issues_prev": 10}).status, Status.ON_TRACK)
        flat = evaluate_goal("A", goal, {"backlog_issues": 10, "backlog_issues_prev": 10})
        self.assertEqual(flat.detail, "Product backlog 10 (was 10)")

    def test_missing_data_is_not_a_miss(self):
        goal = CONFIG["teams"]["Mac"][0]
        for row in (None, {}, {"prs_merged": None}, {"prs_merged": ""}):
            self.assertIs(evaluate_goal("Mac", goal, row).status, Status.NO_DATA)
        decrease = evaluate_goal("A", CONFIG["overall"][0], {"backlog_issues": 5, "backlog_issues_prev": None})
        self.assertIs(decrease.status, Status.NO_DATA)

    def test_passing(self):
        goal = {"label": "E2E", "key": "e2e", "direction": "passing", "detail_key": "detail", "url_key": "url"}
        self.assertIs(evaluate_goal("T", goal, {"e2e": 1}).status, Status.ON_TRACK)
        failed = evaluate_goal("T", goal, {"e2e": 0, "detail": "2 of 7 nightly runs passed", "url": "https://gh/run"})
        self.assertIs(failed.status, Status.MISSED)
        self.assertEqual(failed.detail, "[E2E failed](https://gh/run) (2 of 7 nightly runs passed)")
        self.assertEqual(evaluate_goal("T", goal, {"e2e": 0}).detail, "E2E failed")
        self.assertIs(evaluate_goal("T", goal, {"e2e": None}).status, Status.NO_DATA)

    def test_zero_is_data(self):
        self.assertIs(evaluate_goal("Mac", CONFIG["teams"]["Mac"][0], {"prs_merged": 0}).status, Status.MISSED)

    def test_overall_sums_repos_and_ignores_unknown(self):
        rows = [
            repo("Mac", backlog_issues=5, backlog_issues_prev=6),
            repo("Mobile", backlog_issues=None, backlog_issues_prev=None),
        ]
        overall = evaluate_goals(CONFIG, rows)[-1]
        self.assertIs(overall.status, Status.ON_TRACK)


class FormatTests(unittest.TestCase):
    def test_all_on_track_still_lists_every_team(self):
        rows = [repo("Mac", prs_merged=15), repo("Mobile", prs_merged=31, backlog_issues=1, backlog_issues_prev=2)]
        lines = report(rows).splitlines()
        self.assertEqual(lines[0], "✅ *All 3 weekly goals on track* (last 7 days, Fri 18 Dec)")
        self.assertEqual(lines[1], "• *Mac* ✅ PRs merged 15")
        self.assertEqual(lines[2], "• *Mobile* ✅ PRs merged 31")
        self.assertEqual(lines[3], "• *All teams* ✅")
        self.assertEqual(lines[-1], "[Full dashboard →](https://dora.example)")

    def test_some_at_risk_lists_snapshot_then_misses(self):
        rows = [
            repo("Mac", prs_merged=13, issues_qa_completed=4, issues_qa_failed=1, backlog_issues=9, backlog_issues_prev=8),
            repo("Mobile", prs_merged=30, issues_qa_completed=0, issues_qa_failed=0),
        ]
        lines = report(rows).splitlines()
        self.assertEqual(lines[0], "⚠️ *Weekly goals: 2 of 3 at risk* (last 7 days, Fri 18 Dec)")
        self.assertEqual(lines[1], "• *Mac* ⚠️ PRs merged 13 (goal 15) · QA passed 4 · QA failed 1")
        self.assertEqual(lines[2], "• *Mobile* ✅ PRs merged 30 · QA passed 0 · QA failed 0")
        self.assertEqual(lines[3], "• *All teams* ⚠️ Product backlog 9 (was 8)")

    def test_goals_off_the_snapshot_follow_it(self):
        config = {**CONFIG, "teams": {"Mac": [
            {"label": "E2E", "key": "e2e", "direction": "passing", "url_key": "url"},
        ]}}
        message = report([repo("Mac", prs_merged=3, issues_qa_completed=2, e2e=0, url="https://gh/run")], config)
        self.assertIn("• *Mac* ⚠️ PRs merged 3 · QA passed 2 · [E2E failed](https://gh/run)", message)

    def test_team_without_goals_shows_snapshot_only(self):
        config = {**CONFIG, "teams": {"BearlyMail": []}}
        message = report([repo("BearlyMail", prs_merged=9, issues_qa_completed=3)], config)
        self.assertIn("• *BearlyMail* PRs merged 9 · QA passed 3", message)

    def test_missing_data_shows_no_data_not_at_risk(self):
        message = report([repo("Mac", prs_merged=20)])
        self.assertIn("0 of 1 at risk", message)
        self.assertIn("• *Mobile* ➖ PRs merged no data", message)
        self.assertNotIn("All 3 weekly goals on track", message)

    def test_no_link_when_url_blank(self):
        message = format_exception_report(CONFIG, [repo("Mac", prs_merged=1)], 7, "", "x")
        self.assertNotIn("dashboard", message)


class ConfigTests(unittest.TestCase):
    def test_shipped_config_is_valid_and_message_is_short(self):
        config = weekly_goals.load_goals()
        self.assertIn("BearlyMail", config["teams"])
        for figure in config["snapshot"]:
            self.assertIn(figure["key"], repo_summary.CSV_FIELDNAMES)
        for goals in list(config["teams"].values()) + [config["overall"]]:
            for goal in goals:
                self.assertIn(goal["direction"], (weekly_goals.AT_LEAST, weekly_goals.AT_MOST, weekly_goals.DECREASE, weekly_goals.PASSING))
        with patch.object(cliq_notify, "DORA_DASHBOARD_URL", URL):
            message = cliq_notify.build_exception_message([])
        self.assertLessEqual(len(message.splitlines()), 10)


if __name__ == "__main__":
    unittest.main()
