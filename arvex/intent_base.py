# Command router basics: the settings, `Target`, `Routed`, `Resolved` and the built-in targets.
# Part of arvex/intent.py (#1728).

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .commands import sleep_command, stop_command
from .config import PROJECT_ROOT
from .screens import screens_command
from .tools.base import Tier

ENV = "ARVEX_COMMAND_ROUTER"
MODEL_ENV = "ARVEX_ROUTER_MODEL"
DEFAULT_MODEL = "claude-haiku-5-5"
SETTING_PATH = PROJECT_ROOT / "data" / "command_router.json"

LOCAL_ACT = 0.85  # the best example scores at least this...
LOCAL_MARGIN = 0.10  # ...and beats the best other command by this much
LOCAL_FLOOR = 0.70  # below this an example counts as no fit at all (it can't come within the margin of a pick)
HAIKU_ACT = 0.8  # Haiku's own confidence needed to act
HAIKU_TIMEOUT = 0.4  # seconds, the whole call
HAIKU_MAX_TOKENS = 100
CAP_TIMEOUT = 0.05  # seconds to read the monthly cap (kept in memory after the brain's first read)
MAX_WORDS = 8  # longer than this is a sentence for the brain, not a command
MAX_SLOT_WORDS = 5
FREE_SLOT_PENALTY = 0.04  # per word of a free-text slot ("open {app}"), so a typed or exact fit wins a tie
LOCAL, HAIKU, NONE = "local", "haiku", "none"
TIMED_OUT, FAILED = "haiku-timeout", "haiku-error"  # in the log, so the Haiku hit rate can be read before tuning

# Dropped before scoring, on top of ARVEX's name, "hey" and "please" (`strip_fillers`).
_EXTRA_FILLERS = ("can you", "could you", "would you", "will you", "you can", "for me", "from now on", "a bit",
                  "a little", "a", "an",
                  "all", "the", "my", "now", "just", "ok", "okay", "sir", "thanks", "thank you", "right away")
# One word for another, after plurals are made singular: command words only, so slot values are left alone.
_SYNONYMS = {"monitor": "screen", "display": "screen", "scream": "screen", "screem": "screen", "scren": "screen"}
# A word on one side and its opposite on the other is never the same command ("turn on" is not "turn off").
_OPPOSITES = {"on": "off", "off": "on", "up": "down", "down": "up", "mute": "unmute", "unmute": "mute",
              "louder": "quieter", "quieter": "louder", "open": "close", "close": "open", "start": "stop",
              "brief": "more", "more": "brief", "activate": "deactivate", "deactivate": "activate",
              "enable": "disable", "disable": "enable"}
_QUESTION_STARTS = ("why", "what", "whats", "how", "when", "who", "which", "where", "is", "are", "do", "does",
                    "did", "should", "would", "was", "were", "tell", "explain")
_FIRST_PERSON = ("i", "im", "ive", "id", "ill", "we", "were", "my")  # "I'm going to sleep" is news, not a command
_NOT_COMMAND_WORDS = frozenset({"to", "for", "of", "in", "it", "me", "you", "your", "i", "and", "is", "be", "back",
                                "again", "please", "this", "that", "with", "set", "turn", "go", "up", "down",
                                "on", "off", "make", "put", "get", "some"})
# Everyday verbs the skills' examples use too ("say less", "open {app}"): they let the local pass try, but on
# their own they don't make the words worth a Haiku call ("say something funny", "give me more ideas").
_WEAK_WORDS = frozenset({"say", "talk", "speak", "more", "less", "give", "open", "start", "time", "answer",
                         "short", "keep", "bring", "pull", "use", "light", "fire", "longer", "normal", "normally",
                         "count", "have", "take", "rest", "wake"})
_SLOT = re.compile(r"\{(\w+)\}")


@dataclass(frozen=True)
class Target:
    """One command the router may pick.

    `examples` are several wordings (five or more), and may hold one `{slot}` that becomes an argument:
    "set a timer for {seconds}". `args` is the JSON schema of the slots, sent to Haiku ({} for none).
    Exactly one of `phrase` and `tool` is set: `phrase` is the canonical wording the command's own matcher
    accepts, with the slots filled in ("open {app}"); `tool` is run through `brain.call_tool` with
    `tool_args` plus the slots. `check` is the built-in matcher a phrase must pass; a skill's target is
    checked against that skill's own `match()` instead (`skill` is filled in by `targets_for`). `local_only`
    keeps a command that can't be undone in full (the kill switch) away from Haiku's guesses.
    """

    name: str
    description: str
    examples: tuple[str, ...]
    args: dict = field(default_factory=dict)
    phrase: str = ""
    tool: str = ""
    tool_args: dict = field(default_factory=dict)
    check: Callable[[str], bool] | None = field(default=None, compare=False)
    skill: str = ""
    local_only: bool = False  # never offered to Haiku: only a close local fit may pick it


@dataclass
class Routed:
    """What the router picked: `target` None means the turn goes to the brain as it is."""

    target: Target | None = None
    args: dict = field(default_factory=dict)
    how: str = NONE  # local, haiku, none, or haiku-timeout / haiku-error when Haiku gave no answer
    confidence: float = 0.0
    ms: int | None = None  # the router's time; None when it didn't run (switched off, or not a command)

    @property
    def name(self) -> str:
        return self.target.name if self.target is not None else "none"


@dataclass
class Resolved:
    """A routed command made ready to run: the tool and its full args, or the canonical wording and its tier."""

    target: Target
    args: dict
    phrase: str = ""
    tier: Tier = Tier.SAFE


def fill(phrase: str, args: dict) -> str | None:
    """`phrase` with its slots filled from `args`, or None when one is missing."""
    try:
        return phrase.format(**args)
    except (KeyError, IndexError, ValueError):
        return None


BUILTIN_TARGETS: tuple[Target, ...] = (
    Target("screens_off", "Turn off every screen, the face too, until ARVEX's name is said.",
           ("turn off all screens", "screens off", "all screens off", "close all screens", "switch off the screens",
            "kill the screens", "shut the screens off", "turn the screens off", "black out the screens",
            "screens off please", "turn off screen", "close all displays", "kill the monitors"),
           phrase="turn off all screens", check=lambda t: screens_command(t) == "off"),
    Target("screens_on", "Use all the screens again, across every monitor.",
           ("turn on all screens", "screens on", "all screens on", "use all screens", "switch on the screens",
            "bring back the screens", "turn the screens on", "screens back on", "wake up the screens",
            "light up the screens"),
           phrase="use all screens", check=lambda t: screens_command(t) == "all"),
    Target("sleep", "ARVEX itself goes to sleep and stops listening until its name is said. Not the PC.",
           ("go to sleep", "sleep now", "goodnight", "time to sleep", "sleep mode", "you can sleep",
            "go sleep", "off to sleep", "go to bed", "off to bed", "time for bed", "bedtime", "nap time",
            "have a nap", "take a nap", "nighty night", "rest now"),
           phrase="go to sleep", check=sleep_command),
    Target("stop", "Emergency stop: cancel every running job and pause all tools until resume. Not 'stop talking'.",
           ("stop everything", "emergency stop", "kill switch", "stop all jobs", "halt everything",
            "kill everything", "cancel everything", "stop every job", "abort everything", "stop all the jobs"),
           phrase="stop everything", check=lambda t: stop_command(t) == "stop", local_only=True),
)


def targets_for(skills: list[Any]) -> list[Target]:
    """The built-in targets plus every loaded skill's own, each tagged with its skill's name."""
    found = list(BUILTIN_TARGETS)
    for skill in skills:
        for target in getattr(skill, "targets", ()) or ():
            if isinstance(target, Target):
                found.append(replace(target, skill=skill.name))
    return found
