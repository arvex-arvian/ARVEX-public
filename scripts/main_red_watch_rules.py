"""The rules of the main red watch (#2278): which checks are red or green, and what to file, comment or close.

Pure functions on run data, so tests feed recorded runs. scripts/main_red_watch.py reads the runs and tickets with
`gh` and carries out the plan. A check is a workflow and a job name without its matrix part ("CI / test").
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

RED = ("failure", "timed_out")
PR_LIMIT = 3  # the same check red on this many open PRs files the ticket too
PR_WINDOW = timedelta(hours=24)
TITLE = "Bug: main is red: "
MARK = re.compile(r"<!-- main-red-watch source=(\w+) run=(\d+) -->")
STILL = "<!-- main-red-watch still-red -->"
LINE_CAP = 200
PR_LINE = "not copied from PR logs, open the run"
# CI's run on main is its scheduled full suite (#2372), whose red scripts/office-pc/nightly_guard.py files and pushes:
# here it only closes a ticket and lets PR reds count, and its red is neither filed nor read as green.
GREENS_ONLY = frozenset({"CI"})

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ?")
# The most useful line first: a failed test id, a Bandit finding, a ruff finding, a pip-audit total, then an error.
_PATTERNS = (re.compile(r"^(FAILED|ERROR) \S+::\S+"), re.compile(r">> Issue: \[B\d+"),
             re.compile(r"^\S+\.py:\d+:\d+: [A-Z]+\d+ "), re.compile(r"Found \d+ known vulnerabilit"),
             re.compile(r"^##\[error\](?!Process completed with exit code)"))


def check_of(workflow: str, job: str) -> str:
    """'CI', 'test (ubuntu-latest, 3.12, 1/2)' -> 'CI / test': one ticket for all of a job's matrix parts."""
    return f"{workflow} / {job.split(' (', 1)[0].strip()}"


def finished(run: dict) -> bool:
    """A run that ran to the end: a cancelled or skipped run says nothing about the check."""
    return run.get("status") == "completed" and run.get("conclusion") not in ("cancelled", "skipped", "", None)


def states(workflow: str, run: dict) -> dict[str, str]:
    """{check: 'red'|'green'} from one finished run and its jobs. A check whose jobs were skipped is left out."""
    out: dict[str, str] = {}
    for job in run.get("jobs") or []:
        key, conclusion = check_of(workflow, job.get("name", "")), job.get("conclusion")
        if conclusion in RED:
            out[key] = "red"
        elif conclusion == "success" and out.get(key) != "red":
            out[key] = "green"
    return out


def pr_reds(workflow: str, runs: list[dict]) -> dict[str, list[tuple[int, dict]]]:
    """{check: [(pr, run), ...]} from each open PR's newest finished run in the window, the newest run first."""
    found: dict[str, list[tuple[int, dict]]] = {}
    for run in sorted(runs, key=lambda r: r.get("createdAt", ""), reverse=True):
        for key, state in states(workflow, run).items():
            if state == "red":
                found.setdefault(key, []).append((run["pr"], run))
    return found


def failing_line(log: str | None, check: str) -> str:
    """The first useful failing line of the check's jobs in a `gh run view --log-failed` text, or 'unknown'."""
    if not log:
        return "unknown"
    job = check.split(" / ", 1)[1]
    lines = []
    for raw in log.splitlines():
        name, tab, text = raw.partition("\t")
        if not tab or check_of("", name) != f" / {job}":
            continue
        step, tab, rest = text.partition("\t")  # GitHub puts the step name next; Gitea's stand-in does not
        if tab and not _STAMP.match(step):
            text = rest
        lines.append(_STAMP.sub("", _ANSI.sub("", text)).strip())
    for pattern in _PATTERNS:
        for n, text in enumerate(lines):
            if pattern.search(text):
                where = next((t for t in lines[n + 1:n + 4] if t.startswith("Location:")), "")
                return clean(f"{text} ({where})" if where else text)
    return "unknown"


def clean(text: str) -> str:
    """One short line safe inside a code span: no backticks, no control characters."""
    text = "".join(c for c in text if c.isprintable()).replace("`", "'")
    return text if len(text) <= LINE_CAP else text[:LINE_CAP - 1] + "…"


def ticket_body(check: str, source: str, run: dict, line: str, prs: list[int]) -> str:
    where = "main" if source == "main" else f"{len(prs)} open PRs in 24 h: " + ", ".join(f"#{n}" for n in prs)
    return "\n".join([
        "### main red watch", "",
        f"**{check}** is red on {where}. The office may be waiting on it, so fix this first.", "",
        f"- Run: {run.get('url', '')}",
        f"- Failing line: `{line}`", "",
        "Done when the check passes on main again: this ticket then closes itself.", "",
        "Size: S. Owner role: bug-fix-engineer.", "area: **office**", "**Depends on:** none", "",
        f"<!-- main-red-watch source={source} run={run.get('databaseId', 0)} -->"])


def plan(main: dict[str, dict | None], prs: dict[str, list[dict]], tickets: list[dict],
         line_for: Callable[[dict, str], str]) -> list[dict]:
    """What to do this round. main: each workflow's newest finished run on main (with jobs); prs: each workflow's
    open PRs' newest finished failing runs (each with "pr" and jobs); tickets: the watch's open tickets."""
    reds: dict[str, tuple[str, dict, list[int]]] = {}
    greens: set[str] = set()
    for workflow, run in main.items():
        for key, state in states(workflow, run or {}).items():
            if state == "red" and workflow in GREENS_ONLY:
                continue  # nightly_guard.py files it: a second ticket here would push twice
            if state == "red":
                reds[key] = ("main", run, [])
            else:
                greens.add(key)
    all_green = {w for w, run in main.items() if run and run.get("conclusion") == "success"}
    pr_count: dict[str, int] = {}
    for workflow, runs in prs.items():
        for key, found in pr_reds(workflow, runs).items():
            numbers = sorted({n for n, _ in found})
            pr_count[key] = len(numbers)
            # A PR's run uses the PR's own workflow file, so its job names are the PR's text: only a check that
            # main's own run has counts, and nothing from a PR's log goes into the ticket.
            if len(numbers) >= PR_LIMIT and key in greens:
                reds[key] = ("prs", found[0][1], numbers)

    actions: list[dict] = []
    open_by_check = {t["title"][len(TITLE):]: t for t in tickets}
    for key, (source, run, numbers) in sorted(reds.items()):
        ticket = open_by_check.get(key)
        if ticket is None:
            line = line_for(run, key) if source == "main" else PR_LINE
            body = ticket_body(key, source, run, line, numbers)
            actions.append({"do": "create", "check": key, "title": TITLE + key, "body": body})
            continue
        mark = MARK.search(ticket.get("body") or "")
        said = any(STILL in (c.get("body") or "") for c in ticket.get("comments") or [])
        if not said and (not mark or mark.group(2) != str(run.get("databaseId"))):
            actions.append({"do": "comment", "number": ticket["number"], "body":
                            f"### main red watch\n\nStill red after a later run: {run.get('url', '')}\n\n{STILL}"})
    for key, ticket in sorted(open_by_check.items()):
        if key in reds:
            continue
        mark = MARK.search(ticket.get("body") or "")
        green_on_main = key in greens or key.split(" / ", 1)[0] in all_green
        quiet_prs = mark is not None and mark.group(1) == "prs" and pr_count.get(key, 0) < PR_LIMIT
        if green_on_main or quiet_prs:
            actions.append({"do": "close", "number": ticket["number"], "body":
                            f"### main red watch\n\n**{key}** passes again, so this closes by itself."})
    return actions


def in_window(created: str, now: datetime) -> bool:
    return now - datetime.fromisoformat(created.replace("Z", "+00:00")) <= PR_WINDOW
