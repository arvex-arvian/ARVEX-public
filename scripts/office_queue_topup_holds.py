"""What the office queue top-up never queues on its own: `hold_reason` (moved out of office_queue_topup.py, #1773).

scripts/office_queue_topup.py re-exports the names here, so `from scripts.office_queue_topup import ...` keeps working.
"""

from __future__ import annotations

import re

from arvex.watch.office_read import PAUSED_LABEL
from scripts.office_manager import FAILED, HOLD_LABELS, OFFICE_OPS, RETRIED, Ticket, risky

# Never queued, whatever else they look like: the owner lock's PR and its ticket.
NEVER_QUEUE = frozenset({109, 883})
# On top of the manager's own HOLD_LABELS. Some of these labels don't exist yet: they are here so that the day someone
# adds one, it already holds.
TOPUP_HOLD_LABELS = HOLD_LABELS | {
    FAILED, RETRIED, OFFICE_OPS, PAUSED_LABEL,
    "hold", "on-hold", "human-only", "owner-only", "owner-lock", "do-not-queue",
    "waiting-on-dilshan", "awaiting-approval",  # his answer or his click comes first
    "polish-after-live",  # waits until the thing it polishes is live
    "from-github", "imported-from-github", "github-issue", "github-pr",  # rebuilt backlog: may already be done
    "idea", "reel-check", "video-style", "design",  # proposals Dilshan picks from
    "crypto",  # money, its own separate track
    "opus", "release",  # hard work Dilshan picks (#1217); a release is his own call
}
_OWNER_LOCK = re.compile(r"owner[ _-]?lock|owner[ _-]?licen[cs]e|#883\b", re.IGNORECASE)
_REBUILT = re.compile(r"rebuilt from the github backlog|was github #\d+|status is approximate", re.IGNORECASE)
# Kinds of work that aren't a developer's next job: a release, a review of a whole phase, a plan.
_NOT_A_BUILD = re.compile(r"^\W*(?:epic|proposal|release|security review|design note|spike)\b", re.IGNORECASE)
# Words that say a person has to act, or that it isn't time yet. Too wide is fine: it only leaves a ticket for later.
_PERSON_NEEDED = re.compile(
    r"\bdilshan\b[^.\n]{0,20}\b(?:press(?:es)?|clicks?|signs?|logs?|types?|submits?|pays?|buys?|approves?|must|"
    r"has to|needs to)\b|\bhis (?:own )?(?:click|sign-?in|log-?in)\b|\bpress(?:es)? (?:submit|publish)\b|"
    r"\bnot now\b|\bfor later\b|\bon hold\b|\bhuman[ -]only\b|\bowner[ -]only\b|\bETA:\s*when\b",
    re.IGNORECASE)
# The office's own machinery. `risky()` looks for words like "workflow" and misses work that names the thing itself,
# like security.yml or the merge helper. A mistake here stops the office, so it is left for a person to queue.
# The width is deliberate: any "CI" or "runner" in the text holds the ticket. Holding too much only leaves a ticket
# for Dilshan to queue by hand.
_OFFICE_TITLE = re.compile(r"^(?:\W*\[[^\]]*\])?\W*office\b", re.IGNORECASE)
_OFFICE_OWN = re.compile(
    r"\.ya?ml\b|\boffice-[a-z]|\bmerge[ _-]?(?:helper|watch)\b|\bauto[ _-]?merge|\brunners?\b|"
    r"\bself[ _-]?checks?\b|\bapproval[ _-]?gate\b|\bCI\b", re.IGNORECASE)


def hold_reason(t: Ticket) -> str:
    """Why this ticket must never be queued by a script, or "" when nothing says so. Dilshan can still queue it."""
    text = f"{t.title}\n{t.body}"
    if t.number in NEVER_QUEUE or _OWNER_LOCK.search(text):
        return "owner lock"
    if held := sorted(t.labels & TOPUP_HOLD_LABELS):
        return f"label {held[0]}"
    if _REBUILT.search(t.body):
        return "rebuilt from the GitHub backlog"
    if _NOT_A_BUILD.match(t.title):
        return "not a build ticket"
    if _PERSON_NEEDED.search(text):
        return "needs a person"
    if _OFFICE_TITLE.match(t.title) or _OFFICE_OWN.search(text):
        return "the office's own work"
    if risky(t):
        return "touches what the office may not change on its own"  # the manager's rule for its own tickets
    return ""
