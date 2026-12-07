"""Alerts and job status on the TV (#84): what the face shows when it, or a side screen, is the TV.

The server picks where to draw. The main face gets `alert`, `alert_dismiss` and `job` messages over the WebSocket;
a side screen has no WebSocket, so it reads the same objects from `/health` under `tv` (`hub.tv`). None of these
messages touch `hub.state`, so the face's state never changes because of an alert.

Text safety: every alert goes through `tv_safe` before it is kept or sent (vault redaction, then long digit runs
and token-like words masked, then cut to 120 characters). While a guest voice was heard in the last 15 minutes,
or after "keep the TV private", the TV gets only "N new alert(s)" and no text. When that flips while cards are up,
the main face gets `alert_dismiss` and then the same card (same `id` and `at`) again in the new form.

Split into `tvboard_text.py`, `tvboard_where.py` and `tvboard_jobs.py` (#1730); moved names are imported back here.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .monitors import Monitor
from .tvboard_jobs import TvJobs
from .tvboard_text import (  # noqa: F401
    _DIGITS,
    _TITLE_SPLIT,
    _TOKEN,
    HOLD_SECONDS,
    MASKED,
    MAX_CARDS,
    MAX_JOB_ROWS,
    MAX_JOBS_KEPT,
    MAX_TITLE,
    MAX_TV_TEXT,
    MONITOR_CACHE_SECONDS,
    MONITOR_READ_TIMEOUT,
    PRIVATE_SECONDS,
    TV_NAME,
    Card,
    JobRow,
    Target,
    _spoken_time,
    configured_tv,
    split_title,
    tv_safe,
)
from .tvboard_where import TvWhere

log = logging.getLogger(__name__)


class TvBoard(TvWhere, TvJobs):
    """The alert cards, the last alert and the job rows for the TV, and which surface shows them."""

    def __init__(self, hub: Any, screens: Callable[[], Any], tv_screen: Callable[[], int | None],
                 read_monitors: Callable[[], list[Monitor]], guest_heard_at: Callable[[], float | None],
                 clock: Callable[[], float] = time.time, mono: Callable[[], float] = time.monotonic) -> None:
        self._hub = hub
        self._screens = screens  # the assistant's Screens, read when needed: the face can move
        self._tv_screen = tv_screen  # may read data/screens.json, so it runs in a thread
        self._read_monitors = read_monitors
        self._guest_heard_at = guest_heard_at
        self._clock = clock
        self._mono = mono
        self.on = True  # "show / stop showing alerts on the TV", this session only
        self.private_forced: bool | None = None  # "keep the TV private" / "show alert text on the TV"; None = auto
        self.cancel_urgent: Callable[[], bool] | None = None  # the notifier's urgent repeat, set by build_notifier
        self._cards: list[Card] = []  # oldest first, at most MAX_CARDS
        self._last: Card | None = None
        self._jobs: dict[str, JobRow] = {}
        self._tv: int | None = None
        self._monitors: list[Monitor] = []
        self._read_at: float | None = None
        self._warned: set[int] = set()
        self._lock = asyncio.Lock()  # one screen read at a time: a second alert waits for it instead of skipping
        self._shown_private: bool | None = None  # how the cards on the TV were last sent
        self._v = 0
        self._tasks: set[asyncio.Task] = set()

    # --- alerts ------------------------------------------------------------
    async def alert(self, text: str, urgent: bool) -> bool:
        """Put one alert on the TV. True if it was shown somewhere. Remembered for "what was that alert?" anyway."""
        safe = tv_safe(text)
        if not safe:
            return False
        title, body = split_title(safe)
        card = Card(secrets.token_hex(4), title, body, self._clock(), urgent)
        self._last = card
        if not self.on:
            return False
        await self.refresh()
        target = self.target()
        if target is None:
            return False
        self._prune()
        await self._resend_if_private_changed(target)
        self._cards.append(card)
        while len(self._cards) > MAX_CARDS:
            # The oldest collapses into the "last alert" line; an urgent one only when all the others are urgent.
            normal = [c for c in self._cards[:-1] if not c.urgent]
            self._cards.remove(normal[0] if normal else self._cards[0])
        if target == "face":
            await self._hub.broadcast(card.message(self.private(), len(self._cards)))
        self._publish(target)
        return True

    async def privacy_changed(self) -> None:
        """"Keep the TV private", or a guest voice: the cards already up lose their text at once. Never raises."""
        try:
            target = self.target()
            if await self._resend_if_private_changed(target):
                self._publish(target)
        except Exception as exc:  # noqa: BLE001 - the next alert or job event tries again
            log.warning("Couldn't update the TV's privacy (%s).", type(exc).__name__)

    def guest_heard(self) -> None:
        """The assistant's hook for a guest turn: runs on the event loop, so the update is scheduled."""
        self._track(self.privacy_changed(), "arvex-tv-private")

    async def _resend_if_private_changed(self, target: Target | None) -> bool:
        """Send the face's cards again when private flipped since they were sent. True if it flipped."""
        private = self.private()
        if private == self._shown_private:
            return False
        self._prune()
        if target == "face":
            for n, card in enumerate(self._cards, 1):  # the face has no "update": take each card down, add it again
                await self._hub.broadcast({"type": "alert_dismiss", "id": card.id})
                await self._hub.broadcast(card.message(private, n))
        self._shown_private = private  # only once sent, so a failed broadcast is tried again next time
        return True

    def _prune(self) -> None:
        now = self._clock()
        self._cards = [c for c in self._cards if c.urgent or now - c.at < HOLD_SECONDS]

    def dismissable(self) -> bool:
        """A card is up that a plain "OK" may dismiss: an urgent one, or one shown in the last 20 s."""
        self._prune()
        return bool(self._cards)

    async def dismiss(self, alert_id: str | None = None, urgent_only: bool = False) -> bool:
        """Take a card down (the newest when no id). Dismissing an urgent card also stops its phone repeats."""
        self._prune()
        cards = [c for c in self._cards if (alert_id is None or c.id == alert_id) and (c.urgent or not urgent_only)]
        if not cards:
            return False
        card = cards[-1]
        self._cards.remove(card)
        if card.urgent and self.cancel_urgent is not None:
            try:
                self.cancel_urgent()
            except Exception as exc:  # noqa: BLE001 - the card is down either way
                log.warning("Couldn't stop the urgent alert repeats (%s).", type(exc).__name__)
        target = self.target()
        if target == "face":
            await self._hub.broadcast({"type": "alert_dismiss", "id": card.id})
        self._publish(target)
        return True

    async def set_on(self, on: bool) -> None:
        """"Show / stop showing alerts on the TV". Off takes the cards down too (the phone repeats carry on)."""
        self.on = on
        if on or not self._cards:
            return
        cards, self._cards = self._cards, []
        target = self.target()
        if target == "face":
            for card in cards:
                await self._hub.broadcast({"type": "alert_dismiss", "id": card.id})
        self._publish(target)

    def last(self) -> str | None:
        """"At 9:04: CI failed. arvex main, tests red." for the newest alert today, or None."""
        card = self._last
        if card is None or datetime.fromtimestamp(card.at).date() != datetime.fromtimestamp(self._clock()).date():
            return None
        said = card.text.replace(":", ",")
        if card.title == "ARVEX":
            return f"At {_spoken_time(card.at)}: {said}"
        return f"At {_spoken_time(card.at)}: {card.title}. {said}"

    async def on_face_message(self, message: dict) -> None:
        """The face's A key: {"type": "alert_dismiss", "id": ...} from the main face."""
        if message.get("type") != "alert_dismiss":
            return
        alert_id = message.get("id")
        if isinstance(alert_id, str):  # no id, or not a string: ignored, never "the newest card"
            await self.dismiss(alert_id)


def board_of(notifier: Any) -> TvBoard | None:
    """The TV board behind the notifier's `face` channel, or None (no notifier, or tests)."""
    channel = getattr(notifier, "channels", {}).get("face") if notifier is not None else None
    board = getattr(channel, "board", None)
    return board if isinstance(board, TvBoard) else None
