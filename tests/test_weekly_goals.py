import unittest
from unittest.mock import patch

import cliq_notify
import weekly_goals
from weekly_goals import Status, evaluate_goal, evaluate_goals, format_goals_report

CONFIG = {
    "overall_team": "All teams",
    "teams": {
        "Mac": [{"label": "PRs merged", "key": "prs_merged", "direction": "at_least", "target": 15}],
        "Mobile": [{"label": "PRs merged", "key": "prs_merged", "direction": "at_least", "target": 30}],
    },
    "overall": [
        {"label": "Product backlog", "key": "backlog_issues", "direction": "decrease", "previous_key": "backlog_issues_prev"},
    ],
}
URL = "https://dora.example"

E2E = {"label": "E2E", "key": "e2e_latest_passed", "direction": "passing", "detail_key": "e2e_detail", "url_key": "e2e_latest_url"}
ROADMAP = {
    "label": "Roadmap progress", "key": "issues_moved_to_ready_for_qa", "key_label": "issues dev complete",
    "direction": "keep_up",
    "against": [
        {"label": "added", "keys": ["issues_new"]},
        {"label": "QA failed", "keys": ["issues_qa_failed", "issues_found_by_qa"]},
    ],
}


def prs_merged_goal(target):
    return {
        "label": "PRs merged", "key": "prs_merged", "direction": "at_least", "target": target,
        "context_key": "prs_open", "context_label": "open now",
    }


# The shape of the shipped config: a PR goal and an E2E goal per team, roadmap progress overall.
REPORT_CONFIG = {
    "overall_team": "All teams",
    "teams": {"Mac": [prs_merged_goal(15), E2E], "Mobile": [prs_merged_goal(30), E2E]},
    "overall": [ROADMAP, CONFIG["overall"][0]],
}


def repo(name, **values):
    return {"display_name": name, **values}


def mac(**values):
    """Mac on a week when its PR goal is met and its latest e2e run failed."""
    figures = dict(
        prs_merged=22, prs_open=19, e2e_latest_passed=0, e2e_latest_url="https://gh/mac",
        e2e_detail="0 of 3 nightly runs passed", issues_moved_to_ready_for_qa=30, issues_new=11,
        issues_qa_failed=2, issues_found_by_qa=1, backlog_issues=265, backlog_issues_prev=316,
    )
    return repo("Mac", **{**figures, **values})


def mobile(**values):
    """Mobile on a week when its PR goal is missed and its latest e2e run passed."""
    figures = dict(
        prs_merged=25, prs_open=87, e2e_latest_passed=1, e2e_latest_url="https://gh/mobile",
        e2e_detail="7 of 7 nightly runs passed", issues_moved_to_ready_for_qa=20, issues_new=19,
        issues_qa_failed=1, issues_found_by_qa=0, backlog_issues=191, backlog_issues_prev=212,
    )
    return repo("Mobile", **{**figures, **values})


def report(rows, config=REPORT_CONFIG):
    return format_goals_report(evaluate_goals(config, rows), 7, URL, "Fri 25 Dec")


def section(message, title):
    """The lines under a section heading, up to the next blank line."""
    lines = message.splitlines()
    start = next(index for index, line in enumerate(lines) if line.endswith("*{}*".format(title)))
    end = next((index for index in range(start, len(lines)) if lines[index] == ""), len(lines))
    return lines[start + 1:end]


class EvaluateGoalTests(unittest.TestCase):
    def test_at_least_met_and_missed(self):
        goal = CONFIG["teams"]["Mac"][0]
        self.assertIs(evaluate_goal("Mac", goal, {"prs_merged": 15}).status, Status.ON_TRACK)
        missed = evaluate_goal("Mac", goal, {"prs_merged": 13})
        self.assertIs(missed.status, Status.MISSED)
        self.assertEqual(missed.detail, "PRs merged 13 (goal 15)")

    def test_on_track_goals_show_their_numbers_too(self):
        met = evaluate_goal("Mac", CONFIG["teams"]["Mac"][0], {"prs_merged": 22})
        self.assertEqual(met.detail, "PRs merged 22 (goal 15)")

    def test_at_most(self):
        goal = {"label": "Open", "key": "n", "direction": "at_most", "target": 5}
        self.assertIs(evaluate_goal("T", goal, {"n": 5}).status, Status.ON_TRACK)
        self.assertEqual(evaluate_goal("T", goal, {"n": 6}).detail, "Open 6 (goal max 5)")

    def test_decrease_needs_strictly_lower(self):
        goal = CONFIG["overall"][0]
        down = evaluate_goal("A", goal, {"backlog_issues": 9, "backlog_issues_prev": 10})
        self.assertIs(down.status, Status.ON_TRACK)
        self.assertEqual(down.detail, "Product backlog 9, down from 10")
        up = evaluate_goal("A", goal, {"backlog_issues": 12, "backlog_issues_prev": 10})
        self.assertIs(up.status, Status.MISSED)
        self.assertEqual(up.detail, "Product backlog 12, up from 10")
        flat = evaluate_goal("A", goal, {"backlog_issues": 10, "backlog_issues_prev": 10})
        self.assertIs(flat.status, Status.MISSED)
        self.assertEqual(flat.detail, "Product backlog 10, no change (goal: lower)")

    def test_missing_data_is_not_a_miss(self):
        goal = CONFIG["teams"]["Mac"][0]
        for row in (None, {}, {"prs_merged": None}, {"prs_merged": ""}):
            self.assertIs(evaluate_goal("Mac", goal, row).status, Status.NO_DATA)
        decrease = evaluate_goal("A", CONFIG["overall"][0], {"backlog_issues": 5, "backlog_issues_prev": None})
        self.assertIs(decrease.status, Status.NO_DATA)

    def test_passing(self):
        goal = {"label": "E2E", "key": "e2e", "direction": "passing", "detail_key": "detail", "url_key": "url"}
        passed = evaluate_goal("T", goal, {"e2e": 1, "detail": "3 of 7 nightly runs passed", "url": "https://gh/run"})
        self.assertIs(passed.status, Status.ON_TRACK)
        self.assertEqual(passed.detail, "[E2E latest run passed](https://gh/run) (3 of 7 nightly runs passed)")
        failed = evaluate_goal("T", goal, {"e2e": 0, "detail": "2 of 7 nightly runs passed", "url": "https://gh/run"})
        self.assertIs(failed.status, Status.MISSED)
        self.assertEqual(failed.detail, "[E2E latest run failed](https://gh/run) (2 of 7 nightly runs passed)")
        self.assertEqual(evaluate_goal("T", goal, {"e2e": 0}).detail, "E2E latest run failed")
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
        self.assertTrue(overall.is_overall)


class PrGoalTests(unittest.TestCase):
    def test_open_prs_ride_on_the_pr_goal_line(self):
        goal = prs_merged_goal(30)
        missed = evaluate_goal("Mobile", goal, {"prs_merged": 25, "prs_open": 87})
        self.assertIs(missed.status, Status.MISSED)
        self.assertEqual(missed.detail, "PRs merged 25 (goal 30), 87 open now")
        met = evaluate_goal("Mobile", goal, {"prs_merged": 30, "prs_open": 87})
        self.assertIs(met.status, Status.ON_TRACK)
        self.assertEqual(met.detail, "PRs merged 30 (goal 30), 87 open now")

    def test_open_prs_never_decide_the_verdict(self):
        goal = prs_merged_goal(30)
        self.assertIs(evaluate_goal("Mobile", goal, {"prs_merged": 31, "prs_open": 500}).status, Status.ON_TRACK)
        self.assertIs(evaluate_goal("Mobile", goal, {"prs_merged": 29, "prs_open": 0}).status, Status.MISSED)

    def test_unknown_open_count_is_left_out(self):
        self.assertEqual(
            evaluate_goal("Mobile", prs_merged_goal(30), {"prs_merged": 25}).detail, "PRs merged 25 (goal 30)"
        )


class RoadmapProgressTests(unittest.TestCase):
    def roadmap(self, **figures):
        row = {"issues_moved_to_ready_for_qa": 85, "issues_new": 60, "issues_qa_failed": 15, "issues_found_by_qa": 5}
        return evaluate_goal("All teams", ROADMAP, {**row, **figures})

    def test_negative_when_more_was_added_or_failed_qa_than_devs_completed(self):
        behind = self.roadmap(issues_new=80, issues_qa_failed=30, issues_found_by_qa=20)
        self.assertIs(behind.status, Status.MISSED)
        self.assertEqual(
            behind.detail, "Roadmap progress: behind by 45 (85 issues dev complete vs 80 added and 50 QA failed)"
        )

    def test_positive_is_on_track(self):
        ahead = self.roadmap()
        self.assertIs(ahead.status, Status.ON_TRACK)
        self.assertEqual(
            ahead.detail, "Roadmap progress: ahead by 5 (85 issues dev complete vs 60 added and 20 QA failed)"
        )

    def test_level_is_not_negative(self):
        level = self.roadmap(issues_new=65)
        self.assertIs(level.status, Status.ON_TRACK)
        self.assertEqual(level.detail, "Roadmap progress: level (85 issues dev complete vs 65 added and 20 QA failed)")

    def test_qa_failed_adds_retest_failures_and_bugs_qa_found(self):
        self.assertIn("and 9 QA failed", self.roadmap(issues_qa_failed=2, issues_found_by_qa=7).detail)
        # A board with no bugs-found figure still has its re-test failures.
        self.assertIn("and 15 QA failed", self.roadmap(issues_found_by_qa=None).detail)

    def test_any_missing_figure_is_no_data_not_on_track(self):
        for figures in (
            {"issues_moved_to_ready_for_qa": None},
            {"issues_new": None},
            {"issues_qa_failed": None, "issues_found_by_qa": None},
        ):
            with self.subTest(figures=figures):
                self.assertIs(self.roadmap(**figures).status, Status.NO_DATA)

    def test_overall_roadmap_sums_every_repo(self):
        roadmap = evaluate_goals(REPORT_CONFIG, [mac(), mobile()])[-2]
        self.assertEqual(
            roadmap.detail, "Roadmap progress: ahead by 16 (50 issues dev complete vs 30 added and 4 QA failed)"
        )


class FormatTests(unittest.TestCase):
    def test_off_track_section_comes_first_then_on_track(self):
        self.assertEqual(report([mac(), mobile()]), "\n".join([
            "⚠️ *Weekly goals: 2 off track, 4 on track* (last 7 days, Fri 25 Dec)",
            "",
            "⚠️ *Off track*",
            "• *Mac* — [E2E latest run failed](https://gh/mac) (0 of 3 nightly runs passed)",
            "• *Mobile* — PRs merged 25 (goal 30), 87 open now",
            "",
            "✅ *On track*",
            "• *Mac* — PRs merged 22 (goal 15), 19 open now",
            "• *Mobile* — [E2E latest run passed](https://gh/mobile) (7 of 7 nightly runs passed)",
            "• *All teams* — Roadmap progress: ahead by 16 (50 issues dev complete vs 30 added and 4 QA failed)",
            "• *All teams* — Product backlog 456, down from 528",
            "",
            "[Full dashboard →](https://dora.example)",
        ]))

    def test_missed_pr_goal_and_negative_roadmap_are_off_track(self):
        message = report([mac(prs_merged=9), mobile(issues_new=60)])
        off_track = section(message, "Off track")
        self.assertIn("• *Mac* — PRs merged 9 (goal 15), 19 open now · "
                      "[E2E latest run failed](https://gh/mac) (0 of 3 nightly runs passed)", off_track)
        self.assertIn("• *Mobile* — PRs merged 25 (goal 30), 87 open now", off_track)
        self.assertIn(
            "• *All teams* — Roadmap progress: behind by 25 (50 issues dev complete vs 71 added and 4 QA failed)",
            off_track,
        )
        self.assertNotIn("Roadmap progress", "\n".join(section(message, "On track")))

    def test_every_goal_is_in_exactly_one_section(self):
        weeks = (
            [mac(), mobile()],
            [mac(prs_merged=9), mobile(issues_new=60)],
            [mac(e2e_latest_passed=1), mobile(prs_merged=40)],
            [mac(prs_merged=1, backlog_issues=400), mobile(e2e_latest_passed=0, issues_new=90)],
        )
        for rows in weeks:
            results = evaluate_goals(REPORT_CONFIG, rows)
            message = report(rows)
            off_track = "\n".join(section(message, "Off track")) if "*Off track*" in message else ""
            on_track = "\n".join(section(message, "On track")) if "*On track*" in message else ""
            for result in results:
                with self.subTest(team=result.team, goal=result.label, status=result.status):
                    self.assertEqual(message.count(result.detail), 1)
                    self.assertEqual(result.detail in off_track, result.status is Status.MISSED)
                    self.assertEqual(result.detail in on_track, result.status is Status.ON_TRACK)

    def test_nothing_off_track_is_said_in_words(self):
        message = report([mac(e2e_latest_passed=1), mobile(prs_merged=40)])
        lines = message.splitlines()
        self.assertEqual(lines[0], "✅ *Weekly goals: all 6 on track* (last 7 days, Fri 25 Dec)")
        self.assertEqual(lines[2], "*Off track:* nothing. Every goal is on track.")
        self.assertNotIn("⚠️", message)
        self.assertEqual(len(section(message, "On track")), 4)

    def test_nothing_on_track_is_said_in_words(self):
        rows = [mac(prs_merged=1, backlog_issues=400), mobile(e2e_latest_passed=0, issues_new=90)]
        message = report(rows)
        self.assertIn("⚠️ *Weekly goals: 6 off track, 0 on track* (last 7 days, Fri 25 Dec)", message)
        self.assertEqual(message.splitlines()[-3], "*On track:* nothing. Every goal is off track.")
        self.assertNotIn("✅", message)

    def test_missing_data_is_never_counted_as_on_track(self):
        message = report([mac(e2e_latest_passed=None), mobile(e2e_latest_passed=None, prs_merged=40)])
        lines = message.splitlines()
        self.assertEqual(lines[0], "➖ *Weekly goals: 0 off track, 4 on track, 2 no data* (last 7 days, Fri 25 Dec)")
        self.assertEqual(lines[2], "*Off track:* nothing. Every goal with data is on track.")
        self.assertNotIn("E2E", "\n".join(section(message, "On track")))
        self.assertEqual(lines[-2], "➖ *No data, not judged* — E2E: Mac, Mobile")
        self.assertNotIn("all 4 on track", message)

    def test_a_team_with_no_row_has_no_data(self):
        message = report([mac()])
        self.assertIn("➖ *No data, not judged* — PRs merged: Mobile · E2E: Mobile", message)
        self.assertNotIn("*Mobile* —", message)

    def test_a_failed_fetch_is_no_data_not_a_week_of_zeros(self):
        failed = mobile(prs_merged=0, issues_moved_to_ready_for_qa=0, issues_new=0, error="GraphQL HTTP 502")
        results = evaluate_goals(REPORT_CONFIG, [mac(), failed])
        self.assertEqual({result.status for result in results if result.team == "Mobile"}, {Status.NO_DATA})
        # An all-repo total without Mobile would not be the total.
        self.assertEqual({result.status for result in results if result.is_overall}, {Status.NO_DATA})
        self.assertIn(
            "➖ *No data, not judged* — PRs merged: Mobile · E2E: Mobile · Roadmap progress · Product backlog",
            report([mac(), failed]),
        )

    def test_no_data_at_all_prints_no_sections(self):
        message = report([])
        self.assertEqual(message.splitlines()[0], "➖ *Weekly goals: no data* (last 7 days, Fri 25 Dec)")
        self.assertNotIn("Off track", message)
        self.assertNotIn("On track", message)
        self.assertIn("➖ *No data, not judged* — PRs merged: Mac, Mobile · E2E: Mac, Mobile · Roadmap progress", message)

    def test_dashboard_link_is_the_last_line(self):
        self.assertEqual(report([mac(), mobile()]).splitlines()[-1], "[Full dashboard →](https://dora.example)")

    def test_no_link_when_url_blank(self):
        message = format_goals_report(evaluate_goals(CONFIG, [repo("Mac", prs_merged=1)]), 7, "", "x")
        self.assertNotIn("dashboard", message)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = weekly_goals.load_goals()

    def test_shipped_config_is_valid(self):
        for goals in list(self.config["teams"].values()) + [self.config["overall"]]:
            for goal in goals:
                self.assertIn(goal["direction"], weekly_goals.DIRECTIONS)

    def test_every_pr_goal_shows_open_prs(self):
        pr_goals = [goal for goals in self.config["teams"].values() for goal in goals if goal["key"] == "prs_merged"]
        self.assertEqual(len(pr_goals), len(self.config["teams"]))
        for goal in pr_goals:
            self.assertEqual((goal["direction"], goal["context_key"]), (weekly_goals.AT_LEAST, "prs_open"))

    def test_roadmap_progress_weighs_dev_complete_against_added_and_qa_failed(self):
        roadmap = next(goal for goal in self.config["overall"] if goal["label"] == "Roadmap progress")
        self.assertEqual(roadmap["direction"], weekly_goals.KEEP_UP)
        self.assertEqual(roadmap["key"], "issues_moved_to_ready_for_qa")
        self.assertEqual(
            [part["keys"] for part in roadmap["against"]], [["issues_new"], ["issues_qa_failed", "issues_found_by_qa"]]
        )

    def test_message_with_no_data_is_short(self):
        with patch.object(cliq_notify, "DORA_DASHBOARD_URL", URL):
            message = cliq_notify.build_goals_message([])
        self.assertLessEqual(len(message.splitlines()), 10)

    def test_longest_message_stays_within_22_lines(self):
        # Every team split across both sections is the most bullets the shipped goals can produce.
        rows = [
            repo(
                team, prs_merged=0, prs_open=40, e2e_latest_passed=1, issues_moved_to_ready_for_qa=5, issues_new=9,
                issues_qa_failed=1, issues_found_by_qa=0, issues_qa_completed=30, backlog_issues=90,
                backlog_issues_prev=100, issues_ready_for_qa=60, ready_for_qa_7d_ago=50,
            )
            for team in self.config["teams"]
        ]
        with patch.object(cliq_notify, "DORA_DASHBOARD_URL", URL):
            message = cliq_notify.build_goals_message(rows)
        self.assertEqual(len(section(message, "Off track")) + len(section(message, "On track")), 14)
        self.assertLessEqual(len(message.splitlines()), 22)


if __name__ == "__main__":
    unittest.main()
