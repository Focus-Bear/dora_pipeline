import csv
import os
import tempfile
import unittest
from datetime import datetime, timedelta

import repo_summary as rs
from qa_metrics import UTC, StatusChange
from release_velocity import Release

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
MAC = next(repo for repo in rs.REPOS if repo["short_name"] == "Mac-App")
EXTENSION = next(repo for repo in rs.REPOS if repo["qa"] is None)


def board_item(status, events, item_updated, number=1, opened_days_ago=100, closed_days_ago=None):
    return {
        "id": f"I_{number}",
        "number": number,
        "title": f"Issue {number}",
        "url": f"https://github.com/Focus-Bear/Mac-App/issues/{number}",
        "repository": "Focus-Bear/Mac-App",
        "status": status,
        "status_updated_at": events[-1].at if events else None,
        "item_created_at": NOW - timedelta(days=opened_days_ago),
        "issue_created_at": NOW - timedelta(days=opened_days_ago),
        "issue_closed_at": None if closed_days_ago is None else NOW - timedelta(days=closed_days_ago),
        "item_updated_at": item_updated,
        "events": events,
    }


class CountQueryTests(unittest.TestCase):
    def test_queries_per_window(self):
        queries = rs.count_queries("Focus-Bear/Mac-App", [1, 7], NOW)
        self.assertEqual(queries["prs_open"], "repo:Focus-Bear/Mac-App is:pr is:open")
        self.assertEqual(queries["prs_merged_1d"], "repo:Focus-Bear/Mac-App is:pr is:merged merged:>=2026-10-21T12:00:00Z")
        self.assertEqual(queries["bugs_created_7d"], "repo:Focus-Bear/Mac-App is:issue label:bug created:>=2026-10-15T12:00:00Z")
        self.assertEqual(
            queries["prs_merged_prev_7d"],
            "repo:Focus-Bear/Mac-App is:pr is:merged merged:2026-10-08T12:00:00Z..2026-10-15T11:59:59Z",
        )
        self.assertEqual(
            queries["issues_created_prev_1d"],
            "repo:Focus-Bear/Mac-App is:issue created:2026-10-20T12:00:00Z..2026-10-21T11:59:59Z",
        )
        self.assertEqual(queries["unboarded_open"], "repo:Focus-Bear/Mac-App is:issue no:project is:open")
        self.assertEqual(
            queries["unboarded_added_7d"], "repo:Focus-Bear/Mac-App is:issue no:project is:open created:>=2026-10-15T12:00:00Z"
        )
        self.assertEqual(
            queries["unboarded_left_7d"],
            "repo:Focus-Bear/Mac-App is:issue no:project created:<2026-10-15T12:00:00Z closed:>=2026-10-15T12:00:00Z",
        )
        self.assertEqual(len(queries), 4 + 7 * 2)


class StatusChangeParsingTests(unittest.TestCase):
    def test_keeps_only_this_boards_changes_in_order(self):
        node = {
            "id": "I_1",
            "timelineItems": {
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {"createdAt": "2026-10-21T15:00:00Z", "previousStatus": "Ready for QA", "status": "QA Passed/Done", "project": {"number": 1}},
                    {"createdAt": "2026-10-20T15:00:00Z", "previousStatus": "", "status": "Ready for QA", "project": {"number": 1}},
                    {"createdAt": "2026-10-21T16:00:00Z", "previousStatus": "Todo", "status": "Done", "project": {"number": 99}},
                ],
            },
        }
        changes = rs._status_changes(node, 1)
        self.assertEqual([change.current for change in changes], ["Ready for QA", "QA Passed/Done"])
        self.assertIsNone(changes[0].previous)


class ReportRowTests(unittest.TestCase):
    def setUp(self):
        passed = board_item(
            "QA Passed/Done",
            [StatusChange(NOW - timedelta(hours=3), "Ready for QA", "QA Passed/Done")],
            NOW - timedelta(hours=3),
        )
        waiting = board_item(
            "Ready for QA",
            [StatusChange(NOW - timedelta(days=3), "In Progress", "Ready for QA")],
            NOW - timedelta(days=3),
            number=2,
        )
        failed_last_week = board_item(
            "QA Failed",
            [StatusChange(NOW - timedelta(days=10), "QA in Progress", "QA Failed")],
            NOW - timedelta(days=10),
            number=3,
        )
        still_waiting = board_item("This quarter", None, NOW - timedelta(days=50), number=4)
        filed_this_week = board_item("This month", None, NOW - timedelta(days=2), number=5, opened_days_ago=2)
        picked_up = board_item(
            "In Progress",
            [StatusChange(NOW - timedelta(days=1), "This month", "In Progress")],
            NOW - timedelta(days=1),
            number=6,
        )
        closed_unstarted = board_item("Next quarter", None, NOW - timedelta(days=90), number=7, closed_days_ago=4)
        self.inputs = rs.SummaryInputs(
            fetched_at=NOW,
            items_by_repo={
                "Mac-App": [passed, waiting, failed_last_week, still_waiting, filed_this_week, picked_up, closed_unstarted],
                "chrome_extension": [],
            },
            counts_by_repo={
                "Mac-App": {"prs_open": 15, "prs_draft": 2, "prs_approved": 1, "prs_merged_7d": 22,
                            "prs_merged_prev_7d": 18, "issues_created_7d": 27, "issues_created_prev_7d": 30,
                            "bugs_created_7d": 19, "unboarded_open": 10, "unboarded_added_7d": 4,
                            "unboarded_left_7d": 1},
                "chrome_extension": {"prs_open": 3},
            },
            releases_by_repo={"Mac-App": Release(NOW - timedelta(days=49, hours=2), "3.35.535", "Sparkle appcast")},
        )

    def test_qa_board_repo(self):
        row = rs.build_repo_row(MAC, 7, self.inputs)
        self.assertEqual(row["issues_ready_for_qa"], 1)
        self.assertEqual(row["ready_for_qa_1d_ago"], 2)
        self.assertEqual(row["ready_for_qa_7d_ago"], 1)
        self.assertEqual(row["issues_qa_completed"], 1)
        self.assertEqual(row["issues_qa_failed"], 0)
        self.assertEqual(row["issues_moved_to_ready_for_qa"], 1)
        self.assertEqual(row["issues_qa_tested"], 1)
        self.assertEqual(row["issues_qa_failed_prev"], 1)
        self.assertEqual(row["issues_qa_tested_prev"], 1)
        self.assertEqual(row["qa_backlog_oldest_days"], 3)
        self.assertEqual([entry.number for entry in row["qa_backlog"]], [2])
        self.assertEqual(row["prs_merged"], 22)
        self.assertEqual(row["prs_merged_prev"], 18)
        self.assertEqual(row["issues_created_prev"], 30)
        self.assertEqual(row["days_since_last_release"], 49)
        self.assertEqual(row["release_version"], "3.35.535")

    def test_product_backlog_counts_unstarted_board_issues_and_unboarded_ones(self):
        row = rs.build_repo_row(MAC, 7, self.inputs)
        # On the board: #4 and #5 wait now; a week ago #4, #6 (not picked up yet) and #7 (not closed yet) did.
        self.assertEqual(row["backlog_issues"], 2 + 10)
        self.assertEqual(row["backlog_issues_prev"], 3 + 10 - 4 + 1)
        self.assertEqual(row["backlog_added"], 1 + 4)
        self.assertEqual(row["backlog_left"], 2 + 1)
        self.assertEqual(row["backlog_unboarded"], 10)
        self.assertEqual(row["backlog_issues"] - row["backlog_issues_prev"], row["backlog_added"] - row["backlog_left"])

    def test_repo_without_qa_board(self):
        row = rs.build_repo_row(EXTENSION, 7, self.inputs)
        self.assertIsNone(row["issues_ready_for_qa"])
        self.assertIsNone(row["issues_qa_completed"])
        self.assertIsNone(row["issues_qa_tested"])
        self.assertEqual(row["qa_backlog"], [])
        self.assertIsNone(row["days_since_last_release"])
        self.assertEqual(row["prs_open"], 3)
        self.assertEqual(row["backlog_issues"], 0)

    def test_csv_keeps_legacy_columns_first_and_blanks_unknowns(self):
        rows = [rs.build_repo_row(MAC, 7, self.inputs), rs.build_repo_row(EXTENSION, 7, self.inputs)]
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "summary.csv")
            rs.write_csv(rows, path)
            with open(path, encoding="utf-8") as handle:
                header = handle.readline().strip().split(",")
                handle.seek(0)
                written = list(csv.DictReader(handle))
        self.assertEqual(header[:8], rs.CSV_FIELDNAMES[:8])
        self.assertEqual(written[1]["issues_ready_for_qa"], "")
        self.assertEqual(written[0]["ready_for_qa_1d_ago"], "2")

    def test_backlog_csv_lists_every_board_oldest_first(self):
        rows = [rs.build_repo_row(MAC, 7, self.inputs), rs.build_repo_row(EXTENSION, 7, self.inputs)]
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "backlog.csv")
            rs.write_backlog_csv(rows, path)
            with open(path, encoding="utf-8") as handle:
                written = list(csv.DictReader(handle))
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0]["board"], "Mac")
        self.assertEqual(written[0]["number"], "2")
        self.assertEqual(written[0]["age_days"], "3")


class BoardConfigTests(unittest.TestCase):
    def test_every_board_names_its_started_columns(self):
        for repo in rs.REPOS:
            with self.subTest(repo=repo["short_name"]):
                self.assertTrue(repo["in_development"])
                self.assertIsInstance(repo["closed"], list)
                self.assertTrue(set(repo["in_development"]) <= set(rs.started_statuses(repo)))

    def test_qa_columns_are_not_backlog(self):
        self.assertIn("Ready for QA", rs.started_statuses(MAC))
        self.assertIn("QA Failed", rs.started_statuses(MAC))
        self.assertNotIn("This quarter", rs.started_statuses(MAC))

    def test_bearlymail_is_tracked(self):
        self.assertIn("Focus-Bear/bearlymail", [repo["name"] for repo in rs.REPOS])

    def test_every_qa_board_names_its_columns(self):
        for repo in rs.REPOS:
            if repo["qa"] is None:
                continue
            with self.subTest(repo=repo["short_name"]):
                self.assertEqual(set(repo["qa"]), {"ready", "testing", "passed", "failed"})
                self.assertTrue(repo["qa"]["ready"])


if __name__ == "__main__":
    unittest.main()
