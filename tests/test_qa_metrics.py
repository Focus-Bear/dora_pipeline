import unittest
from datetime import datetime, timedelta

import qa_metrics as q
from qa_metrics import UTC, StatusChange

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
READY = ["Ready for QA"]
PASSED = ["QA Passed/Done"]


def hours_ago(hours: float) -> datetime:
    return NOW - timedelta(hours=hours)


def item(status, events=None, created_hours_ago=1000, updated_hours_ago=None, status_hours_ago=None):
    """A board item; updated_at defaults to the newest event (or long ago)."""
    newest_event = max((change.at for change in events or []), default=None)
    return {
        "status": status,
        "status_updated_at": hours_ago(status_hours_ago) if status_hours_ago is not None else newest_event,
        "item_created_at": hours_ago(created_hours_ago),
        "item_updated_at": hours_ago(updated_hours_ago) if updated_hours_ago is not None else (newest_event or hours_ago(900)),
        "events": events,
    }


def change(hours, previous, current):
    return StatusChange(hours_ago(hours), previous, current)


class StatusAtTests(unittest.TestCase):
    def test_unchanged_item_keeps_current_status(self):
        self.assertEqual(q.status_at(item("Ready for QA"), hours_ago(24)), "Ready for QA")

    def test_status_before_a_later_change_is_its_previous_value(self):
        moved = item("QA Passed/Done", [change(5, "Ready for QA", "QA Passed/Done")])
        self.assertEqual(q.status_at(moved, hours_ago(24)), "Ready for QA")
        self.assertEqual(q.status_at(moved, hours_ago(1)), "QA Passed/Done")

    def test_uses_first_change_after_the_time(self):
        hopped = item("Done", [
            change(30, "In Progress", "Ready for QA"),
            change(10, "Ready for QA", "QA in Progress"),
            change(2, "QA in Progress", "Done"),
        ])
        self.assertEqual(q.status_at(hopped, hours_ago(48)), "In Progress")
        self.assertEqual(q.status_at(hopped, hours_ago(24)), "Ready for QA")
        self.assertEqual(q.status_at(hopped, hours_ago(5)), "QA in Progress")

    def test_item_added_after_the_time_had_no_status(self):
        self.assertIsNone(q.status_at(item("Ready for QA", created_hours_ago=3), hours_ago(24)))

    def test_empty_previous_status_means_none(self):
        added = item("Ready for QA", [change(3, None, "Ready for QA")], created_hours_ago=200)
        self.assertIsNone(q.status_at(added, hours_ago(24)))

    def test_other_field_changes_do_not_change_status(self):
        edited = item("Ready for QA", events=[], updated_hours_ago=2)
        self.assertEqual(q.status_at(edited, hours_ago(24)), "Ready for QA")

    def test_status_change_without_history_is_unknown(self):
        unrecorded = item("Ready for QA", events=[], updated_hours_ago=2, status_hours_ago=2)
        self.assertIsNone(q.status_at(unrecorded, hours_ago(24)))


class CountTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            item("Ready for QA"),
            item("QA Passed/Done", [change(5, "Ready for QA", "QA Passed/Done")]),
            item("Ready for QA", [change(30, "In Progress", "Ready for QA")]),
            item("QA Failed", [change(3, "QA in Progress", "QA Failed")]),
            item("In Progress"),
        ]

    def test_counts_in_the_past(self):
        self.assertEqual(q.count_in_statuses_at(self.items, READY, hours_ago(24)), 3)
        self.assertEqual(q.count_in_statuses_at(self.items, READY, hours_ago(48)), 2)

    def test_moves_within_window(self):
        self.assertEqual(q.count_moved_into(self.items, PASSED, hours_ago(24)), 1)
        self.assertEqual(q.count_moved_into(self.items, ["QA Failed"], hours_ago(24)), 1)
        self.assertEqual(q.count_moved_into(self.items, READY, hours_ago(24)), 0)
        self.assertEqual(q.count_moved_into(self.items, READY, hours_ago(24 * 7)), 1)

    def test_move_between_options_of_the_same_group_is_ignored(self):
        duplicate = item("Ready for QA", [change(2, "Ready for QA", "Ready for QA")])
        self.assertFalse(q.moved_into(duplicate, READY, hours_ago(24)))

    def test_required_previous_status(self):
        closed_from_qa = item("Done/Closed", [change(2, "QA", "Done/Closed")])
        closed_from_backlog = item("Done/Closed", [change(2, "Backlog", "Done/Closed")])
        self.assertTrue(q.moved_into(closed_from_qa, ["Done/Closed"], hours_ago(24), ["Ready for QA", "QA"]))
        self.assertFalse(q.moved_into(closed_from_backlog, ["Done/Closed"], hours_ago(24), ["Ready for QA", "QA"]))

    def test_falls_back_to_status_timestamp_without_history(self):
        unrecorded = item("QA Passed/Done", events=[], updated_hours_ago=2, status_hours_ago=2)
        self.assertTrue(q.moved_into(unrecorded, PASSED, hours_ago(24)))
        self.assertFalse(q.moved_into(unrecorded, PASSED, hours_ago(24), ["Ready for QA"]))

    def test_empty_status_group_never_matches(self):
        self.assertEqual(q.count_moved_into(self.items, [], hours_ago(24)), 0)

    def test_window_end_excludes_later_moves(self):
        # The previous window: 48 h ago to 24 h ago.
        self.assertEqual(q.count_moved_into(self.items, READY, hours_ago(48), until=hours_ago(24)), 1)
        self.assertEqual(q.count_moved_into(self.items, PASSED, hours_ago(48), until=hours_ago(24)), 0)

    def test_window_end_applies_to_the_fallback(self):
        unrecorded = item("QA Passed/Done", events=[], updated_hours_ago=2, status_hours_ago=2)
        self.assertFalse(q.moved_into(unrecorded, PASSED, hours_ago(24), until=hours_ago(12)))


IN_QA = ["Ready for QA", "QA in Progress"]
FAILED = ["QA Failed"]


class TestedTests(unittest.TestCase):
    def test_counts_each_qa_result_once(self):
        items = [
            item("QA Passed/Done", [change(5, "Ready for QA", "QA Passed/Done")]),
            item("QA Failed", [change(3, "QA in Progress", "QA Failed")]),
            # Failed then passed in the same window: one issue tested.
            item("QA Passed/Done", [change(20, "QA in Progress", "QA Failed"), change(4, "QA in Progress", "QA Passed/Done")]),
        ]
        self.assertEqual(q.count_tested(items, PASSED, FAILED, IN_QA, hours_ago(24)), 3)

    def test_ignores_moves_that_are_not_qa_results(self):
        items = [
            # Filed straight into QA Failed.
            item("QA Failed", [change(3, None, "QA Failed")]),
            # Bulk clean-up with no recorded history.
            item("QA Passed/Done", events=[], updated_hours_ago=2, status_hours_ago=2),
            item("QA Passed/Done", [change(3, "Backlog", "QA Passed/Done")]),
        ]
        self.assertEqual(q.count_tested(items, PASSED, FAILED, IN_QA, hours_ago(24)), 0)

    def test_failure_after_a_pass_counts(self):
        regressed = item("QA Failed", [change(3, "QA Passed/Done", "QA Failed")])
        self.assertEqual(q.count_tested([regressed], PASSED, FAILED, IN_QA, hours_ago(24)), 1)


def filed(status, events, issue_hours_ago):
    """A board item for an issue filed `issue_hours_ago` hours ago."""
    entry = item(status, events, created_hours_ago=issue_hours_ago)
    entry["issue_created_at"] = hours_ago(issue_hours_ago)
    return entry


class BulkMoveTests(unittest.TestCase):
    def burst(self, size, gap_minutes=0.5, start_hours_ago=5):
        return [
            item("QA Passed/Done", [change(start_hours_ago - index * gap_minutes / 60, "Ready for QA", "QA Passed/Done")])
            for index in range(size)
        ]

    def test_a_board_clean_up_is_not_a_qa_result(self):
        items = q.mark_bulk_moves(self.burst(q.BULK_MOVE_MIN_ITEMS), PASSED)
        self.assertEqual(q.count_moved_into(items, PASSED, hours_ago(24), READY), 0)

    def test_a_qa_session_still_counts(self):
        items = q.mark_bulk_moves(self.burst(q.BULK_MOVE_MIN_ITEMS - 1) + self.burst(5, gap_minutes=30, start_hours_ago=20), PASSED)
        self.assertEqual(q.count_moved_into(items, PASSED, hours_ago(24), READY), q.BULK_MOVE_MIN_ITEMS - 1 + 5)

    def test_moves_spaced_out_do_not_form_a_burst(self):
        items = q.mark_bulk_moves(self.burst(q.BULK_MOVE_MIN_ITEMS * 2, gap_minutes=3), PASSED)
        self.assertEqual(q.count_moved_into(items, PASSED, hours_ago(24), READY), q.BULK_MOVE_MIN_ITEMS * 2)

    def test_history_is_kept_and_the_fallback_is_not_used(self):
        items = q.mark_bulk_moves(self.burst(q.BULK_MOVE_MIN_ITEMS), PASSED)
        self.assertEqual(q.status_at(items[0], hours_ago(24)), "Ready for QA")
        self.assertEqual(q.count_moved_into(items, PASSED, hours_ago(24)), 0)

    def test_only_moves_into_the_given_statuses_are_flagged(self):
        items = q.mark_bulk_moves(self.burst(q.BULK_MOVE_MIN_ITEMS), READY)
        self.assertEqual(q.count_moved_into(items, PASSED, hours_ago(24), READY), q.BULK_MOVE_MIN_ITEMS)


class FiledIntoTests(unittest.TestCase):
    def test_bug_filed_straight_into_qa_failed(self):
        found = filed("QA Failed", [change(3, None, "QA Failed")], issue_hours_ago=3)
        self.assertTrue(q.filed_into(found, FAILED, hours_ago(24)))

    def test_still_counts_after_a_developer_picks_it_up(self):
        picked_up = filed("In Progress", [change(20, None, "QA Failed"), change(2, "QA Failed", "In Progress")], issue_hours_ago=20)
        self.assertTrue(q.filed_into(picked_up, FAILED, hours_ago(24)))

    def test_issue_filed_elsewhere_and_failed_later_is_not_filed_into(self):
        # Filed into the backlog, then failed a re-test: a QA failure, not a bug QA found.
        retested = filed("QA Failed", [change(20, None, "Todo"), change(2, "Ready for QA", "QA Failed")], issue_hours_ago=20)
        self.assertFalse(q.filed_into(retested, FAILED, hours_ago(24)))

    def test_status_set_without_recorded_history_uses_current_status(self):
        unrecorded = filed("QA Failed", [], issue_hours_ago=5)
        self.assertTrue(q.filed_into(unrecorded, FAILED, hours_ago(24)))

    def test_window_boundaries(self):
        found_25h_ago = filed("QA Failed", [change(25, None, "QA Failed")], issue_hours_ago=25)
        found_exactly_24h_ago = filed("QA Failed", [change(24, None, "QA Failed")], issue_hours_ago=24)
        items = [found_25h_ago, found_exactly_24h_ago]
        # Windows are (since, until]: an issue filed exactly at the start belongs to the window before.
        self.assertEqual(q.count_filed_into(items, FAILED, hours_ago(24)), 0)
        self.assertEqual(q.count_filed_into(items, FAILED, hours_ago(24 * 7)), 2)
        self.assertEqual(q.count_filed_into(items, FAILED, hours_ago(48), until=hours_ago(24)), 2)

    def test_unknown_creation_time_never_counts(self):
        self.assertFalse(q.filed_into(item("QA Failed", [change(3, None, "QA Failed")]), FAILED, hours_ago(24)))

    def test_empty_status_group_never_matches(self):
        self.assertFalse(q.filed_into(filed("QA Failed", [], issue_hours_ago=3), [], hours_ago(24)))


class BacklogTests(unittest.TestCase):
    def setUp(self):
        def waiting(number, days, status="Ready for QA"):
            entry = item(status, status_hours_ago=24 * days)
            entry.update({"number": number, "title": f"Issue {number}", "url": f"https://x/{number}", "repository": "Focus-Bear/Mac-App"})
            return entry

        self.items = [waiting(1, 3), waiting(2, 40), waiting(3, 10), waiting(4, 99, status="In Progress")]

    def test_lists_ready_issues_oldest_first(self):
        backlog = q.qa_backlog(self.items, READY, NOW)
        self.assertEqual([entry.number for entry in backlog], [2, 3, 1])
        self.assertEqual(backlog[0].age_days, 40)
        self.assertEqual(backlog[0].url, "https://x/2")

    def test_falls_back_to_board_join_time(self):
        joined = item("Ready for QA", created_hours_ago=24 * 5)
        self.assertEqual(q.qa_backlog([joined], READY, NOW)[0].age_days, 5)

    def test_median_and_oldest(self):
        backlog = q.qa_backlog(self.items, READY, NOW)
        self.assertEqual(q.median_age_days(backlog), 10)
        self.assertEqual(q.oldest_age_days(backlog), 40)
        self.assertIsNone(q.median_age_days([]))
        self.assertIsNone(q.oldest_age_days([]))


class TrendTests(unittest.TestCase):
    def test_trend_label(self):
        self.assertEqual(q.trend_label(10, 7), "↑3")
        self.assertEqual(q.trend_label(7, 10), "↓3")
        self.assertEqual(q.trend_label(5, 5), "→")
        self.assertEqual(q.trend_label(None, 5), q.NOT_AVAILABLE)
        self.assertEqual(q.trend_label(5, None), q.NOT_AVAILABLE)


class DaysSinceTests(unittest.TestCase):
    def test_whole_days(self):
        self.assertEqual(q.days_since(NOW - timedelta(days=3, hours=23), NOW), 3)
        self.assertEqual(q.days_since(NOW - timedelta(hours=1), NOW), 0)

    def test_future_or_missing(self):
        self.assertEqual(q.days_since(NOW + timedelta(hours=5), NOW), 0)
        self.assertIsNone(q.days_since(None, NOW))


class HelperTests(unittest.TestCase):
    def test_parse_iso(self):
        self.assertEqual(q.parse_iso("2026-10-21T15:28:29Z"), datetime(2026, 10, 21, 15, 28, 29, tzinfo=UTC))
        self.assertIsNone(q.parse_iso(""))
        self.assertIsNone(q.parse_iso("not a date"))

    def test_percent(self):
        self.assertEqual(q.percent(1, 3), 33)
        self.assertIsNone(q.percent(1, 0))
        self.assertIsNone(q.percent(None, 3))

    def test_sum_optional(self):
        self.assertEqual(q.sum_optional([1, None, 2]), 3)
        self.assertIsNone(q.sum_optional([None, None]))


STARTED = ["In Progress", "Ready for QA", "QA Passed/Done"]


def issue(status, opened_hours_ago=1000, closed_hours_ago=None, **board):
    """A board item for an issue opened (and maybe closed) the given hours ago."""
    entry = item(status, **board)
    entry["issue_created_at"] = hours_ago(opened_hours_ago)
    entry["issue_closed_at"] = None if closed_hours_ago is None else hours_ago(closed_hours_ago)
    return entry


class ProductBacklogTests(unittest.TestCase):
    def test_open_issue_in_a_not_started_column_is_backlog(self):
        self.assertTrue(q.in_product_backlog_at(issue("This quarter"), STARTED, NOW))
        self.assertFalse(q.in_product_backlog_at(issue("In Progress"), STARTED, NOW))

    def test_open_issue_with_no_status_is_backlog(self):
        self.assertTrue(q.in_product_backlog_at(issue(None), STARTED, NOW))

    def test_closed_issue_is_not_backlog_but_was_before_it_closed(self):
        closed = issue("This quarter", closed_hours_ago=5)
        self.assertFalse(q.in_product_backlog_at(closed, STARTED, NOW))
        self.assertTrue(q.in_product_backlog_at(closed, STARTED, hours_ago(24)))

    def test_issue_not_opened_yet_is_not_backlog(self):
        self.assertFalse(q.in_product_backlog_at(issue("This quarter", opened_hours_ago=5), STARTED, hours_ago(24)))

    def test_issue_opened_before_it_joined_the_board_was_backlog(self):
        late_to_board = issue("In Progress", opened_hours_ago=500, created_hours_ago=5, status_hours_ago=5, updated_hours_ago=5)
        self.assertTrue(q.in_product_backlog_at(late_to_board, STARTED, hours_ago(24)))
        self.assertFalse(q.in_product_backlog_at(late_to_board, STARTED, NOW))

    def test_picked_up_issue_was_backlog_before_the_move(self):
        picked_up = issue("In Progress", events=[change(5, "This quarter", "In Progress")])
        self.assertTrue(q.in_product_backlog_at(picked_up, STARTED, hours_ago(24)))
        self.assertFalse(q.in_product_backlog_at(picked_up, STARTED, NOW))

    def test_status_changed_without_history_is_taken_as_the_current_one(self):
        reprioritised = issue("Next quarter", status_hours_ago=5, updated_hours_ago=5)
        moved_to_done = issue("QA Passed/Done", status_hours_ago=5, updated_hours_ago=5)
        self.assertEqual(q.backlog_status_at(reprioritised, hours_ago(24)), "Next quarter")
        self.assertTrue(q.in_product_backlog_at(reprioritised, STARTED, hours_ago(24)))
        self.assertFalse(q.in_product_backlog_at(moved_to_done, STARTED, hours_ago(24)))

    def test_change_counts_what_joined_and_left(self):
        items = [
            issue("This quarter"),
            issue("This month", opened_hours_ago=5, created_hours_ago=5),
            issue("In Progress", events=[change(5, "This quarter", "In Progress")]),
            issue("Next quarter", closed_hours_ago=5),
            issue("QA Passed/Done"),
            issue("This quarter", events=[change(5, "In Progress", "This quarter")]),
        ]
        self.assertEqual(
            q.product_backlog_change(items, STARTED, hours_ago(24), NOW),
            q.BacklogChange(now=3, before=3, added=2, left=2),
        )


if __name__ == "__main__":
    unittest.main()
