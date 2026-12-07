"""What the office may do under the week usage plan (#1169): reads the mode the usage watch recorded and answers.

Plain script, no Claude. The mode comes only from the usage watch's state comment on the Office ops issue, written by
an office bot (never from a ticket's labels, title or comments, which anyone can edit). A missing, unreadable or
stale (over 24 hours) check gives "off", and "off" allows everything: the rules do nothing.

    python scripts/usage_scope.py                  # prints mode=normal|no-ideas|essential|boost|off
    python scripts/usage_scope.py --allows ideas   # exit 0 when that kind of work may run, else 1
    python scripts/usage_scope.py --overflow-for 123  # usage_mode=... and overflow=true|false, for the developer job
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402
import usage_plan  # noqa: E402
import usage_watch  # noqa: E402
from office.model import FABLE_OVERFLOW  # noqa: E402

KINDS = ("ideas", "research", "build", "hq", "stall-alert", "security", "earning")
ESSENTIAL_KINDS = frozenset({"hq", "stall-alert", "security", "earning"})  # all that runs at more than 6% over
FABLE_POOL_STOP = 90  # Fable overflow stops at this percent of its own weekly pool
GH_TIMEOUT = 30  # seconds per gh read: a hung Gitea gives "off" / no overflow instead of holding the job
# What an essential ticket label looks like (word starts, so "shorts" and "hqs" don't slip by).
_ESSENTIAL = re.compile(r"\b(hq|stall|security|earning|upwork|fiverr|gumroad|shorts?|youtube)\b", re.IGNORECASE)


def scope_allows(kind: str, mode: str) -> bool:
    """Whether work of this kind may start in this mode. Unknown kinds and modes are refused or, for "off", allowed:
    "off" means do nothing, so it never blocks."""
    if mode in (usage_plan.NORMAL, usage_plan.BOOST, usage_plan.OFF):
        return kind in KINDS
    if mode == usage_plan.NO_IDEAS:
        return kind in KINDS and kind not in ("ideas", "research")
    if mode == usage_plan.ESSENTIAL:
        return kind in ESSENTIAL_KINDS
    return False


def essential_ticket(labels: set[str]) -> bool:
    """True for a ticket the office still builds at more than 6% over: HQ, stall alert, security or earning.
    Labels only: anyone can write a title, but only people with triage rights (and office bots) set labels."""
    return any(_ESSENTIAL.search(label) for label in labels)


def mode_of(state: dict, now: datetime) -> str:
    """The recorded mode, or "off" when there is no check, it is over 24 hours old or it holds an unknown mode."""
    rules = state.get("plan_rules")
    if not isinstance(rules, dict):
        return usage_plan.OFF
    try:
        age = now - datetime.fromisoformat(rules["at"])
    except (KeyError, TypeError, ValueError):
        return usage_plan.OFF
    if age > timedelta(hours=usage_watch.RULES_FRESH_HOURS) or age < -timedelta(minutes=5):
        return usage_plan.OFF
    found = rules.get("mode")
    known = (usage_plan.NORMAL, usage_plan.NO_IDEAS, usage_plan.ESSENTIAL, usage_plan.BOOST)
    return found if found in known else usage_plan.OFF


def overflow_on(mode: str, fable_pct: float | None = None) -> bool:
    """Fable overflow (extra developer jobs only) runs in "boost", unless Fable's own pool is at 90% or more."""
    if mode != usage_plan.BOOST:
        return False
    return fable_pct is None or fable_pct < FABLE_POOL_STOP


def gh(*args: str) -> str:
    """The gh CLI's output, given up after GH_TIMEOUT seconds (TimeoutExpired is a SubprocessError)."""
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, timeout=GH_TIMEOUT).stdout


def _warn(what: str, err: Exception) -> None:
    """A failed read, on stderr: stdout may be GITHUB_OUTPUT."""
    print(f"::warning::usage_scope could not read {what} ({type(err).__name__}), so the safe answer applies",
          file=sys.stderr)


def ticket_labels(repo: str, number: int) -> set[str]:
    """The ticket's labels, or an empty set when they can't be read (then no overflow)."""
    try:
        found = json.loads(gh("issue", "view", str(number), "-R", repo, "--json", "labels") or "{}")
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        _warn(f"#{number}'s labels", err)
        return set()
    return {label.get("name", "") for label in found.get("labels") or [] if isinstance(label, dict)}


def overflow_lines(mode: str, labels: set[str]) -> str:
    """GITHUB_OUTPUT lines for the developer job: Fable only for a ticket the manager started in a boost slot, and
    only while the recorded mode is boost. The mode never comes from the ticket."""
    overflow = overflow_on(mode) and FABLE_OVERFLOW in labels
    return f"usage_mode={mode}\noverflow={'true' if overflow else 'false'}"


def read_state(repo: str) -> dict:
    """The usage watch's state from the open Office ops issue, trusting only office bot comments. {} if unreadable."""
    try:
        number = office_bots.ops_issue_number(gh, repo, usage_watch.OPS_LABEL)
        if not number:
            return {}
        pages = json.loads(gh("api", "--paginate", "--slurp",
                              f"repos/{repo}/issues/{number}/comments?per_page=100") or "[]")
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        _warn("the usage watch's state", err)
        return {}
    mine = [c for page in pages for c in page
            if (c.get("user") or {}).get("login") in usage_watch.BOTS
            and (c.get("body") or "").startswith(usage_watch.MARKER)]
    return usage_watch.state_of(mine[-1]["body"]) if mine else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allows", choices=KINDS, help="exit 0 when this kind of work may run, else 1")
    parser.add_argument("--overflow-for", type=int, metavar="ISSUE", help="print usage_mode= and overflow= lines")
    args = parser.parse_args()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    mode = mode_of(read_state(repo), datetime.now(timezone.utc))
    if args.overflow_for:
        print(overflow_lines(mode, ticket_labels(repo, args.overflow_for)))
        return 0  # never fails the job: no answer is no overflow
    if args.allows:
        allowed = scope_allows(args.allows, mode)
        print(f"{args.allows} {'allowed' if allowed else 'off'} (mode {mode})")
        return 0 if allowed else 1
    print(f"mode={mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
