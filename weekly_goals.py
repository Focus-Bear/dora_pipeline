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
        return GoalResult(team, goal["label"], Status.NO_DATA, "{} no data".format(goal["label"]))
    if met:
        return GoalResult(team, goal["label"], Status.ON_TRACK)
    return GoalResult(team, goal["label"], Status.MISSED, _miss_detail(goal, value, previous, row))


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


def _team_line(team: str, results: List[GoalResult]) -> str:
    missed = [result.detail for result in results if result.status is Status.MISSED]
    unknown = [result.detail for result in results if result.status is Status.NO_DATA]
    if missed:
        return "• *{}* {} {}".format(team, ICON_AT_RISK, SEPARATOR.join(missed + unknown))
    if unknown:
        return "• *{}* {} {}".format(team, ICON_NO_DATA, SEPARATOR.join(unknown))
    return "• *{}* {}".format(team, ICON_ON_TRACK)


def _dashboard_link(dashboard_url: str) -> str:
    return "[Full dashboard →]({})".format(dashboard_url) if dashboard_url else ""


def format_exception_report(results: List[GoalResult], window_days: int, dashboard_url: str, date_label: str) -> str:
    """A short Cliq message: a header, one line per team, a dashboard link."""
    judged = [result for result in results if result.status is not Status.NO_DATA]
    missed = [result for result in judged if result.status is Status.MISSED]
    link = _dashboard_link(dashboard_url)
    if not missed and len(judged) == len(results):
        headline = "{} *All {} weekly goals on track* (last {} days, {})".format(
            ICON_ON_TRACK, len(results), window_days, date_label
        )
        return SEPARATOR.join(part for part in (headline, link) if part)

    headline = "{} *Weekly goals: {} of {} at risk* (last {} days, {})".format(
        ICON_AT_RISK if missed else ICON_ON_TRACK, len(missed), len(judged), window_days, date_label
    )
    teams: Dict[str, List[GoalResult]] = {}
    for result in results:
        teams.setdefault(result.team, []).append(result)
    lines = [headline] + [_team_line(team, team_results) for team, team_results in teams.items()]
    return "\n".join(lines + ([link] if link else []))
