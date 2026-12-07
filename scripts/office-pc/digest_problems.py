"""What digest_guard.py counts as stuck from PRs, the queue and fresh_rounds.py's reading (#1515, #1659).

Pure functions, no Gitea calls: digest_guard.py reads the data and pushes. Split out of digest_guard.py (#1779).
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from datetime import date, datetime

import digest_blockers  # noqa: F401 - digest_guard reaches it as dp.digest_blockers (#2322)
import queue_empty  # noqa: F401 - digest_guard reaches it as dp.queue_empty (#1763)

# scripts/office_bots.py says who the office is. The PC runs a copy of this folder that may not have it one level
# up, and a failed import would skip the whole digest, so this copy stands in; a test keeps the two equal.
GITEA_BOTS_COPY = frozenset({"arvex-bot", "gitea-actions"})
SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS not in sys.path:  # last, so no scripts/<name>.py can stand in for a guard file in this folder
    sys.path.append(SCRIPTS)
try:
    from office_bots import GITEA_BOTS  # noqa: E402
except ImportError:
    GITEA_BOTS = GITEA_BOTS_COPY

HOUR = 3600
DAY = 86400
FRESH_MAX_AGE = 20 * 60  # fresh_rounds.py's reading counts for this round only (#1659)
HOLD = {"in-progress", "in-review", "needs-info", "blocked", "epic", "wontfix", "office", "kit-built",
        "waiting-on-dilshan", "office-paused"}
PARKED = {"blocked", "waiting-on-dilshan"}  # a sent-back PR with one of these waits on purpose (#1518, #2342)
AUDIT_TITLE = re.compile(r"Security audit (\d{4}-\d{2}-\d{2})")  # the ticket each audit run files (#1131)
AUDIT_MAX_DAYS = 3  # older than this, the audit has stopped running (#1646)
# Who files the audit ticket (#2203, like security_audit.open_audit): the office's bots and the owner (OFFICE_OWNER).
# Only our own Gitea is read, so only its bot names count: anyone there could register a GitHub bot name.
AUDIT_AUTHORS = GITEA_BOTS


def _age(stamp: str, now: float) -> float:
    return now - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def _labels(item: dict) -> set[str]:
    return {lb["name"] for lb in item.get("labels") or []}


def _since(p: dict, label: str, now: float, seen: dict | None) -> float:
    """Seconds this PR has carried `label` on its current head. `seen` remembers when the digest first saw that, so
    a later comment (which moves `updated_at`) can't reset the clock (#1572). The first sighting is back-dated to
    `updated_at`, so a PR that was already old when the digest started is still old."""
    age = _age(p["updated_at"], now)
    if seen is None:
        return age
    key = f"{p['number']}:{label}:{(p.get('head') or {}).get('sha', '')[:12]}"
    seen["now"][key] = seen["was"].get(key, now - age)
    return now - seen["now"][key]


def pr_problems(prs: list[dict], now: float, first_seen: dict | None = None,
                blockers: Callable[[dict], str] | None = None) -> dict[str, str]:
    """`first_seen` is the digest's memory of when each PR entered its state. It is replaced in place each round, so
    PRs that merged, closed, got a new commit or lost the label drop out. `blockers` (digest_blockers.why) names
    what holds each waiting approved PR (#2322)."""
    seen = None if first_seen is None else {"was": dict(first_seen), "now": {}}
    out = {}
    waiting = [p for p in prs if "ready-to-merge" in _labels(p) and _since(p, "ready-to-merge", now, seen) > HOUR]
    if waiting:
        named = [f"{p['number']}: {blockers(p)}" if blockers else str(p["number"]) for p in waiting[:5]]
        out["approved"] = (f"{len(waiting)} approved PR(s) have waited over an hour to merge "
                           f"({('; ' if blockers else ', ').join(named)}).")
    # A sent-back PR parked on purpose (PARKED, with a written reason) is handled, not forgotten (#2342). Its clock
    # still runs, so taking the label off shows its true age at once.
    stale = [p["number"] for p in prs if "changes-requested" in _labels(p)
             and _since(p, "changes-requested", now, seen) > DAY and not _labels(p) & PARKED]
    if stale:
        out["sent_back"] = (f"{len(stale)} sent-back PR(s) have had no change for a day "
                            f"({', '.join(str(n) for n in stale[:5])}).")
    if seen is not None:
        first_seen.clear()
        first_seen.update(seen["now"])
    return out


def queue_problems(tickets: list[dict], queued_by: dict[int, str], bot: str, bot_milestones: set[str],
                   owner: str) -> dict[str, str]:
    """`tickets` are open tickets with office-queue; `queued_by` says who put that label on each."""
    can_start, never = 0, []
    for t in tickets:
        if _labels(t) & HOLD:
            continue
        milestone = (t.get("milestone") or {}).get("title") or ""
        who = queued_by.get(t["number"], "")
        if t["user"]["login"] == owner or who == owner or (who == bot and milestone in bot_milestones):
            can_start += 1
        elif not milestone:
            # The trap from #1517: no milestone at all, so nobody chose to park it. A ticket in a milestone the
            # robot may not queue (features, while they are paused) is parked on purpose and is not a problem.
            never.append(t["number"])
    out = {}
    if never:
        out["never"] = (f"{len(never)} ticket(s) look queued but can never start: the robot's label doesn't count "
                        f"on a ticket with no milestone ({', '.join(str(n) for n in never[:6])}).")
    if not can_start:
        out["dry"] = "Nothing queued can start, so the office has no new work."
    return out


def fresh_problems(fresh: dict, now: float) -> dict[str, str]:
    """From fresh_rounds.py's reading this round (#1659): idle slots while PRs are open, and sent-back PRs that used
    up their fresh rounds. A reading older than FRESH_MAX_AGE (that step did not run) is not trusted."""
    seen = fresh.get("now") or {}
    if now - seen.get("at", 0) > FRESH_MAX_AGE:
        return {}
    out = {}
    # Paused on purpose (quiet hours, autopilot off, the burn guard), or this round just started work: not idle.
    if (seen.get("free", 0) > 0 and seen.get("waiting") == 0 and seen.get("open", 0) > 0
            and not seen.get("paused") and not seen.get("started")):
        out["idle"] = f"Slots idle with {seen['open']} open PRs: {seen['free']} slot(s) free and 0 jobs waiting."
    stuck = seen.get("needs_person") or []
    if stuck:
        out["fresh_limit"] = (f"Needs a person: {len(stuck)} sent-back PR(s) had all their fresh fix rounds and "
                              f"are still sent back ({', '.join(str(n) for n in stuck[:8])}).")
    return out


def audit_titles(issues: list[dict]) -> list[str]:
    """The titles of the issues an audit author filed (`AUDIT_AUTHORS` or the owner); the rest are skipped."""
    trusted = AUDIT_AUTHORS | {os.environ.get("OFFICE_OWNER", "").strip() or "dilshan"}
    return [i.get("title") or "" for i in issues if ((i.get("user") or {}).get("login") or "") in trusted]


def last_audit(titles: list[str], today: date) -> str | None:
    """The newest date (YYYY-MM-DD) among issue titles `Security audit YYYY-MM-DD`, or None when there is none.
    A title that does not parse, or names a day after `today` (a typo such as 2062, #2203), is skipped: a future
    date would give a negative age and silence the alarm for good. `today` is local_day(now), the digest's one clock."""
    days = []
    for title in titles:
        match = AUDIT_TITLE.fullmatch((title or "").strip())
        if not match:
            continue
        try:
            day = date.fromisoformat(match.group(1))
        except ValueError:  # "Security audit 2026-13-45"
            continue
        if day <= today:
            days.append(day)
    return max(days).isoformat() if days else None


def local_day(now: float) -> date:
    """The local calendar day of `now`: the one clock for the audit's age and for skipping future titles (#2203)."""
    return datetime.fromtimestamp(now).date()


def audit_line(last: str | None, now: float, log: Callable[[str], None] = lambda msg: None) -> tuple[str, bool]:
    """(the digest's "Last security audit" line, red?). Red when it never ran or is over AUDIT_MAX_DAYS old (#1646),
    or dated after today (#2203). Days are counted between local calendar dates, like the date in the ticket title."""
    if last is None:
        return "Last security audit: never (the automatic audit has not run yet).", True
    try:
        age = (local_day(now) - date.fromisoformat(last)).days
    except (TypeError, ValueError):  # a stored value that doesn't parse: no line, never a stopped check (#2203)
        log("digest: stored audit date does not parse, audit line skipped")
        return "", False
    if age < 0:  # last_audit skips future titles; this is the backstop, so a future date never keeps it quiet
        return f"Last security audit: {last}, a date in the future.", True
    if age > AUDIT_MAX_DAYS:
        return f"Last security audit: {last}, {age} days ago (it should run every 2 days).", True
    return f"Last security audit: {last}.", False
