"""Office runs: the circuit breaker, runs waiting for a runner, and runs no runner can take."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from datetime import datetime

from .model import DEFAULT_MAX_WAITING_RUNS, FAILED_RESULTS, SELF_HOSTED_RUNNER_LABELS


def last_failure(runs: list[dict]) -> datetime | None:
    """When the newest failed office run ended, from `gh run list` JSON."""
    ended = [r["updatedAt"] for r in runs if r["status"] == "completed" and r.get("conclusion") in FAILED_RESULTS]
    return datetime.fromisoformat(max(ended).replace("Z", "+00:00")) if ended else None


def breaker_tripped(results: Sequence[str]) -> bool:
    """True when 3 of the latest 4 finished office runs failed (newest first)."""
    return sum(1 for r in results[:4] if r in FAILED_RESULTS) >= 3


def run_ended(run: dict) -> datetime:
    return datetime.fromisoformat(run["updatedAt"].replace("Z", "+00:00"))


def breaker_window(runs: list[dict]) -> datetime:
    """When the oldest of the latest 4 finished office runs ended: the runs the circuit breaker is looking at."""
    return min(run_ended(r) for r in [r for r in runs
                                      if r["status"] == "completed" and r.get("conclusion") != "skipped"][:4])


def runs_after(runs: list[dict], when: datetime) -> list[dict]:
    """The runs still going, or that ended after when."""
    return [r for r in runs if r["status"] != "completed" or run_ended(r) > when]


def read_runs(runs: list[dict], today: str) -> tuple[set[int], int, list[str]]:
    """From `gh run list` JSON for office.yml: tickets with a live run, runs started
    today, and the conclusions of finished runs, newest first."""
    running: set[int] = set()
    for r in runs:
        match = re.search(r"#(\d+)", r.get("displayTitle", ""))
        if match and r["status"] in ("queued", "in_progress", "waiting", "pending", "requested"):
            running.add(int(match.group(1)))
    # Every issue label starts office.yml; runs where nothing ran end as "skipped" and cost nothing.
    runs_today = sum(1 for r in runs if r["createdAt"].startswith(today) and r.get("conclusion") != "skipped")
    results = [r["conclusion"] for r in runs if r["status"] == "completed" and r.get("conclusion") != "skipped"]
    return running, runs_today, results


def waiting_runs(runs: list[dict], skip: Collection[int] = ()) -> list[str]:
    """Titles of office runs no runner has picked up yet (#1153), oldest first. Only `queued` counts:
    a `waiting` run is held by its concurrency group (every label event on a ticket being built starts
    one, behind the build) or an approval, and a `pending` one by another run, not by runner capacity.
    skip holds the run ids no runner can ever take (stranded_runs), so they can't stop new tickets.
    The voice answer in arvex/skills/office_status.py counts the same status."""
    queued = [r for r in runs if r.get("status") == "queued" and r.get("databaseId") not in skip]
    return [r.get("displayTitle", "") for r in sorted(queued, key=lambda r: r.get("createdAt", ""))]


def waiting_limit(raw: str | None) -> int:
    """How many office runs may wait for a runner before new tickets hold, from OFFICE_MAX_WAITING_RUNS:
    empty or a typo is 25, 0 (or less) is no limit."""
    try:
        return int(raw) if raw and raw.strip() else DEFAULT_MAX_WAITING_RUNS
    except ValueError:  # a typo in the repo variable must not stop every ticket start
        return DEFAULT_MAX_WAITING_RUNS


def runner_labels(raw: str | None, self_hosted: bool) -> set[str]:
    """The labels our runners have, from OFFICE_RUNNER_LABELS (comma separated). The bot can't read the runner list:
    the runners are server-wide, and that list needs a site admin. Unset on our own server it is what
    scripts/gitea/join-runner.ps1 gives a runner; unset on GitHub it is empty, as hosted runners take any label."""
    labels = {label.strip() for label in (raw or "").split(",") if label.strip()}
    return labels or (set(SELF_HOSTED_RUNNER_LABELS) if self_hosted else set())


def missing_labels(jobs: list[dict], labels: set[str]) -> set[str]:
    """The labels that strand a queued run, or none when a runner could take one of its queued jobs. A run with no
    queued job on the list (or a job with no labels) counts as takeable: when in doubt, the run still holds the
    queue, as before."""
    missing = [set(j.get("labels") or []) - labels for j in jobs if j.get("status") == "queued"]
    return set().union(*missing) if missing and all(missing) else set()


def stranded_runs(runs: list[dict], labels: set[str],
                  jobs_of: Callable[[int], list[dict]]) -> dict[int, tuple[str, set[str]]]:
    """Queued runs no runner can take (#1354), by run id, with their title and the labels nobody has. Such a run
    waits forever, so it says nothing about how busy the runners are. No labels means nothing can be judged."""
    found: dict[int, tuple[str, set[str]]] = {}
    for r in runs:
        run_id = r.get("databaseId")
        if labels and run_id is not None and r.get("status") == "queued":
            missing = missing_labels(jobs_of(run_id), labels)
            if missing:
                found[run_id] = (r.get("displayTitle", ""), missing)
    return found


def stranded_note(stranded: dict[int, tuple[str, set[str]]]) -> str:
    """The run log's line on the runs left out of the runner check, or "" when there are none."""
    if not stranded:
        return ""
    names = ", ".join(f"{title or f'run {run_id}'} ({', '.join(sorted(missing))})"
                      for run_id, (title, missing) in sorted(stranded.items()))
    count = len(stranded)
    return (f"Skipped {count} office {'run' if count == 1 else 'runs'} no runner can take: {names}. "
            "New tickets still start; cancel these, or add a runner with that label and list it in "
            "OFFICE_RUNNER_LABELS.")
