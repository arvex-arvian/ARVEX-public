"""`office_control`'s labels, lines and the words it answers to, and small helpers on tickets (#277, #1012)."""

from __future__ import annotations

import re

from . import strip_fillers

PAUSED, OPS, PRIORITY = "office-paused", "office-ops", "priority: high"
ALARM, IN_PROGRESS, IN_REVIEW = "speed-alarm", "in-progress", "in-review"
QUEUE, EARNING, EARNING_MILESTONE = "office-queue", "earning", "Earning"
HELD = frozenset({QUEUE, IN_PROGRESS, IN_REVIEW, "blocked", "needs-info"})  # "start working" leaves these alone
BUSY = frozenset({QUEUE, IN_PROGRESS, IN_REVIEW})  # "already queued or being built"
AUTO_QUEUE = "OFFICE_AUTO_QUEUE"  # repo variable the hourly top-up reads
SWEEP = "OFFICE_NEEDS_INFO_SWEEP"  # repo variable the top-up's needs-info sweep reads (#2373)
READY_TARGET = "OFFICE_NEEDS_INFO_READY_TARGET"  # the ready tickets that sweep fills up to (#2373)
MAX_READY_TARGET = 500  # a spoken target above this is a mishearing, not a plan
MAX_QUEUE = 20  # tickets "start working" queues at once
PAGE, EARNING_PAGES = 50, 3  # Gitea page size, and pages read per earning search
LABEL_COLORS = {PAUSED: "#000000", PRIORITY: "#d93f0b", QUEUE: "#0e8a16"}
NOT_SET_UP = "I can't reach the office yet. Put a Gitea token in ARVEX_GITEA_TOKEN in the .env file."
UNREACHABLE = "I can't reach the office's server right now."
ALARM_LINE = "The speed alarm label is still on the ops issue; it's yours to check."
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), start=1)}

_PAUSE = re.compile(r"(?:pause|hold|freeze) the office|office pause|put the office on hold")
_RESUME = re.compile(r"(?:resume|unpause|unfreeze) the office|(?:start|run) the office again|office resume"
                     r"|let the office (?:carry on|continue|run)")
_TOPUP_OFF = re.compile(r"(?:stop|pause) topping up the (?:office )?queue|turn off (?:the )?(?:office )?queue top ?up")
_TOPUP_ON = re.compile(r"(?:start|resume) topping up the (?:office )?queue|turn on (?:the )?(?:office )?queue top ?up")
_SWEEP_OFF = re.compile(r"(?:stop|pause) clearing (?:the )?needs ?info(?: tickets)?"
                        r"|turn off (?:the )?needs ?info sweep")
_SWEEP_ON = re.compile(r"(?:start|resume) clearing (?:the )?needs ?info(?: tickets)?"
                       r"|turn on (?:the )?needs ?info sweep")
_TARGET = re.compile(r"set (?:the )?(?:office(?:s)? )?ready (?:ticket )?target to (\d{1,5})(?: tickets)?")
_STATUS = re.compile(r"is the office (?:paused|running|working|on hold)|office pause status")
_STEER = re.compile(r"(?:build|do|work on|start) (?:ticket |issue )?(?:number )?(\d{1,5}) (?:next|first)"
                    r"|(?:put|move) (?:ticket |issue )?(?:number )?(\d{1,5}) (?:first|to the front|on top)")
_START = re.compile(r"(?:office )?(?:start working|get to work)|get the office working"
                    r"|start (?:the earning work|on the earning tickets)|queue(?: up)? the earning (?:tickets|work)")
_QUEUE = re.compile(r"queue(?: up)? (?:ticket |issue )?(?:number )?(\d{1,5})"
                    r"|work on (?:ticket |issue )(?:number )?(\d{1,5})"
                    r"|(?:add|put) (?:ticket |issue )?(?:number )?(\d{1,5}) (?:to|in|on|into) the queue")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("#", " ").replace("'", ""), ("can you", "could you", "will you", "would you"))


def _tickets(numbers: list[int]) -> str:
    """ "ticket 932", "tickets 932 and 933" or "tickets 932, 933 and 2 more"."""
    if len(numbers) == 1:
        return f"ticket {numbers[0]}"
    if len(numbers) == 2:
        return f"tickets {numbers[0]} and {numbers[1]}"
    return f"tickets {numbers[0]}, {numbers[1]} and {len(numbers) - 2} more"


def _names(issue: dict) -> set[str]:
    return {lb.get("name") for lb in issue.get("labels") or [] if isinstance(lb, dict)}
