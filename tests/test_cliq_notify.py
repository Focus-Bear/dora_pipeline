import contextlib
import io
import json
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import cliq_notify
from qa_metrics import UTC, BacklogEntry


def row(name, **values):
    base = {
        "repo_name": f"Focus-Bear/{name}",
        "display_name": name,
        "prs_open": 0,
        "prs_merged": 0,
        "issues_created": 0,
        "issues_new": 0,
        "issues_found_by_qa": None,
        "issues_moved_to_ready_for_qa": None,
        "backlog_issues": 0,
        "backlog_issues_prev": 0,
        "backlog_added": 0,
        "backlog_left": 0,
        "backlog_unboarded": 0,
        "issues_ready_for_qa": None,
        "ready_for_qa_1d_ago": None,
        "ready_for_qa_7d_ago": None,
        "issues_qa_completed": None,
        "issues_qa_failed": None,
        "issues_qa_tested": None,
        "qa_backlog_median_days": None,
        "qa_backlog_oldest_days": None,
        "qa_backlog": [],
        "days_since_last_release": None,
        "release_version": None,
    }
    base.update(values)
    return base


def waiting(number, age_days):
    return BacklogEntry(
        number=number,
        title=f"Issue {number}",
        url=f"https://github.com/Focus-Bear/Mac-App/issues/{number}",
        repository="Focus-Bear/Mac-App",
        status="Ready for QA",
        waiting_since=datetime(2026, 1, 1, tzinfo=UTC),
        age_days=age_days,
    )


QA_BACKLOG = dict(
    issues_ready_for_qa=59, ready_for_qa_1d_ago=61, ready_for_qa_7d_ago=48, qa_backlog_median_days=54,
    qa_backlog_oldest_days=1210, qa_backlog=[waiting(750, 1210), waiting(759, 1204), waiting(776, 1191), waiting(800, 9)],
    days_since_last_release=69, release_version="3.35.535",
)
MAC_WEEK = row(
    "Mac", prs_open=12, prs_merged=15, issues_created=16, issues_new=13, issues_found_by_qa=3,
    issues_moved_to_ready_for_qa=9, issues_qa_completed=35, issues_qa_failed=5, issues_qa_tested=40, backlog_issues=355,
    backlog_issues_prev=345, backlog_added=13, backlog_left=3, backlog_unboarded=54, **QA_BACKLOG,
)
MAC_DAY = row(
    "Mac", prs_open=12, prs_merged=2, issues_created=1, issues_new=1, issues_found_by_qa=0,
    issues_moved_to_ready_for_qa=1, issues_qa_completed=4, issues_qa_failed=1, issues_qa_tested=5, backlog_issues=355,
    backlog_issues_prev=353, backlog_added=2, backlog_left=0, backlog_unboarded=54, **QA_BACKLOG,
)
# Most of the web board's new issues are bugs QA filed straight into QA Failed.
WEB_WEEK = row(
    "Web Dashboard", prs_open=136, prs_merged=51, issues_created=60, issues_new=4, issues_found_by_qa=56,
    issues_moved_to_ready_for_qa=20, issues_qa_completed=60, issues_qa_failed=19, issues_qa_tested=79,
    issues_ready_for_qa=82, ready_for_qa_1d_ago=80, ready_for_qa_7d_ago=146, qa_backlog_oldest_days=957,
    backlog_issues=146, backlog_issues_prev=151, backlog_added=2, backlog_left=7,
)
WEB_DAY = row(
    "Web Dashboard", prs_open=136, prs_merged=3, issues_created=2, issues_new=0, issues_found_by_qa=2,
    issues_moved_to_ready_for_qa=0, issues_qa_completed=0, issues_qa_failed=0, issues_qa_tested=0,
    issues_ready_for_qa=82, ready_for_qa_1d_ago=80, ready_for_qa_7d_ago=146, qa_backlog_oldest_days=957,
    backlog_issues=146, backlog_issues_prev=147, backlog_added=0, backlog_left=1,
)
LINUX_WEEK = row(
    "Linux", prs_open=4, issues_ready_for_qa=0, ready_for_qa_1d_ago=0, ready_for_qa_7d_ago=0,
    issues_moved_to_ready_for_qa=0, issues_qa_completed=2, issues_qa_tested=2, days_since_last_release=95,
)
LINUX_DAY = row(
    "Linux", prs_open=4, issues_ready_for_qa=0, ready_for_qa_1d_ago=0, ready_for_qa_7d_ago=0,
    issues_moved_to_ready_for_qa=0, issues_qa_completed=0, issues_qa_tested=0, days_since_last_release=95,
)
EXTENSION_WEEK = row(
    "Browser Extension", prs_open=7, issues_created=1, issues_new=1, backlog_issues=6, backlog_issues_prev=20, backlog_left=14,
)
EXTENSION_DAY = row("Browser Extension", prs_open=7, backlog_issues=6, backlog_issues_prev=6)

WEEK = [WEB_WEEK, MAC_WEEK, LINUX_WEEK, EXTENSION_WEEK]
DAY = [WEB_DAY, MAC_DAY, LINUX_DAY, EXTENSION_DAY]


class MessageTests(unittest.TestCase):
    def setUp(self):
        self.message = cliq_notify.build_daily_message(DAY, WEEK, 7)

    def test_sections_in_order(self):
        headings = (
            "*1. Dev velocity*", "*2. Product backlog*", "*3. QA velocity*", "*4. New issues vs QA failed*",
            "*5. QA backlog*", "_Appendix",
        )
        positions = [self.message.index(heading) for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("prev", self.message)

    def test_legend_explains_every_figure(self):
        self.assertIn("_Each figure is *last 24 hours / last 7 days*._", self.message)
        for term in ("*merged*", "*to QA*", "*not started*", "*tested*", "*new issues*", "*QA failed*", "*waiting*"):
            self.assertIn(term + " = ", self.message)

    def test_dev_velocity_shows_24_hours_and_7_days(self):
        self.assertIn("*1. Dev velocity* — merged 5 / 66 · to QA 1 / 29 · 159 PRs open now", self.message)
        self.assertIn("• *Mac* — merged 2 / 15 · to QA 1 / 9 · 12 open", self.message)
        # No QA board, so no "to QA".
        self.assertIn("• *Browser Extension* — merged 0 / 0 · 7 open", self.message)

    def test_product_backlog_shows_24_hours_and_7_days(self):
        self.assertIn(
            "*2. Product backlog* — 507 open issues not started (↑1 vs 24h ago, ↓9 vs 7d ago) · added 2 / 15 · "
            "started or closed 1 / 24 · 54 on no board",
            self.message,
        )
        self.assertIn(
            "• *Mac* — 355 not started (↑2 vs 24h ago, ↑10 vs 7d ago) · added 2 / 13 · started or closed 0 / 3", self.message
        )
        self.assertIn(
            "• *Browser Extension* — 6 not started (→ vs 24h ago, ↓14 vs 7d ago) · added 0 / 0 · started or closed 0 / 14",
            self.message,
        )
        self.assertNotIn("*Linux* — 0 not started", self.message)
        self.assertIn(cliq_notify.BACKLOG_DEFINITION, self.message)

    def test_product_backlog_window_follows_the_report_window(self):
        self.assertIn("(↑1 vs 24h ago, ↓9 vs 30d ago)", cliq_notify.build_daily_message(DAY, WEEK, 30))

    def test_qa_velocity_shows_24_hours_and_7_days(self):
        self.assertIn("*3. QA velocity* — tested 5 / 121 · passed 4 / 97 · failed 1 / 24", self.message)
        self.assertIn("• *Web Dashboard* — tested 0 / 79 · passed 0 / 60 · failed 0 / 19", self.message)
        self.assertIn("• *Linux* — tested 0 / 2 · passed 0 / 2 · no QA Failed column", self.message)
        self.assertNotIn("*Browser Extension* — tested", self.message)

    def test_new_issues_are_separate_from_qa_failed(self):
        self.assertIn(
            "*4. New issues vs QA failed* — new issues 1 / 18 · QA failed 3 / 83 (7d: 24 failed re-test, 59 found by QA)",
            self.message,
        )
        self.assertIn(
            "• *Web Dashboard* — new issues 0 / 4 · QA failed 2 / 75 (7d: 19 failed re-test, 56 found by QA)",
            self.message,
        )
        self.assertIn("• *Mac* — new issues 1 / 13 · QA failed 1 / 8 (7d: 5 failed re-test, 3 found by QA)", self.message)
        self.assertIn("• *Browser Extension* — new issues 0 / 1\n", self.message)
        self.assertNotIn("*Linux* — new issues", self.message)

    def test_qa_backlog_compares_with_24_hours_and_7_days_ago(self):
        self.assertIn(
            "*5. QA backlog* — 141 waiting in Ready for QA (→ vs 24h ago, ↓53 vs 7d ago) · oldest waiting 1210d",
            self.message,
        )
        self.assertIn(
            "• *Mac* — 59 waiting (↓2 vs 24h ago, ↑11 vs 7d ago) · median wait 54d · oldest "
            "[#750](https://github.com/Focus-Bear/Mac-App/issues/750) 1210d, "
            "[#759](https://github.com/Focus-Bear/Mac-App/issues/759) 1204d, "
            "[#776](https://github.com/Focus-Bear/Mac-App/issues/776) 1191d",
            self.message,
        )
        self.assertNotIn("#800", self.message)
        self.assertIn("• *Linux* — 0 waiting (→ vs 24h ago, → vs 7d ago)\n", self.message)
        self.assertNotIn("*Browser Extension* — 0 waiting", self.message)

    def test_repos_keep_the_same_order_in_every_section(self):
        for section in self.message.split("\n\n"):
            names = [name for name in ("*Web Dashboard*", "*Mac*", "*Linux*", "*Browser Extension*") if name in section]
            self.assertEqual(names, sorted(names, key=section.index))

    def test_release_appendix(self):
        self.assertIn("_Appendix — days since last release:_ Mac 69d (3.35.535) · Linux 95d", self.message)

    def test_no_qa_boards(self):
        message = cliq_notify.build_daily_message([EXTENSION_DAY], [EXTENSION_WEEK], 7)
        self.assertNotIn("QA velocity", message)
        self.assertNotIn("QA backlog", message)
        self.assertNotIn("Appendix", message)
        self.assertIn("*4. New issues vs QA failed* — new issues 0 / 1 · QA failed – / –", message)
        self.assertIn("*2. Product backlog* — 6 open issues not started (→ vs 24h ago, ↓14 vs 7d ago)", message)

    def test_missing_24_hour_row_shows_unknown(self):
        message = cliq_notify.build_daily_message([], [MAC_WEEK], 7)
        self.assertIn("• *Mac* — merged – / 15", message)


class QaFailedCountTests(unittest.TestCase):
    def test_adds_retest_failures_and_bugs_found_by_qa(self):
        self.assertEqual(cliq_notify.qa_failed_count(MAC_WEEK), 8)
        self.assertEqual(cliq_notify.qa_failed_count(row("x", issues_qa_failed=2)), 2)
        self.assertIsNone(cliq_notify.qa_failed_count(EXTENSION_WEEK))


class E2eSectionTests(unittest.TestCase):
    def test_lists_repos_with_results_and_counts_passing(self):
        rows = [
            row("Mac", e2e_latest_passed=0, e2e_latest_url="https://gh/1", e2e_detail="0 of 3 nightly runs passed"),
            row("Web Dashboard", e2e_latest_passed=1, e2e_latest_url="https://gh/2", e2e_detail="6 of 6 staging runs passed"),
            row("Browser Extension"),
        ]
        lines = cliq_notify.build_e2e_section(rows, 7)
        self.assertEqual(lines[0], "*6. E2E tests* — latest run passing in 1 of 2 repos (last 7 days)")
        self.assertEqual(lines[1], "• *Mac* — ❌ [latest failed](https://gh/1) · 0 of 3 nightly runs passed")
        self.assertEqual(lines[2], "• *Web Dashboard* — ✅ [latest passed](https://gh/2) · 6 of 6 staging runs passed")
        self.assertEqual(len(lines), 3)

    def test_no_results_no_section(self):
        self.assertEqual(cliq_notify.build_e2e_section([row("Mac")], 7), [])


PRS_MERGED = {
    "label": "PRs merged", "key": "prs_merged", "direction": "at_least",
    "context_key": "prs_open", "context_label": "open now",
}
GOALS = {
    "overall_team": "All teams",
    "teams": {
        "Web Dashboard": [dict(PRS_MERGED, target=60)],
        "Mac": [dict(PRS_MERGED, target=15)],
    },
    "overall": [
        {
            "label": "Roadmap progress", "key": "issues_moved_to_ready_for_qa", "key_label": "issues dev complete",
            "direction": "keep_up",
            "against": [
                {"label": "added", "keys": ["issues_new"]},
                {"label": "QA failed", "keys": ["issues_qa_failed", "issues_found_by_qa"]},
            ],
        },
    ],
}


class GoalsMessageTests(unittest.TestCase):
    def build(self, rows, goals=GOALS):
        with patch("cliq_notify.load_goals", return_value=goals), patch.object(
            cliq_notify, "DORA_DASHBOARD_URL", "https://dora.example"
        ), patch("cliq_notify._local_now", return_value=datetime(2026, 12, 25, 9, 0)):
            return cliq_notify.build_goals_message(rows, 7)

    def test_off_track_first_then_on_track_with_the_numbers_behind_each(self):
        self.assertEqual(
            self.build(WEEK),
            "\n".join([
                "⚠️ *Weekly goals: 2 off track, 1 on track* (last 7 days, Fri 25 Dec)",
                "",
                "⚠️ *Off track*",
                "• *Web Dashboard* — PRs merged 51 (goal 60), 136 open now",
                "• *All teams* — Roadmap progress: behind by 72 (29 issues dev complete vs 18 added and 83 QA failed)",
                "",
                "✅ *On track*",
                "• *Mac* — PRs merged 15 (goal 15), 12 open now",
                "",
                "[Full dashboard →](https://dora.example)",
            ]),
        )

    def test_roadmap_progress_counts_bugs_found_by_qa_as_qa_failed_not_as_added(self):
        # Web: 4 new issues + 56 bugs QA filed straight into QA Failed, on top of 19 failed re-tests.
        message = self.build([WEB_WEEK])
        self.assertIn("behind by 59 (20 issues dev complete vs 4 added and 75 QA failed)", message)

    def test_shipped_goals_give_every_team_pr_line_its_open_prs_and_include_roadmap_progress(self):
        with patch("cliq_notify._local_now", return_value=datetime(2026, 12, 25, 9, 0)):
            message = cliq_notify.build_goals_message(WEEK, 7)
        self.assertIn("PRs merged 51 (goal 15), 136 open now", message)
        self.assertIn("PRs merged 15 (goal 15), 12 open now", message)
        self.assertIn("Roadmap progress: behind by 72", message)
        self.assertLess(message.index("*Off track*"), message.index("*On track*"))
        # Teams with goals but no row in the report are named as not judged, not passed off as fine.
        self.assertIn("*No data, not judged* — PRs merged: Mobile, Windows, Backend", message)


class SendTests(unittest.TestCase):
    def send(self, **options):
        output = io.StringIO()
        with patch.multiple(cliq_notify, CLIQ_WEBHOOK_TOKEN="tok", CLIQ_WEBHOOK_URL=""), patch(
            "cliq_notify.requests.post", return_value=Mock(status_code=204, text="")
        ) as post, contextlib.redirect_stdout(output):
            message = cliq_notify.send_daily_update(precomputed={1: DAY, 7: WEEK}, **options)
        return message, output.getvalue(), post

    def test_dry_run_prints_the_message_and_posts_nothing(self):
        message, printed, post = self.send(dry_run=True)
        post.assert_not_called()
        self.assertEqual(printed, message + "\n")
        self.assertIn("*Weekly goals:", message)

    def test_a_real_run_posts_the_text_a_dry_run_prints(self):
        dry_message, _, _ = self.send(dry_run=True)
        message, printed, post = self.send()
        self.assertEqual(message, dry_message)
        self.assertEqual(printed, "")
        self.assertEqual(json.loads(post.call_args.kwargs["data"]), {"text": message})

    def test_detailed_sends_the_long_report_instead(self):
        message, _, post = self.send(dry_run=True, detailed=True)
        post.assert_not_called()
        self.assertIn("*Dev report*", message)
        self.assertNotIn("Weekly goals", message)


class PostUrlTests(unittest.TestCase):
    def test_channel_message_url_posts_as_the_bot_to_the_named_channel(self):
        with patch.multiple(
            cliq_notify,
            CLIQ_API_BASE="https://cliq.example/api/v2/",
            CLIQ_BOT_NAME="ciupdates",
            CLIQ_WEBHOOK_TOKEN="tok",
        ):
            self.assertEqual(
                cliq_notify._channel_message_url("scrum"),
                "https://cliq.example/api/v2/channelsbyname/scrum/message?bot_unique_name=ciupdates&zapikey=tok",
            )

    def test_falls_back_to_bot_incoming_when_direct_post_fails(self):
        responses = [Mock(status_code=400, text="bad"), Mock(status_code=200, text="ok")]
        with patch.multiple(cliq_notify, CLIQ_WEBHOOK_TOKEN="tok", CLIQ_WEBHOOK_URL=""), patch(
            "cliq_notify.requests.post", side_effect=responses
        ) as post:
            self.assertTrue(cliq_notify.post_to_cliq("hi", "scrum"))
        self.assertIn("/channelsbyname/scrum/message", post.call_args_list[0].args[0])
        self.assertIn("/bots/", post.call_args_list[1].args[0])

    def test_does_not_fall_back_when_direct_post_succeeds(self):
        with patch.multiple(cliq_notify, CLIQ_WEBHOOK_TOKEN="tok", CLIQ_WEBHOOK_URL=""), patch(
            "cliq_notify.requests.post", return_value=Mock(status_code=204, text="")
        ) as post:
            self.assertTrue(cliq_notify.post_to_cliq("hi", "scrum"))
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
