"""Who may move the desk with the show: from the PC always, from the phone only when the owner opted in.

`ARVEX_SHOW_DESK_REMOTE` (off) is Dilshan's own choice for his PC (24 Nov: "it should work every scenarios like phone
keyboard voice anything"), made knowing nobody may be at the desk. Even then a phone ask that only happens to wake
ARVEX ("what's the time?") never moves it: only "ARVEX" or "wake up" does. ARVEX's own button, a stop, a crash restart
and the phone's Start button never move it.
"""

from __future__ import annotations

import re

from ..commands import stop_command
from ..tools.policy import Decision
from . import env_bool
from ._desk_words import desk_stop_words

_JUST_THE_NAME = ("", "arvex", "hey arvex", "hi arvex", "hello arvex", "wake up", "wake up arvex", "arvex wake up",
                  "hey arvex wake up")


def remote_may_move() -> bool:
    return env_bool("ARVEX_SHOW_DESK_REMOTE", False)


def sleeping_may_move(trigger: str, in_words: bool = False) -> bool:
    """Whether a sleep may send the desk down. From a phone only when its words were "go to sleep" (`in_words`), never
    another ask that ends in a sleep ("turn off all screens") or Claude's own sleep tool."""
    return trigger != "internal" and (trigger != "remote" or (in_words and remote_may_move()))


def waking_may_move(trigger: str, text: str) -> bool:
    """Whether what woke ARVEX may lift the desk: not ARVEX's own button, and not a stop ("ARVEX, stop" while asleep
    must stop the desk, never start it)."""
    if trigger == "internal" or (text and (desk_stop_words(text) is not None or stop_command(text) is not None)):
        return False
    if trigger != "remote":
        return True
    plain = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    return remote_may_move() and plain in _JUST_THE_NAME


def why_not(bridge, brain, tool) -> str:
    """Why the show may not move the desk now, or "" when it may."""
    policy = getattr(brain, "policy", None)
    pause = getattr(brain, "pause", None)
    if bridge is None:
        return "ARVEX_DESK_URL not set"
    if policy is None:
        return "no permission gate"
    if pause is not None and pause.paused:
        return "tools are paused"
    if policy.decide(tool)[0] is not Decision.ALLOW:
        return "desk_press is switched off or needs a yes in permissions.toml"
    return ""
