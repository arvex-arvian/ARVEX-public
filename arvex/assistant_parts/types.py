"""Small types of the conversation loop: turn timing, events and captured audio."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from ..slowness import SpeedLog
from ..voiceid import SpeakerCheck

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


@dataclass
class TurnTiming:
    """When each step of one turn finished, so slow steps show up in the log."""

    heard: float | None  # end of the user's speech (after the pause), or None for typed text
    transcribed: float | None
    started: float = field(default_factory=time.monotonic)
    first_words: float | None = None  # the first words of the reply ready to speak
    speed: SpeedLog | None = None  # the "Why slow?" card's record; None in tests that don't need it
    what: Callable[[], str] = lambda: "brain"  # who answered: "brain" or the skill's name, read when recorded
    failed: bool = False  # the AI service didn't answer
    recorded: bool = False
    calls: Callable[[], list] = list  # the brain's seconds to first token per Claude call (#1962); [] for none
    calls_logged: int = 0  # how many of them the Turn timing line showed
    router_ms: Callable[[], int | None] = lambda: None  # the command router's time; None when it didn't run (#1962)
    kind: Callable[[], str | None] = lambda: None  # the brain's "chat" or "tools"; None when Claude wasn't asked

    def record(self, voiced: bool) -> None:
        """Note this reply's steps once, at the first word (`voiced`) or at the end of a silent turn."""
        if self.recorded or self.speed is None:
            return
        self.recorded = True
        now = time.monotonic()
        start = self.heard if self.heard is not None else self.started
        steps: dict[str, float] = {}
        if self.heard is not None and self.transcribed is not None:
            steps["stt"] = self.transcribed - self.heard
        what = self.what()
        answered = self.first_words if self.first_words is not None else now
        steps["brain" if what == "brain" else "skill"] = answered - (self.transcribed or self.started)
        if voiced and self.first_words is not None:
            steps["voice"] = now - self.first_words
        try:
            self.speed.add(now - start, steps, what, self.failed)
        except Exception:  # the record must never spoil the reply
            log.warning("Couldn't note the reply's speed", exc_info=True)

    def log_voice(self) -> None:
        self.record(voiced=True)
        now = time.monotonic()
        start = self.heard if self.heard is not None else self.started

        def since(t: float | None) -> str:
            return "-" if t is None else f"{t - start:.1f} s"

        calls = self.calls()
        self.calls_logged = len(calls)
        # arvex/skills/reply_speed.py reads these lines back ("how fast are you today?"); keep them in step.
        log.info("Turn timing (from %s): text %s, reply %s, voice %.1f s%s",
                 "the end of your pause" if self.heard is not None else "your typed message",
                 since(self.transcribed), since(self.first_words), now - start,
                 turn_note(self.router_ms(), self.kind()) + claude_note(calls))

    def log_calls(self) -> None:
        """At the end of the turn: every Claude call, when more came after the voice started (a tool turn whose
        filler spoke first), so the turn's whole count is in the log too (#1962)."""
        calls = self.calls()
        if len(calls) > self.calls_logged:
            log.info("Claude calls this turn: %s", claude_note(calls).removeprefix(", "))


def turn_note(router_ms: int | None, kind: str | None) -> str:
    """", router 12 ms, kind chat": the command router's time and the brain's turn kind, each left out when it
    didn't happen. A number and a label only, never the words (#1962)."""
    router = "" if router_ms is None else f", router {router_ms} ms"
    return router + ("" if kind is None else f", kind {kind}")


def claude_note(calls: list) -> str:
    """", claude 0.9/1.4 s, calls 2": Claude's time to first token for each call of the turn, '-' for a call that
    sent nothing; '' when Claude wasn't asked (#1962)."""
    if not calls:
        return ""
    firsts = "/".join("-" if c is None else f"{c:.1f}" for c in calls)
    return f", claude {firsts} s, calls {len(calls)}"


class VoiceUnavailable(Exception):
    """The voice already failed earlier in this reply, so this sentence wasn't tried."""


@dataclass(frozen=True)
class Event:
    kind: str          # "listen" (hotkey/click), "wake" (wake word), "ask" (typed), "stop", "barge" (talked over
    #                    ARVEX), "notes" (notes hotkey), "notes_end" (time limit or quiet; text is the reason)
    text: str = ""
    confidence: float | None = None  # how sure speech to text was ("wake" with a command); None = not scored
    trigger: str = ""  # for "ask": typed (this PC), remote (phone) or internal (ARVEX's own button), for voice lock
    speaker: SpeakerCheck | None = None  # for "wake" with a command: the voice check started on that segment
    turn: str = ""  # for "ask": the id of a caller waiting for this one turn (the phone's /api/ask), else ""
    brief: bool = False  # for "ask": reply in a sentence or two (a Siri Shortcut speaks the answer)


@dataclass
class Capture:
    """One recorded segment (16 kHz mono float32) and the room's noise level just before it."""

    audio: np.ndarray
    noise_floor: float
