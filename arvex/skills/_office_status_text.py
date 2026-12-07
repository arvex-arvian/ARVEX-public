"""Office status: the settings, phrase patterns and title helpers (split from office_status.py, #1747)."""

from __future__ import annotations

import re
from typing import Any

from ..memory import looks_secret

CALL_TIMEOUT = 1.5  # seconds per search; the calls run in parallel (docs/design/voice-dev-mode.md §6)
CACHE_SECONDS = 60.0
PAGE = 100  # one page of search results: totals come from total_count, stage counts from this page only
GITEA_PAGE = 50  # Gitea's own page size
GITEA_PAGES = 8  # safety cap on open issue pages for the stage counts (400; the office keeps about 180 open)
GITEA_STATUS_PRS = 30  # open PRs whose checks are looked at for "red checks"
CI_CHECK = "CI / "  # the start of a real test check's context, such as "CI / test (ubuntu-latest, 3.12) (pull_request)"
SAY_TITLES = 3
TITLE_WORDS = 12
SAY_BUILDING = 2  # tickets named in "Building ..." (#1012)
BUILDING_WORDS = 8  # two 12-word titles are too long to listen to
_MAX_WORDS = 12

# The labels and rules of `stage_of` in scripts/office_board.py, kept here so arvex/ never imports scripts/.
IN_PROGRESS = "in-progress"
IN_REVIEW = "in-review"
BLOCKED_ANY = frozenset({"blocked", "needs-info"})
FAILED_TWICE = frozenset({"office-failed", "office-retried"})
WAITING = ("needs-info", "blocked")

_NUMBERS = r"(?: with (?:the )?(?:pr |ticket |issue )?numbers)?"
_STATUS = re.compile(r"(?:hows|how is|how are things in|whats up with) the office(?: doing| going)?"
                     r"|is (?:the office|everything in the office) (?:ok|okay|alright|all right|fine)"
                     r"|(?:whats the |give me the |give me an? )?office (?:status|update)"
                     # looser asks about the office's AI staff, also after "I'm in the office" (29 Oct)
                     r"|(?:.* )?how many (?:ai )?(?:employees|devs|developers|people|agents|workers|staff)"
                     r"(?: are| is)?(?: in the office)? (?:working|busy|building|on)"
                     r"(?: now| right now| right| today| at the moment)?"
                     r"|(?:.* )?(?:whos|who is) working(?: in the office)?(?: now| right now| right| today)?")
_MERGED = re.compile(r"(?:(?:what|whats|which (?:prs|pull requests))(?: (?:has|have|was|were|got|gotten))?(?: been)?"
                     r" merged|(?:has |did )?anything (?:been |got |get )?merged|what did we merge) today" + _NUMBERS)
_WAITING = re.compile(r"(?:(?:is |is there |are there )?(?:anything|something) waiting(?: on me)?"
                      r"|(?:does |is there )?anything (?:that )?needs? me|what(?:s| is) waiting(?: on me)?"
                      r"|what needs me"
                      # "what do you need from me?" asks the same, said to ARVEX itself (#1022)
                      r"|what do you need (?:from me|me to do)|is there anything you need from me)" + _NUMBERS)
_TITLE_PREFIX = re.compile(r"^(?:dev|feature|bug|idea|fix|epic|docs)\s*:\s*", re.IGNORECASE)
_REF = re.compile(r"\(?#\d+\)?")
_UNSPOKEN = re.compile(r"[`*_<>\[\]{}|\\]")


def stage_of(labels: set[str]) -> str:
    """The board stage of an open issue from its label names, as `stage_of` in scripts/office_board.py."""
    if IN_PROGRESS in labels:
        return "In progress"
    if IN_REVIEW in labels:
        return "In review"
    if labels & BLOCKED_ANY or FAILED_TWICE <= labels:
        return "Blocked"
    return "Other"


def clean_title(title: Any) -> str:
    """A GitHub title fit to speak: no "Bug:" prefix, issue numbers or markdown, at most 12 words.
    "" when there is nothing left or it looks like a secret, checked on the raw title too: cleaning turns `_` into
    spaces and cuts to 12 words, which can split up or drop a token (#1264)."""
    if not isinstance(title, str) or looks_secret(title):
        return ""
    text = _UNSPOKEN.sub(" ", _REF.sub(" ", _TITLE_PREFIX.sub("", title.strip())))
    text = " ".join(text.split()[:TITLE_WORDS]).strip(" ,.;:-")
    return "" if not text or looks_secret(text) else text


def _status_id(status: dict) -> int:
    number = status.get("id")
    return number if isinstance(number, int) else 0


def ci_newest(combined: dict) -> list[dict]:
    """The newest result of each `CI / ...` check in a combined commit status."""
    newest: dict[str, dict] = {}
    for status in combined.get("statuses") or []:
        if not isinstance(status, dict) or not str(status.get("context") or "").startswith(CI_CHECK):
            continue
        seen = newest.get(status["context"])
        if seen is None or _status_id(status) >= _status_id(seen):
            newest[status["context"]] = status
    return list(newest.values())


def ci_red(combined: dict) -> bool:
    """True when the newest result of any `CI / ...` check failed. Gitea's combined state can't say this: it goes
    red for every check, and a PR waiting for its approval always fails the approval gate."""
    return any(s.get("status") in ("failure", "error") for s in ci_newest(combined))


def _labels(item: dict) -> set[str]:
    return {lab.get("name") for lab in item.get("labels") or [] if isinstance(lab, dict) and lab.get("name")}


def _items(found: Any) -> list[dict]:
    items = found.get("items") if isinstance(found, dict) else None
    return [i for i in items or [] if isinstance(i, dict)][:PAGE]


def _total(found: Any, items: list[dict]) -> int:
    total = found.get("total_count") if isinstance(found, dict) else None
    return total if isinstance(total, int) and total >= len(items) else len(items)


def _things(items: list[dict], total: int, numbers: bool, noun: str) -> str:
    """ "captions fade, timer sounds, and 2 more" from up to three titles; untitled ones count as more.
    "" when no title is fit to speak."""
    names: list[str] = []
    for item in items:
        if len(names) == SAY_TITLES:
            break
        if title := clean_title(item.get("title")):
            number = item.get("number")
            names.append(f"{noun} {number}, {title}" if numbers and isinstance(number, int) else title)
    more = total - len(names)
    if not names:
        return ""
    if more > 0:
        return ", ".join(names) + f", and {more} more"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def building_names(building: list[dict]) -> str:
    """ "AI character channel, owner lock and 1 more" from in-progress tickets: at most two cleaned titles
    cut to 8 words; untitled ones count as more. "" when no title is fit to speak (#1012)."""
    names: list[str] = []
    for issue in building:
        if len(names) == SAY_BUILDING:
            break
        if title := clean_title(issue.get("title")):
            words = title.split()[:BUILDING_WORDS]
            if not words[0][:2].isupper():  # "Owner lock" reads "owner lock", "AI channel" stays as it is
                words[0] = words[0][:1].lower() + words[0][1:]
            names.append(" ".join(words).strip(" ,.;:-"))
    more = len(building) - len(names)
    if not names:
        return ""
    if more > 0:
        return ", ".join(names) + f" and {more} more"
    return " and ".join(names)
