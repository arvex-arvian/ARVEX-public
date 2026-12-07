"""The office manager's one-line checks (--office-ticket, --budget-check, --quiet-check), moved out of
scripts/office_manager.py (#1772). `om` is the office_manager module, so tests that patch its `gh`, its
`datetime` or its issue readers still reach this code."""

from __future__ import annotations

import os
import sys
from datetime import timezone
from types import ModuleType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)
from office.eligibility import office_ticket_ok  # noqa: E402
from office.model import QUIET_OFF, ticket_from_gh  # noqa: E402
from office.quiet import quiet_hours  # noqa: E402


def office_ticket(om: ModuleType, number: int) -> int:
    """Exit 0 if the office may build its own ticket without office-queue, else 1."""
    repo = os.environ["GITHUB_REPOSITORY"]
    env = os.environ.get
    item = om.gh_json("issue", "view", str(number), "-R", repo,
                      "--json", "number,title,body,author,labels")
    t = ticket_from_gh(item)
    t.commenters = om.issue_commenters(repo, t.number)
    t.touched = om.issue_touched(repo, t.number)
    ok = office_ticket_ok(t, office_bots.owner(repo),
                          build_ideas=(env("OFFICE_BUILD_IDEAS") or "true").lower() == "true",
                          build_role_tickets=(env("OFFICE_BUILD_ROLE_TICKETS") or "false").lower() == "true",
                          build_role_bugs=(env("OFFICE_BUILD_ROLE_BUGS") or "true").lower() == "true")
    print(f"#{t.number} {'can' if ok else 'cannot'} be built without office-queue.")
    return 0 if ok else 1


def budget_check(om: ModuleType) -> int:
    """Print the budget note (empty while Claude spend is under the budget)."""
    env = os.environ.get
    note, _, _ = om.read_budget(os.environ["GITHUB_REPOSITORY"], om.datetime.now(timezone.utc),
                                float(env("OFFICE_BUDGET_5H_USD") or 0), float(env("OFFICE_BUDGET_WEEK_USD") or 0),
                                float(env("OFFICE_BUDGET_STOP") or 0.85))
    print(note)
    return 0


def quiet_check(om: ModuleType) -> int:
    """Print the quiet-hours note (empty outside quiet hours)."""
    repo = os.environ["GITHUB_REPOSITORY"]
    found = om.gh_json("issue", "list", "-R", repo, "--state", "open", "--label", QUIET_OFF,
                       "--json", "author,createdAt") or []
    overrides = [ticket_from_gh({"number": 0, **i}).created_at for i in found
                 if (i.get("author") or {}).get("login") == office_bots.owner(repo)]
    print(quiet_hours(os.environ.get("OFFICE_QUIET_HOURS") or "", om.datetime.now(timezone.utc), overrides))
    return 0
