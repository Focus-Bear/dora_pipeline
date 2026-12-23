"""
End-to-end test results per repo, read from each repo's GitHub Actions runs.

Every repo runs its e2e suite differently, so each REPOS entry (repo_summary.py) has an
`e2e` source naming the workflow, branch and trigger whose runs count, and the jobs (job
names match by prefix) that are the suite, optionally narrowed to one step of the job:

  Web Dashboard  Playwright against staging after every staging deploy (e2e.yaml)
  Mobile         nightly full Appium suites, iOS and Android (mobile-e2e.yml)
  Mac            nightly XCUITest Regression plan on main-human-verified (ui-tests.yml)
  Windows        nightly full UI suite, one step of the build job (build.yml)
  Backend        has no e2e workflow; the production deploy's smoke job stands in for it
                 (migrations, Postgres integration specs, boot + smoke requests)

A run passed when every suite job (or step) that ran succeeded, and failed when any failed
or timed out. A run whose suite was cancelled or skipped (superseded by a newer run, runner
offline, nothing to test) is left out, so it counts neither way.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import github_api
from qa_metrics import parse_iso

RUNS_PAGE_SIZE = 100
JOBS_PAGE_SIZE = 100
RUN_STATUS_COMPLETED = "completed"
CONCLUSION_SUCCESS = "success"
FAILED_CONCLUSIONS = {"failure", "timed_out"}
GITHUB_DATE_FORMAT = "%Y-%m-%d"

log = logging.getLogger("e2e_results")

Suite = Dict[str, Any]


@dataclass(frozen=True)
class E2eRun:
    started_at: datetime
    passed: bool
    url: str
    failed_jobs: Tuple[str, ...] = ()


def _suite_conclusions(jobs: List[Dict[str, Any]], suite: Suite) -> List[Tuple[str, Optional[str]]]:
    """(job name, conclusion) for every suite job; the named step's conclusion when the suite is a step."""
    step_prefix = suite.get("step")
    conclusions = []
    for job in jobs:
        if not any(job.get("name", "").startswith(prefix) for prefix in suite["jobs"]):
            continue
        if not step_prefix:
            conclusions.append((job["name"], job.get("conclusion")))
            continue
        steps = [step for step in job.get("steps") or [] if step.get("name", "").startswith(step_prefix)]
        conclusions.extend((job["name"], step.get("conclusion")) for step in steps)
    return conclusions


def run_result(run: Dict[str, Any], jobs: List[Dict[str, Any]], suite: Suite) -> Optional[E2eRun]:
    """The run's e2e result, or None when its suite did not run to a pass or a fail."""
    counted = [
        (name, conclusion)
        for name, conclusion in _suite_conclusions(jobs, suite)
        if conclusion == CONCLUSION_SUCCESS or conclusion in FAILED_CONCLUSIONS
    ]
    started_at = parse_iso(run.get("run_started_at") or run.get("created_at"))
    if not counted or started_at is None:
        return None
    failed = tuple(name for name, conclusion in counted if conclusion in FAILED_CONCLUSIONS)
    return E2eRun(started_at, not failed, run.get("html_url", ""), failed)


def _fetch_runs(repo_name: str, suite: Suite, since: datetime) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {
        "branch": suite["branch"],
        "event": suite["event"],
        "status": RUN_STATUS_COMPLETED,
        "created": ">=" + since.strftime(GITHUB_DATE_FORMAT),
        "per_page": RUNS_PAGE_SIZE,
    }
    runs: List[Dict[str, Any]] = []
    page = 1
    while True:
        response = github_api.rest_get(
            f"/repos/{repo_name}/actions/workflows/{suite['workflow']}/runs", {**params, "page": page}
        )
        if response.status_code != 200:
            raise github_api.GitHubError(f"workflow runs HTTP {response.status_code}")
        batch = response.json().get("workflow_runs") or []
        runs.extend(batch)
        if len(batch) < RUNS_PAGE_SIZE:
            return runs
        page += 1


def _fetch_jobs(repo_name: str, run_id: int) -> List[Dict[str, Any]]:
    response = github_api.rest_get(
        f"/repos/{repo_name}/actions/runs/{run_id}/jobs", {"filter": "latest", "per_page": JOBS_PAGE_SIZE}
    )
    if response.status_code != 200:
        raise github_api.GitHubError(f"jobs of run {run_id} HTTP {response.status_code}")
    return response.json().get("jobs") or []


def fetch_e2e_runs(repo_name: str, suite: Optional[Suite], since: datetime) -> Optional[List[E2eRun]]:
    """The suite's results since `since`, newest first; None when the repo has no suite or the fetch failed."""
    if not suite:
        return None
    try:
        runs = _fetch_runs(repo_name, suite, since)
        results = [run_result(run, _fetch_jobs(repo_name, run["id"]), suite) for run in runs]
    except (github_api.GitHubError, OSError) as err:
        log.warning("E2E results for %s unavailable: %s", repo_name, err)
        return None
    known = [result for result in results if result is not None and result.started_at >= since]
    return sorted(known, key=lambda result: result.started_at, reverse=True)


def _describe(runs: List[E2eRun], suite: Suite) -> str:
    """e.g. "android-e2e · 3 of 7 nightly runs passed"."""
    passed = sum(1 for run in runs if run.passed)
    tally = "{} of {} {} runs passed".format(passed, len(runs), suite["label"])
    return " · ".join(list(runs[0].failed_jobs) + [tally]) if len(suite["jobs"]) > 1 else tally


def e2e_row(runs: Optional[List[E2eRun]], suite: Optional[Suite], since: datetime) -> Dict[str, Any]:
    """The report columns for the runs started since `since` (all unknown when there are none)."""
    in_window = [run for run in runs or [] if run.started_at >= since]
    if not suite or not in_window:
        return {"e2e_runs": None, "e2e_passed": None, "e2e_latest_passed": None, "e2e_latest_url": None, "e2e_detail": None}
    latest = in_window[0]
    return {
        "e2e_runs": len(in_window),
        "e2e_passed": sum(1 for run in in_window if run.passed),
        "e2e_latest_passed": int(latest.passed),
        "e2e_latest_url": latest.url,
        "e2e_detail": _describe(in_window, suite),
    }
