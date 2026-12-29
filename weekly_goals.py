"""
Weekly goals as an off track / on track report.

Goals live in weekly_goals.json (per team, per metric, direction + target), taken from the
OKR deck's "Health metrics" slide. This module only decides which goals are met and how
that reads in Cliq; it never hard-codes a number.

A goal's direction is one of:
  at_least  value must be >= target            (e.g. PRs merged per week)
  at_most   value must be <= target
  decrease  value must be below `previous_key`  (e.g. backlog fewer than a week ago)
  passing   value must be 1                    (e.g. the latest e2e run passed); the line links
            `url_key` and adds `detail_key`'s text
  keep_up   value must be >= the `against` figures added together (e.g. issues dev complete
            vs issues added and QA failed); below that the net is negative, which is a miss

`context_key` + `context_label` add a figure that is shown beside the goal but not judged
(e.g. PRs open now, beside PRs merged).

Every goal lands in exactly one group: off track, on track or no data. A goal whose figure is
unknown is NO_DATA, never a miss and never on track, so a failed fetch can neither raise a
false alarm nor pass as fine.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from qa_metrics import sum_optional

GOALS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weekly_goals.json")

AT_LEAST = "at_least"
AT_MOST = "at_most"
DECREASE = "decrease"
PASSING = "passing"
KEEP_UP = "keep_up"
DIRECTIONS = (AT_LEAST, AT_MOST, DECREASE, PASSING, KEEP_UP)

ICON_ON_TRACK = "✅"
ICON_OFF_TRACK = "⚠️"
ICON_NO_DATA = "➖"
SEPARATOR = " · "
OFF_TRACK_TITLE = "Off track"
ON_TRACK_TITLE = "On track"

Row = Dict[str, Any]
Goal = Dict[str, Any]
# What a keep_up goal is weighed against, as (label, figure), e.g. ("added", 80).
Against = List[Tuple[str, int]]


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
    is_overall: bool = False


def load_goals(path: str = GOALS_FILE) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as goals_file:
        return json.load(goals_file)


def _number(row: Row, key: Optional[str]) -> Optional[int]:
    value = row.get(key) if key else None
    return None if value is None or value == "" else int(value)


def _against(goal: Goal, row: Row) -> Optional[Against]:
    """The figures a keep_up goal has to keep up with; None when any of them is unknown."""
    parts = [
        (part["label"], sum_optional(_number(row, key) for key in part["keys"]))
        for part in goal.get("against", [])
    ]
    return None if any(figure is None for _, figure in parts) else parts


def _is_met(goal: Goal, value: int, row: Row) -> Optional[bool]:
    """Whether `value` meets the goal; None when a comparison figure is missing."""
    direction = goal["direction"]
    if direction == AT_LEAST:
        return value >= goal["target"]
    if direction == AT_MOST:
        return value <= goal["target"]
    if direction == DECREASE:
        previous = _number(row, goal.get("previous_key"))
        return None if previous is None else value < previous
    if direction == PASSING:
        return value == 1
    if direction == KEEP_UP:
        against = _against(goal, row)
        return None if against is None else value >= sum(figure for _, figure in against)
    raise ValueError("Unknown goal direction: {}".format(direction))


def _run_detail(goal: Goal, row: Row, met: bool) -> str:
    """e.g. "[E2E latest run failed](https://...) (2 of 7 nightly runs passed)"."""
    outcome = "{} latest run {}".format(goal["label"], "passed" if met else "failed")
    url = row.get(goal.get("url_key") or "")
    linked = "[{}]({})".format(outcome, url) if url else outcome
    detail = row.get(goal.get("detail_key") or "")
    return "{} ({})".format(linked, detail) if detail else linked


def _change_detail(goal: Goal, value: int, previous: int) -> str:
    """e.g. "Product backlog 1193, down from 1351"."""
    if value < previous:
        change = "down from {}".format(previous)
    elif value > previous:
        change = "up from {}".format(previous)
    else:
        change = "no change (goal: lower)"
    return "{} {}, {}".format(goal["label"], value, change)


def _net_detail(goal: Goal, value: int, against: Against) -> str:
    """e.g. "Roadmap progress: behind by 45 (85 issues dev complete vs 80 added and 50 QA failed)"."""
    net = value - sum(figure for _, figure in against)
    verdict = "level" if net == 0 else "{} by {}".format("ahead" if net > 0 else "behind", abs(net))
    versus = " and ".join("{} {}".format(figure, label) for label, figure in against)
    return "{}: {} ({} {} vs {})".format(goal["label"], verdict, value, goal["key_label"], versus)


def _target_detail(goal: Goal, value: int, row: Row) -> str:
    """e.g. "PRs merged 13 (goal 15), 12 open now"."""
    comparison = "goal {}" if goal["direction"] == AT_LEAST else "goal max {}"
    detail = "{} {} ({})".format(goal["label"], value, comparison.format(goal["target"]))
    context = _number(row, goal.get("context_key"))
    return detail if context is None else "{}, {} {}".format(detail, context, goal["context_label"])


def _detail(goal: Goal, value: int, row: Row, met: bool) -> str:
    """The numbers behind the verdict. Only called for a goal that could be judged, so they are all known."""
    direction = goal["direction"]
    if direction == PASSING:
        return _run_detail(goal, row, met)
    if direction == DECREASE:
        return _change_detail(goal, value, _number(row, goal["previous_key"]))
    if direction == KEEP_UP:
        return _net_detail(goal, value, _against(goal, row))
    return _target_detail(goal, value, row)


def evaluate_goal(team: str, goal: Goal, row: Optional[Row], is_overall: bool = False) -> GoalResult:
    row = row or {}
    value = _number(row, goal["key"])
    met = None if value is None else _is_met(goal, value, row)
    if met is None:
        return GoalResult(team, goal["label"], Status.NO_DATA, "{} no data".format(goal["label"]), is_overall)
    status = Status.ON_TRACK if met else Status.MISSED
    return GoalResult(team, goal["label"], status, _detail(goal, value, row, met), is_overall)


def _goal_keys(goal: Goal) -> List[str]:
    """Every report column the goal reads."""
    keys = [goal.get(name) for name in ("key", "previous_key", "context_key")]
    keys += [key for part in goal.get("against", []) for key in part["keys"]]
    return [key for key in keys if key]


def _overall_row(rows: List[Row], goals: List[Goal]) -> Row:
    """Sums every figure the overall goals use across all repos (unknown when no repo knows it)."""
    keys = {key for goal in goals for key in _goal_keys(goal)}
    return {key: sum_optional(_number(row, key) for row in rows) for key in keys}


def evaluate_goals(config: Dict[str, Any], rows: List[Row]) -> List[GoalResult]:
    """Every configured goal's result, teams in config order, the overall goals last."""
    # A repo whose fetch failed reports zeros, which would read as a week of no work (and as a
    # roadmap that kept up). Its goals are unknown instead, and so is any all-repo total.
    fetched = [row for row in rows if not row.get("error")]
    by_team = {row.get("display_name"): row for row in fetched}
    results = [
        evaluate_goal(team, goal, by_team.get(team))
        for team, goals in config["teams"].items()
        for goal in goals
    ]
    overall_goals = config.get("overall", [])
    overall_row = _overall_row(fetched, overall_goals) if len(fetched) == len(rows) else {}
    return results + [
        evaluate_goal(config["overall_team"], goal, overall_row, is_overall=True) for goal in overall_goals
    ]


def _bullet(name: str, details: List[str]) -> str:
    return "• *{}* — {}".format(name, SEPARATOR.join(details))


def _bullets(results: List[GoalResult]) -> List[str]:
    """One bullet per team with its goals side by side, then one bullet per overall goal."""
    teams: Dict[str, List[str]] = {}
    for result in results:
        if not result.is_overall:
            teams.setdefault(result.team, []).append(result.detail)
    overall = [_bullet(result.team, [result.detail]) for result in results if result.is_overall]
    return [_bullet(team, details) for team, details in teams.items()] + overall


def _section(icon: str, title: str, results: List[GoalResult], everything_is: str) -> List[str]:
    """A heading with its bullets; a sentence, not an empty heading, when nothing belongs here."""
    if not results:
        return ["*{}:* nothing. {}.".format(title, everything_is)]
    return ["{} *{}*".format(icon, title)] + _bullets(results)


def _no_data_line(results: List[GoalResult]) -> str:
    """e.g. "➖ *No data, not judged* — E2E: Mobile, Mac · Roadmap progress"."""
    teams_by_label: Dict[str, List[str]] = {}
    for result in results:
        teams_by_label.setdefault(result.label, []).extend([] if result.is_overall else [result.team])
    goals = [
        "{}: {}".format(label, ", ".join(teams)) if teams else label for label, teams in teams_by_label.items()
    ]
    return "{} *No data, not judged* — {}".format(ICON_NO_DATA, SEPARATOR.join(goals))


def _headline(off_track: int, on_track: int, unknown: int, window_days: int, date_label: str) -> str:
    when = "(last {} days, {})".format(window_days, date_label)
    if off_track + on_track == 0:
        return "{} *Weekly goals: no data* {}".format(ICON_NO_DATA, when)
    if off_track + unknown == 0:
        return "{} *Weekly goals: all {} on track* {}".format(ICON_ON_TRACK, on_track, when)
    counts = ["{} off track".format(off_track), "{} on track".format(on_track)]
    counts += ["{} no data".format(unknown)] if unknown else []
    icon = ICON_OFF_TRACK if off_track else ICON_NO_DATA
    return "{} *Weekly goals: {}* {}".format(icon, ", ".join(counts), when)


def _dashboard_link(dashboard_url: str) -> str:
    return "[Full dashboard →]({})".format(dashboard_url) if dashboard_url else ""


def format_goals_report(results: List[GoalResult], window_days: int, dashboard_url: str, date_label: str) -> str:
    """The Cliq message: a headline, the goals off track, the goals on track, then what could not be judged."""
    off_track = [result for result in results if result.status is Status.MISSED]
    on_track = [result for result in results if result.status is Status.ON_TRACK]
    unknown = [result for result in results if result.status is Status.NO_DATA]
    blocks = [[_headline(len(off_track), len(on_track), len(unknown), window_days, date_label)]]
    if off_track or on_track:
        every_goal = "Every goal with data is" if unknown else "Every goal is"
        blocks.append(_section(ICON_OFF_TRACK, OFF_TRACK_TITLE, off_track, every_goal + " on track"))
        blocks.append(_section(ICON_ON_TRACK, ON_TRACK_TITLE, on_track, every_goal + " off track"))
    footer = ([_no_data_line(unknown)] if unknown else []) + [link for link in [_dashboard_link(dashboard_url)] if link]
    return "\n\n".join("\n".join(block) for block in blocks + [footer] if block)
