"""
Weekly goals as an exception report.

Goals live in weekly_goals.json (per team, per metric, direction + target), taken from the
OKR deck's "Health metrics" slide. This module only decides which goals are missed and how
that reads in Cliq; it never hard-codes a number.

A goal's direction is one of:
  at_least  value must be >= target            (e.g. PRs merged per week)
  at_most   value must be <= target
  decrease  value must be below `previous_key`  (e.g. backlog fewer than a week ago)
  passing   value must be 1                    (e.g. the latest e2e run passed); a miss links
            `url_key` and adds `detail_key`'s text

A goal whose figure is unknown is NO_DATA, never a miss, so a failed fetch cannot raise a false alarm.

Every team line also shows the config's `snapshot` figures (e.g. PRs merged, QA passed, QA failed),
met or not, so the short message still says how much moved. A snapshot figure with a missed goal on
the same key shows the goal instead of repeating it; a repo without that figure (no QA Failed
column, say) leaves it out.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from qa_metrics import sum_optional

GOALS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weekly_goals.json")

AT_LEAST = "at_least"
AT_MOST = "at_most"
DECREASE = "decrease"
PASSING = "passing"

ICON_ON_TRACK = "✅"
ICON_AT_RISK = "⚠️"
ICON_NO_DATA = "➖"
SEPARATOR = " · "

Row = Dict[str, Any]
Goal = Dict[str, Any]


class Status(Enum):
    ON_TRACK = "on_track"
    MISSED = "missed"
    NO_DATA = "no_data"


@dataclass(frozen=True)
class GoalResult:
    team: str
    label: str
    key: str
    status: Status
    detail: str = ""


def load_goals(path: str = GOALS_FILE) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as goals_file:
        return json.load(goals_file)


def _number(row: Row, key: Optional[str]) -> Optional[int]:
    value = row.get(key) if key else None
    return None if value is None or value == "" else int(value)


def _is_met(goal: Goal, value: int, previous: Optional[int]) -> Optional[bool]:
    """Whether `value` meets the goal; None when a comparison figure is missing."""
    direction = goal["direction"]
    if direction == AT_LEAST:
        return value >= goal["target"]
    if direction == AT_MOST:
        return value <= goal["target"]
    if direction == DECREASE:
        return None if previous is None else value < previous
    if direction == PASSING:
        return value == 1
    raise ValueError("Unknown goal direction: {}".format(direction))


def _failed_detail(goal: Goal, row: Row) -> str:
    url = row.get(goal.get("url_key") or "")
    failed = "[{} failed]({})".format(goal["label"], url) if url else "{} failed".format(goal["label"])
    detail = row.get(goal.get("detail_key") or "")
    return "{} ({})".format(failed, detail) if detail else failed


def _miss_detail(goal: Goal, value: int, previous: Optional[int], row: Row) -> str:
    if goal["direction"] == PASSING:
        return _failed_detail(goal, row)
    if goal["direction"] == DECREASE:
        return "{} {} (was {})".format(goal["label"], value, previous)
    comparison = "goal {}" if goal["direction"] == AT_LEAST else "goal max {}"
    return "{} {} ({})".format(goal["label"], value, comparison.format(goal["target"]))


def evaluate_goal(team: str, goal: Goal, row: Optional[Row]) -> GoalResult:
    row = row or {}
    value = _number(row, goal["key"])
    previous = _number(row, goal.get("previous_key"))
    met = None if value is None else _is_met(goal, value, previous)
    if met is None:
        return GoalResult(team, goal["label"], goal["key"], Status.NO_DATA, "{} no data".format(goal["label"]))
    if met:
        return GoalResult(team, goal["label"], goal["key"], Status.ON_TRACK)
    return GoalResult(team, goal["label"], goal["key"], Status.MISSED, _miss_detail(goal, value, previous, row))


def _overall_row(rows: List[Row], goals: List[Goal]) -> Row:
    """Sums every figure the overall goals use across all repos (unknown when no repo knows it)."""
    keys = {goal[key] for goal in goals for key in ("key", "previous_key") if goal.get(key)}
    return {key: sum_optional(_number(row, key) for row in rows) for key in keys}


def evaluate_goals(config: Dict[str, Any], rows: List[Row]) -> List[GoalResult]:
    """Every configured goal's result, teams in config order, the overall goals last."""
    by_team = {row.get("display_name"): row for row in rows}
    results = [
        evaluate_goal(team, goal, by_team.get(team))
        for team, goals in config["teams"].items()
        for goal in goals
    ]
    overall_goals = config.get("overall", [])
    overall_row = _overall_row(rows, overall_goals)
    return results + [evaluate_goal(config["overall_team"], goal, overall_row) for goal in overall_goals]


def _snapshot_parts(snapshot: List[Goal], row: Row, missed: Dict[str, GoalResult]) -> List[str]:
    parts = []
    for figure in snapshot:
        value = _number(row, figure["key"])
        if value is None:
            continue
        miss = missed.get(figure["key"])
        parts.append(miss.detail if miss else "{} {}".format(figure["label"], value))
    return parts


def _team_icon(results: List[GoalResult]) -> str:
    statuses = {result.status for result in results}
    if Status.MISSED in statuses:
        return ICON_AT_RISK
    if Status.NO_DATA in statuses:
        return ICON_NO_DATA
    return ICON_ON_TRACK if results else ""


def _team_line(team: str, results: List[GoalResult], row: Row, snapshot: List[Goal]) -> str:
    """The team's snapshot figures, then any other missed goals, then any without data."""
    snapshot_keys = {figure["key"] for figure in snapshot}
    missed = {result.key: result for result in results if result.status is Status.MISSED}
    other_missed = [result.detail for key, result in missed.items() if key not in snapshot_keys]
    unknown = [result.detail for result in results if result.status is Status.NO_DATA]
    parts = _snapshot_parts(snapshot, row, missed) + other_missed + unknown
    return " ".join(part for part in ("• *{}*".format(team), _team_icon(results), SEPARATOR.join(parts)) if part)


def _dashboard_link(dashboard_url: str) -> str:
    return "[Full dashboard →]({})".format(dashboard_url) if dashboard_url else ""


def _headline(results: List[GoalResult], window_days: int, date_label: str) -> str:
    judged = [result for result in results if result.status is not Status.NO_DATA]
    missed = [result for result in judged if result.status is Status.MISSED]
    if not missed and len(judged) == len(results):
        return "{} *All {} weekly goals on track* (last {} days, {})".format(ICON_ON_TRACK, len(results), window_days, date_label)
    return "{} *Weekly goals: {} of {} at risk* (last {} days, {})".format(
        ICON_AT_RISK if missed else ICON_ON_TRACK, len(missed), len(judged), window_days, date_label
    )


def format_exception_report(config: Dict[str, Any], rows: List[Row], window_days: int, dashboard_url: str, date_label: str) -> str:
    """A short Cliq message: a header, one line per team (snapshot figures + misses), a dashboard link."""
    results = evaluate_goals(config, rows)
    by_team = {row.get("display_name"): row for row in rows}
    snapshot = config.get("snapshot", [])
    teams = list(config["teams"]) + [config["overall_team"]]
    lines = [_headline(results, window_days, date_label)]
    for team in teams:
        team_results = [result for result in results if result.team == team]
        team_snapshot = snapshot if team in config["teams"] else []
        lines.append(_team_line(team, team_results, by_team.get(team) or {}, team_snapshot))
    link = _dashboard_link(dashboard_url)
    return "\n".join(lines + ([link] if link else []))
