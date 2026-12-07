"""The words of the persona training status (#38): what it hears and what it says.

`parse()` does no I/O, so it is safe in `match()`. The skill itself is `persona_training.py`. Spoken lines never
read a command, a path or a file name aloud: the exact commands are in docs/VOICE_COMMANDS.md.
"""

from __future__ import annotations

import re

from . import strip_fillers

# ARVEX's own name is taken out by strip_fillers, so "is arvex persona installed" arrives as "is persona installed"
_YOUR = r"(?:your |the |my )?"
_READY = re.compile(
    r"are you ready to train (?:your persona|your model|yourself)"
    rf"|how(?:s| is) {_YOUR}training set"
    r"|how many chats do you have for training"
    r"|how close are you to training(?: your persona)?")
_MODEL = re.compile(
    rf"is {_YOUR}persona(?: model)? installed"
    rf"|do you have {_YOUR}persona model")
_START = re.compile(r"train your persona|start (?:persona )?training")
_INSTALL = re.compile(rf"(?:install|download) {_YOUR}persona model")
_READ = re.compile(r"(?:read|show) me (?:the |your )?training chats")

SAID_MISSING = "There's no training set yet. Say build your training set and I'll make one from the daily log."
SAID_DAMAGED = ("The training set has a damaged record, so I wouldn't train on it. "
                "Say build your training set to rebuild it.")
SAID_UNREADABLE = "I couldn't read the training set just now. Try again in a moment."
SAID_INSTALLED = ("Yes, ARVEX persona is in Ollama. I'm not using it yet; "
                  "it has to beat my current brain on the benchmark first.")
SAID_NOT_INSTALLED = "No, ARVEX persona isn't in Ollama yet."
SAID_NO_START = ("Training needs you at the keyboard: it downloads about 6 gigabytes and runs on the graphics card. "
                 "Run the persona script there.")
SAID_NO_INSTALL = "I can't install that by voice. It's built at the PC after training."
SAID_COUNTS_ONLY = "I only give counts. The chats stay in the training folder on this PC."
REFUSALS = {"start": SAID_NO_START, "install": SAID_NO_INSTALL, "read": SAID_COUNTS_ONLY}


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), ("can you", "could you", "now"))


def parse(text: str) -> str | None:
    """"ready", "model", "start", "install", "read", or None."""
    t = _plain(text)
    for kind, pattern in (("ready", _READY), ("model", _MODEL), ("start", _START), ("install", _INSTALL),
                          ("read", _READ)):
        if pattern.fullmatch(t):
            return kind
    return None


def too_few_line(have: int, need: int) -> str:
    more = f"{need} more chat" if need == 1 else f"{need} more"
    return (f"I have {have} chat{'' if have == 1 else 's'} for training and need {more}. "
            "Keep the daily log on and I'll keep collecting.")


def ready_line(have: int) -> str:
    return (f"I have {have} chats, enough to train. When you're at the keyboard, run the persona script's plan step "
            "to see what it needs.")
