"""A meeting-notes session: when it started, whether it is paused, and when it must end.

This holds the session and its clocks only. Capturing audio, transcripts and the summary
come in later tickets (see docs/design/meeting-notes.md). The clock is passed in so tests
can move time without sleeping.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

NOTES_SILENCE_SECONDS = 600.0  # ten quiet minutes end a session (fixed, not a setting)

END_STOPPED, END_TIME_LIMIT, END_SILENCE = "stopped", "time_limit", "silence"

# What ARVEX says. One short sentence each, no markdown, no numbers that depend on settings.
LINE_START = "Taking notes now."
LINE_STOP = "Stopped taking notes."
LINE_PAUSED = "Paused."
LINE_RESUMED = "Notes resumed."
LINE_ALREADY_ON = "Already taking notes."
LINE_ALREADY_PAUSED = "Already paused."
LINE_ALREADY_RUNNING = "Notes are already running."
LINE_NOT_ON = "I'm not taking notes."
LINE_OFF = "Notes are switched off."
END_LINES = {
    END_STOPPED: LINE_STOP,
    END_TIME_LIMIT: "Stopped taking notes, the time limit was reached.",
    END_SILENCE: "Stopped taking notes, it was quiet for ten minutes.",
}


def start_line(topic: str) -> str:
    return f"Taking notes on {topic}." if topic else LINE_START


@dataclass
class NotesSession:
    topic: str  # already cleaned to plain words; still treated as untrusted text
    max_seconds: float
    clock: Callable[[], float] = time.monotonic
    silence_seconds: float = NOTES_SILENCE_SECONDS
    paused: bool = False
    started_at: float = field(init=False)
    last_heard: float = field(init=False)
    paused_total: float = field(init=False, default=0.0)  # seconds spent in earlier pauses
    paused_at: float | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.started_at = self.last_heard = self.clock()

    def heard(self) -> None:
        """Speech was heard in the room, so the quiet clock starts again."""
        self.last_heard = self.clock()

    def pause(self) -> None:
        if not self.paused:
            self.paused_at = self.clock()
        self.paused = True

    def resume(self) -> None:
        if self.paused_at is not None:
            self.paused_total += self.clock() - self.paused_at
            self.paused_at = None
        self.paused = False
        self.last_heard = self.clock()  # silence time does not run while paused

    def elapsed(self) -> float:
        """Seconds recorded so far: the time since the start, not counting pauses."""
        now = self.paused_at if self.paused_at is not None else self.clock()
        return max(0.0, now - self.started_at - self.paused_total)

    def expired(self) -> str | None:
        """END_TIME_LIMIT or END_SILENCE if the session must end now, else None.

        The time limit also runs while paused; the quiet clock does not.
        """
        now = self.clock()
        if now - self.started_at >= self.max_seconds:
            return END_TIME_LIMIT
        if not self.paused and now - self.last_heard >= self.silence_seconds:
            return END_SILENCE
        return None
