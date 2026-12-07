"""The types a skill is built from: `Skill`, `SkillContext`, guided `Session`s and their parts.

Moved out of `arvex/skills/__init__.py` (#1750), which re-exports every name, so `from arvex.skills import Skill`
keeps working. The leading `_` keeps `discover()` from importing this module as a skill.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from ..tools import Tier, Tool


@dataclass
class SkillContext:
    """What a skill may use. Any of these can be None in tests or when that part is off."""

    settings: Any = None  # arvex.config.Settings
    hub: Any = None  # arvex.hub.UIHub: hub.broadcast({"type": ...}) reaches the face
    memory: Any = None  # arvex.memory.MemoryStore
    assistant: Any = None  # set once the Assistant exists; for run() only
    notifier: Any = None  # arvex.notify.Notifier, attached after skills start: use it in run(), not setup()
    speaker: Any = None  # arvex.voiceid.SpeakerResult of the turn being run; only set for skills with needs_speaker


@dataclass
class Heard:
    """What one listen turn of a guided session heard."""

    text: str = ""  # "" = nothing heard in time
    audio: np.ndarray | None = None  # None when typed, silent or stopped
    stopped: bool = False  # the Stop hotkey or button, or a kill-switch line
    event: Any = None  # an event to hand back to the main loop (a kill switch still runs)
    # Why there are (no) words, in plain words for the log, never the words themselves. Not part of equality.
    reason: str = field(default="", compare=False)


class SessionIO(Protocol):
    """What a guided session may do. The mic is open only inside `listen()`."""

    async def say(self, line: str) -> bool:
        """ARVEX's own line, never sent to Claude. False if the user cut in."""
        ...

    async def listen(self, timeout: float) -> Heard: ...

    async def show(self, card: dict | None) -> None:
        """Put a card on the face (a dict of fields), or None to take it away."""
        ...


class Session:
    """A short guided exchange with several listen turns, such as learning an accent."""

    max_seconds: float = 600.0  # the whole session, not one turn
    # Above SAFE, the voice lock applies to the voice that started the session, as for a skill of that tier.
    tier: Tier = Tier.SAFE

    async def run(self, io: SessionIO) -> str:
        """Do the session. Returns the closing line ARVEX says ("" for none)."""
        raise NotImplementedError


@dataclass(frozen=True)
class Turn:
    """One finished owner exchange, handed to `Skill.after_turn` (#1120). Never a guest's or ARVEX's own line."""

    user_text: str
    reply_text: str  # what was spoken; only the heard part when the owner cut in
    tools: tuple[str, ...]  # names of the tools that ran, or the skill that answered; never their inputs
    source: str  # "voice", "typed" or "phone"
    handled_by: str  # "brain" (Claude or a built-in command) or the name of the skill that answered


@dataclass
class Question:
    """A yes/no question a skill wants asked once the current turn is answered.

    A skill that has `take_question(busy)` is asked for one after each turn (`busy` is True when ARVEX's own
    reply ended in a question, so the follow-up window belongs to the user's answer). `line` is spoken first
    ("" if the skill's reply already asked it). `answer(True)` is a clear yes; `answer(False)` is a no,
    silence, stop, an unclear yes or a new request. It returns what ARVEX says ("" for nothing).
    """

    line: str
    answer: Callable[[bool], Awaitable[str]]


class Skill:
    """Subclass and override what you need. A skill that does nothing is allowed, and off."""

    name: str = ""  # short and unique; defaults to the module name
    order: int = 100  # lower asks first; leave it unless two skills could match the same words
    run_timeout: float | None = None  # seconds for run(); None is SKILL_TIMEOUT. Only a guided session needs longer
    needs_speaker: bool = False  # True: run() reads ctx.speaker, the voice lock verdict of this turn
    guest_ok: bool = False  # True: also answers a guest voice (#132). Only for harmless, private, local commands
    # arvex.intent.Target entries: loose wordings the command router (#926) may map to this skill's commands
    # when `match()` didn't take them. Each one's phrase must be accepted by `match()`, or it names a tool.
    targets: tuple = ()

    def tier_for(self, request: Any) -> Tier:
        """How risky this voice command is. Voice lock holds anything above SAFE for Dilshan's voice.

        Override for commands that act on the PC, reveal something private or change what ARVEX trusts.
        """
        return Tier.SAFE

    def setup(self, ctx: SkillContext) -> bool:
        """Read settings, open what you need. Return False to stay off (say why in a log line)."""
        return True

    def on_turn(self) -> None:
        """Called at the start of every turn, before any command, skill or Claude sees it. A skill that waits for
        "the very next thing said" counts turns here, so a turn another skill handled still counts (G#418)."""

    def after_turn(self, turn: Turn) -> None:
        """Called once the owner's exchange is spoken (or cut off). Must not wait: queue any disk work."""

    async def stop_now(self, text: str | None) -> str | None:
        """Stop something physical at once (#1664). Called on the raw words of every turn and cut-in, before the
        heard check, the TTS, the skills or Claude, and with None for the Stop button and the kill switch.

        Return the line to say ("Stopped.") if it acted, or None if `text` isn't for this skill. Must be quick:
        no I/O unless it acts, one short call when it does.
        """
        return None

    async def close(self) -> None:
        """Called once on shutdown, before the notifier closes: stop any background task you started."""

    def tools(self) -> list[Tool]:
        """Tools Claude may call. They go through the same tiers and permissions as every tool."""
        return []

    def match(self, text: str) -> Any:
        """What `text` asks this skill for, or None if it isn't for this skill.

        Be strict: a short whole command, never a question or a long sentence, or it takes
        requests that were meant for Claude. It runs for every utterance: no I/O, nothing slow.
        """
        return None

    async def run(self, ctx: SkillContext, request: Any) -> str | AsyncIterator[str]:
        """Do it and return what ARVEX says: one string, or an async iterator of pieces."""
        raise NotImplementedError

    def session(self, ctx: SkillContext, request: str) -> Session | None:
        """A guided session for `request`, or None. Be as strict as `match()`: no I/O, nothing slow."""
        return None
