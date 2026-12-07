"""Office manager: fills free developer slots with ready tickets.

Run by .github/workflows/office-manager.yml. It reads the open tickets, works out
which are ready (every ticket in their "Depends on:" line is closed), and starts the
office pipeline for as many as there are free slots, one ticket per area at a time.
No AI involved, so it costs nothing to run.

    python scripts/office_manager.py            # print the plan and start the tickets
    python scripts/office_manager.py --dry-run  # print the plan only

The logic lives in scripts/office/, one module per group. This file is the entry point: main(), the
`gh` calls and the functions built on them (kept here so tests that patch `gh` on this module still
work), and a re-export of every name that used to live here, so old imports keep working.
main()'s run is in office_manager_run.py, _report.py and _act.py, its one-line checks in _checks.py, and
the re-exported names in office_manager_names.py (#1772). They reach gh through this module.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)
import office_manager_checks  # noqa: E402  (--office-ticket, --budget-check, --quiet-check)
import office_manager_run  # noqa: E402  (the main run)
import platform_safety  # noqa: E402  (the platform-safety ceilings, which stay on under "no limits")
from office_manager_names import *  # noqa: E402, F403  (every name that moved to scripts/office/)
from office_manager_names import (  # noqa: E402
    BOT_AUTHORS,
    Ticket,
    budget_note,
    dev_slots,
    office_ticket_ok,
    person_lift,
    spend,
    ticket_from_gh,
)


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def gh_json(*args: str):
    return json.loads(gh(*args) or "null")


def lock_office_ticket(repo: str, t: Ticket, owner: str, **flags: bool) -> bool:
    """Lock a ticket the office filed before it is built, then check it again. A ticket is built from
    its comments too, so after the lock only collaborators and the office can add to it; looking again
    catches a comment or edit that landed after the first check. False means don't start it. A failed
    lock raises CalledProcessError, which the caller handles like any failed start."""
    if t.author not in BOT_AUTHORS:
        return True
    gh("api", "-X", "PUT", f"repos/{repo}/issues/{t.number}/lock", "--silent")
    if t.queued_by_owner:
        return True  # Dilshan queued it himself
    t.commenters, t.touched = issue_commenters(repo, t.number), issue_touched(repo, t.number)
    return office_ticket_ok(t, owner, **flags)


def issue_commenters(repo: str, number: int) -> set[str]:
    """Who commented on an issue. When the lookup fails, an unknown commenter, so the idea waits."""
    try:
        return set(gh("api", "--paginate", f"repos/{repo}/issues/{number}/comments", "--jq", ".[].user.login").split())
    except subprocess.CalledProcessError as err:
        print(f"Could not read the comments on #{number}: {err.stderr.strip()}", file=sys.stderr)
        return {"(unknown)"}


def issue_touched(repo: str, number: int) -> bool:
    """Whether an issue was retitled or its text edited. When the lookup fails, yes, so the idea waits.
    Any edit counts, the office's own too, so nothing in the office may edit an idea it wants built."""
    owner, name = repo.split("/")
    try:
        renamed = gh("api", "--paginate", f"repos/{repo}/issues/{number}/timeline",
                     "--jq", '.[] | select(.event == "renamed") | .event').split()
        edited = gh("api", "graphql", "-F", f"n={number}", "-f", f"owner={owner}", "-f", f"name={name}", "-f",
                    "query=query($owner: String!, $name: String!, $n: Int!) "
                    "{ repository(owner: $owner, name: $name) { issue(number: $n) { lastEditedAt } } }",
                    "--jq", '.data.repository.issue.lastEditedAt // ""').strip()
    except subprocess.CalledProcessError as err:
        print(f"Could not check #{number} for edits: {err.stderr.strip()}", file=sys.stderr)
        return True
    return bool(renamed or edited)


def issue_events(repo: str, number: int) -> list[dict]:
    """An issue's events, or none when the lookup fails, so one API hiccup only means
    "not queued" / "still paused" for that ticket instead of stopping the whole run."""
    try:
        pages = gh_json("api", "--paginate", "--slurp", f"repos/{repo}/issues/{number}/events")
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the events of #{number}: {err}", file=sys.stderr)
        return []
    return [e for page in pages or [] for e in page]


def last_person_lift(repo: str, open_issues: list[Ticket], owner: str, since: datetime) -> datetime | None:
    """When a person last lifted a pause, from the tickets changed since then. The ticket that held the pause is often
    closed by now, so closed ones are read too. A failed read finds nothing, so the circuit breaker stays as it was."""
    try:
        closed = [ticket_from_gh(i) for i in gh_json("issue", "list", "-R", repo, "--state", "closed", "--limit", "100",
                                                     "--json", "number,labels,updatedAt") or []]
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the closed tickets: {err}", file=sys.stderr)
        closed = []
    changed = [t for t in [*open_issues, *closed] if t.updated_at is not None and t.updated_at >= since]
    return max(filter(None, (person_lift(t, issue_events(repo, t.number), owner) for t in changed)), default=None)


def run_jobs(repo: str, run_id: int) -> list[dict]:
    """A run's jobs, or none when the lookup fails, so the run still counts as waiting for a runner."""
    try:
        return (gh_json("api", f"repos/{repo}/actions/runs/{run_id}/jobs") or {}).get("jobs") or []
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the jobs of run {run_id}: {err}", file=sys.stderr)
        return []


def read_budget(repo: str, now: datetime, budget_5h: float, budget_week: float,
                stop_at: float) -> tuple[str, float, float]:
    """The budget note (why to stop, or ""), and the spend in the last 5 hours and 7 days."""
    # Claude plan usage can't be read from GitHub, so add up each role run's cost estimate.
    try:
        pages = gh_json("api", "--paginate", "--slurp", f"repos/{repo}/actions/artifacts?per_page=100")
        artifacts = [a for page in pages or [] for a in page.get("artifacts", [])]
    except (subprocess.CalledProcessError, ValueError) as err:
        # Without the spend the budget can't be checked, so start nothing; the next scheduled run retries.
        print(f"Could not read run costs: {err}", file=sys.stderr)
        if budget_5h or budget_week:
            return "Paused this run: Claude spend is unknown (could not read run costs).", 0.0, 0.0
        artifacts = []
    spent_5h, spent_week = spend(artifacts, now, timedelta(hours=5)), spend(artifacts, now, timedelta(days=7))
    return budget_note(spent_5h, spent_week, budget_5h, budget_week, stop_at), spent_5h, spent_week


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    parser.add_argument("--quiet-check", action="store_true",
                        help="only print the quiet-hours note (empty outside quiet hours)")
    parser.add_argument("--budget-check", action="store_true",
                        help="only print the budget note (empty while Claude spend is under the budget)")
    parser.add_argument("--office-ticket", type=int, metavar="N",
                        help="exit 0 if the office may build its own ticket N without office-queue, else 1")
    args = parser.parse_args()
    om = sys.modules[__name__]  # the moved code calls gh and the issue readers through here, so patches reach it
    if args.office_ticket:
        return office_manager_checks.office_ticket(om, args.office_ticket)
    if args.budget_check:
        return office_manager_checks.budget_check(om)
    if args.quiet_check:
        return office_manager_checks.quiet_check(om)

    repo = os.environ["GITHUB_REPOSITORY"]
    owner = office_bots.owner(repo)
    env = os.environ.get
    slots = dev_slots(env("OFFICE_SLOTS"))
    max_open = int(env("OFFICE_MAX_OPEN") or 16)
    max_open_prs = int(env("OFFICE_MAX_OPEN_PRS") or 6)
    # Platform safety (Dilshan, 28 Oct): the open-PR total never goes above the ceiling, even when set to 0 (off).
    max_total_prs = platform_safety.capped(int(env("OFFICE_MAX_TOTAL_PRS") or 12), platform_safety.limit("open_prs"))
    max_merged_24h = platform_safety.limit("merged_per_day")  # 0 on our own server: no cap
    return office_manager_run.run(om, repo, owner, args.dry_run, slots, max_open, max_open_prs,
                                  max_total_prs, max_merged_24h)


if __name__ == "__main__":
    sys.exit(main())
