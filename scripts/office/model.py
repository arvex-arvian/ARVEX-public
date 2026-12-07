"""Tickets and plans: the labels and settings the manager works with, and the two records it passes around."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import office_bots  # (who the office is, on GitHub and on Gitea)

IN_PROGRESS = "in-progress"
FABLE_OVERFLOW = "fable-overflow"  # a ticket started in a boost slot (#1169); the developer job may run on Fable
IN_REVIEW = "in-review"
FAILED = "office-failed"
RETRIED = "office-retried"
NEEDS_INFO = "needs-info"
QUEUE = "office-queue"
PAUSED = "office-paused"
# How an office run ends when the circuit breaker should count it.
FAILED_RESULTS = ("failure", "timed_out", "startup_failure")
# New tickets hold once this many office runs wait for a runner (OFFICE_MAX_WAITING_RUNS, #1383).
DEFAULT_MAX_WAITING_RUNS = 25
# Labels on a PR that mean a developer has to work on it before it can merge.
DEV_PR_LABELS = {"changes-requested", "merge-conflict"}
PRIORITY = "priority: high"
# Each developer slot has a name, shown on tickets as a "dev: <name>" label and on the board.
DEV_PREFIX = "dev: "
DEVELOPERS = ("Ava", "Ben", "Cleo", "Dan", "Eve", "Finn", "Gia", "Hugo", "Iris", "Jay", "Kai", "Lena")
QUIET_OFF = "office-quiet-off"  # on an issue Dilshan opened today: work through today's quiet hours
# On any open issue: run small to save weekly usage (SMALL_SLOTS developers, one of them for bugs).
SMALL = "office-small"
SMALL_SLOTS = 2
# OFFICE_SLOTS 0 means no fixed number of developers: every ready ticket can start (Dilshan, 27 Oct).
# The budget, the daily cap and the merge-first caps still apply.
NO_FIXED_SLOTS = 1000
# The labels a runner gets from scripts/gitea/join-runner.ps1. Linux only: there is no macOS runner on our server.
SELF_HOSTED_RUNNER_LABELS = ("ubuntu-latest", "ubuntu-24.04", "ubuntu-22.04")
USAGE_BOOST_SLOTS = 2  # extra developer slots while the office is more than 3% under the week usage line (#1169)
IDEA = "idea"
# Bug tickets go to the bug-fix engineer, who has OFFICE_BUG_SLOTS of the developer slots.
_BUG_TITLE = re.compile(r"^(bug|idea:\s*fix)\b", re.IGNORECASE)
# Tickets the office files itself and may build without Dilshan: the ideas run's ideas, and the bugs
# and features the roles spot. Each needs its label and the matching title prefix.
OFFICE_KINDS = {IDEA: "Idea: ", "bug": "Bug: ", "feature": "Feature: "}
ROLE_KINDS = {"bug", "feature"}  # filed by roles that read outside text, so they get extra checks
# Office tickets that touch any of these are never built on their own: the office may not change its own
# workflows, secrets, the network or server binding, the microphone and recordings, or what ARVEX can
# run (its tools). Dilshan can still queue one by hand.
_RISKY = re.compile(r"\.github|workflow|secret|token|api[ _-]?key|password|credential|\.env\b|shell|subprocess|"
                    r"os\.system|exec\(|eval\(|webhook|curl |wget |network|0\.0\.0\.0|127\.0\.0\.1|\bbind|"
                    r"arvex/server|\bport\b|microphone|\bmic\b|record|transcript|\btools?\b|"
                    r"run (any|arbitrary) command|\blan\b|https?://|\burl\b|requests|pip |dependenc",
                    re.IGNORECASE)
OFFICE_OPS = "office-ops"  # the COO's own issue, never an idea
# Issues the office files itself (the ideas run) are authored by the workflow bot.
BOT_AUTHORS = office_bots.logins()
# Tickets with any of these labels are never started by the manager.
HOLD_LABELS = {IN_PROGRESS, IN_REVIEW, NEEDS_INFO, "blocked", "epic", "wontfix", "office", "kit-built"}

# Only the ticket's own dependency lines count: "**Depends on:** #46, #47" and the
# "Starts after ... (#15 and #16)." sentence, never "#N" elsewhere (like the epic).
_DEPENDS = re.compile(r"^\W*Depends on\b[:*\s]*(.*)$|\bStarts after\b([^.\n]*)", re.IGNORECASE | re.MULTILINE)
_ISSUE_REF = re.compile(r"#(\d+)")
_AREA = re.compile(r"area:\s*\*\*(.+?)\*\*", re.IGNORECASE)
_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", re.IGNORECASE)

# Main features and hard work run on the strong model (#1217): the manager adds this label to [P1] tickets,
# feature epics and HQ tickets, and anyone can add it by hand. .github/actions/role/office_model.py reads it.
OPUS = "opus"
_OPUS_TITLE = re.compile(r"^\s*(?:\[P1\]|epic\b|(?:\[P\d\]\s*)?HQ\b)", re.IGNORECASE)
OPUS_SWEEP = 20  # labels added per run, so a first run can't hold the manager up

# Growth hand-over (#1197): once a developer built an Earning ticket's kit, a growth role drafts the listing, copy,
# SEO or proposal. The manager adds the "role: <name>" label with the queue bot's token; role-labels.yml accepts it
# from the bot only for these roles and only on issues in OFFICE_MILESTONES. Dilshan still presses Publish.
GROWTH_ROLES = ("head-of-growth", "marketing-manager", "content-creator", "copywriter", "seo-listing-specialist",
                "sales-proposal-writer", "customer-success", "finance-pricing-analyst")
GROWTH_LABELS = {f"role: {r}" for r in GROWTH_ROLES} | {f"role:{r}" for r in GROWTH_ROLES}
KIT_BUILT = "kit-built"
EARNING = "earning"  # the label on earning products; the Earning milestone also holds HQ and office tickets
GROWTH_RECENT = timedelta(days=14)  # closed Earning tickets this recent still get their hand-over
# First match wins, on the title first and then the body.
_GROWTH_RULES = (
    (re.compile(r"\b(listings?|gigs?|products?|shops?)\b", re.IGNORECASE), "seo-listing-specialist"),
    (re.compile(r"\b(outreach|proposals?|upwork|freelancer)\b", re.IGNORECASE), "sales-proposal-writer"),
    (re.compile(r"\b(videos?|shorts|youtube)\b", re.IGNORECASE), "content-creator"),
    (re.compile(r"\bpric(ing|es?)\b", re.IGNORECASE), "finance-pricing-analyst"),
)


@dataclass
class Ticket:
    number: int
    title: str
    body: str
    author: str
    labels: set[str] = field(default_factory=set)
    milestone: str = ""
    updated_at: datetime | None = None
    created_at: datetime | None = None
    # A ticket someone else wrote (an idea the office filed) is built only once
    # Dilshan himself adds office-queue to it.
    queued_by_owner: bool = False
    # Who commented, read only for the office's own ideas: a stranger's comment would steer the build.
    commenters: set[str] = field(default_factory=set)
    # Retitled or edited since it was filed (read only for the office's own ideas).
    touched: bool = False
    # Set only on a closed ticket (the growth hand-over reads recently closed Earning tickets).
    closed_at: datetime | None = None

    @property
    def depends_on(self) -> set[int]:
        refs: set[int] = set()
        for depends, starts_after in _DEPENDS.findall(self.body):
            refs.update(int(n) for n in _ISSUE_REF.findall(depends + starts_after))
        refs.discard(self.number)
        return refs

    @property
    def area(self) -> str:
        match = _AREA.search(self.body)
        return (match.group(1) if match else self.milestone or "general").strip().lower()

    @property
    def lock(self) -> str:
        """What two tickets mustn't build at the same time: the area the ticket names. A ticket
        that names none locks only itself, so tickets without an area line don't all queue
        behind one another under their milestone's name."""
        match = _AREA.search(self.body)
        return match.group(1).strip().lower() if match else f"#{self.number}"


@dataclass
class Plan:
    start: list[Ticket]
    retry: set[int]
    stuck: list[Ticket]
    free_slots: int
    notes: list[str]
    ready: int = 0  # tickets that could start now, slots allowing
    paused: bool = False  # nothing starts on purpose: a pause, the breaker, quiet hours or the budget
    merge_first: bool = False  # the merge-first cap holds new tickets back
    overflow: set[int] = field(default_factory=set)  # starts in the boost slots: Fable may build them (#1169)
    building: int = 0  # tickets in progress with no PR yet: the ones holding a developer slot
    looping: list[Ticket] = field(default_factory=list)  # released twice with no new PR: the health page names them


def ticket_from_gh(item: dict) -> Ticket:
    updated, created = item.get("updatedAt"), item.get("createdAt")
    closed = item.get("closedAt")  # null on an open ticket, and only asked for in the closed-ticket list
    return Ticket(
        number=item["number"],
        title=item.get("title", ""),
        body=item.get("body") or "",
        author=(item.get("author") or {}).get("login", ""),
        labels={label["name"] for label in item.get("labels", [])},
        milestone=(item.get("milestone") or {}).get("title", ""),
        updated_at=datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None,
        created_at=datetime.fromisoformat(created.replace("Z", "+00:00")) if created else None,
        closed_at=datetime.fromisoformat(closed.replace("Z", "+00:00")) if closed else None,
    )
