"""The browser pool's limits, window states and spoken lines (#1035), moved out of `pool.py` (#1736)."""

from __future__ import annotations

MAX_WINDOWS = 3
CONFIRM_WAIT = 60.0  # seconds a second click question may wait for the first to be answered

OPENING, READY, FILLING, WAITING_YES, DONE, STOPPED, FAILED, CLOSED = (
    "opening", "ready", "filling", "waiting_yes", "done", "stopped", "failed", "closed")
BUSY_STATES = (FILLING, WAITING_YES)

_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen eighteen nineteen twenty").split()
COUNT = ("", "One window.", "Two windows.", "Three windows.")

LIMIT = "I'm already running three windows: {sites}. Say stop on one first."
ALREADY_OPEN = "{site}'s already open on screen {screen}. I'll use that one."
ALREADY_OPEN_HERE = "{site}'s already open. I'll use that one."
WHICH = "Which window: {sites}?"
FILL_STARTED = "Filling {total} fields on {site} in the background. I'll say when it's ready."
STILL_FILLING = "{site} is still being filled, so I've left that one."
NO_BACKGROUND = "I can't start another job in the background just now, so I've left it."
JOB_PREFIX = "browser: "  # label of a fill in the job list, so "what are you working on" can skip it
CLOSED_BY_HAND = "You closed the {site} window, so I've left it. Ask me to open it again."
NO_ANSWER = "{site}: no answer in time, so I didn't press {button}."
NO_SUCH_WINDOW = "I haven't got a {site} window. I've got {open} open."
STOP_BOTH = "Stopped both windows. They're still open for you."
STOP_ALL_THREE = "Stopped all three windows. They're still open for you."
STOP_ONE_AFTER = "Stopped {site} after {done} of {total} fields. The window's still open."
STOP_ONE = "Stopped {site}. The window's still open."
FINISH_DONE = "{site}'s filled and waiting for you, sir."
FINISH_BLANK = "{site}'s filled, sir. I left {n} blank for you."
FINISH_FAILED = "{site} hit a snag, so I've stopped that window."


def say_list(names: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def number_word(n: int) -> str:
    return _WORDS[n] if 0 <= n < len(_WORDS) else str(n)
