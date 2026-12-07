"""Bridge between the assistant and the browser face: state, transcripts, mic level and audio.

`UIHub` keeps its state and the list card here (tests patch this module's `time`). Its connections and playback
live in `hub_clients.py`, its plain messages in `hub_sends.py` and the phone's turn results in `hub_turns.py`
(#1731); every name is imported back here.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import numpy as np

from .hub_call import HubCall
from .hub_clients import HubClients, MessageHandler, Watcher  # noqa: F401
from .hub_sends import HubSends
from .hub_turns import TurnResult, TurnResults  # noqa: F401

log = logging.getLogger(__name__)

IDLE, LISTENING, THINKING, SPEAKING, NOTES = "idle", "listening", "thinking", "speaking", "notes"
SLEEPING = "sleeping"  # dimmed face; only the wake word, hotkey, a click or typing wakes ARVEX
STATES = (IDLE, LISTENING, THINKING, SPEAKING, NOTES, SLEEPING)
PANELS = ("memory", "gate")  # the side panels on the face, one at a time: memory page (#95), voice gate (#898)
LIST_CARD_SECONDS = 15.0  # the face hides the list card 12 s after it shows or speech ends; a margin for Esc and lag


class UIHub(HubClients, HubSends, HubCall):
    def __init__(self) -> None:
        self.turns = TurnResults()
        self.clients: set = set()
        self.state = IDLE
        self.detail = ""
        self.paused = False  # tools paused (the kill switch); the face shows a small indicator
        self.notes: dict | None = None  # the open notes session as the face sees it (None: no session)
        self.enrol: dict | None = None  # the voice enrolment screen's last message (None: closed); a reload restores it
        # Set by the enrolment while it waits for a dropped WAV: takes the audio, says whether it was accepted.
        self.enrol_upload: Callable[[np.ndarray], Awaitable[bool]] | None = None
        # Set by the Claude Code watcher skill (#65): the route hands it (event, folder name) after the token check.
        self.claude_hook: Callable[[str, str], Awaitable[None]] | None = None
        self.claude_hook_auth: Callable[[str | None], bool] | None = None  # constant-time token check
        self.air: dict | None = None  # Air Control's last message while it runs (None: off); a reload restores the pill
        self.guide: dict | None = None  # the card of a guided session as the face sees it (None: no card)
        self.call: dict | None = None  # the call card (#1358, hub_call.py); the hello restores it
        # The listing images on a side screen (#864), as /health shows them: {"screen", "title", "v", "images"}.
        # `shop_dir` and `shop_root` are set with it by the shop skill, never from a request: the image route
        # serves only the fixed file names from `shop_dir`, and only while it sits under `shop_root`.
        self.shop_view: dict | None = None
        # The TV's alert cards and job rows (#84) while a side screen is the TV, as /health shows them. Set only by
        # arvex.tvboard, from alert text it has already cut and masked; None when no side screen is the TV.
        self.tv: dict | None = None
        self.panel: str | None = None  # the side panel the face shows (one of PANELS), so "close that" finds it
        self._list_at: float | None = None  # list card shown or speech last ended, by monotonic(); None when hidden
        self._list_turn = False  # the card was up when this turn's request was heard, so its skill still sees it
        self.shop_dir: Path | None = None
        self.shop_root: Path | None = None
        # The last daily log search (#1120), in RAM only, for GET /api/daylog/last. Never sent over the WebSocket.
        self.daylog_last: list[dict] | None = None
        self.clips: dict[str, bytes] = {}
        self.sand_hold = False  # the side screens stay black until the wake show's sand (#2010)
        self.sand: dict | None = None  # the last sand sweep on waking, for the side screens (they ask /health)
        self._played: dict[str, asyncio.Future] = {}
        self.playing_clip: str | None = None  # the clip play() is waiting on, so a late "playing" can be told apart
        self._handlers: list[MessageHandler] = []
        self._watchers: list[Watcher] = []  # see every broadcast without counting as a face (the iPhone app)
        self.connected = asyncio.Event()

    @property
    def notes_active(self) -> bool:
        """A notes session is open (also while ARVEX speaks, or it is paused)."""
        return self.notes is not None

    async def set_state(self, state: str, detail: str = "") -> None:
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        self._follow_list_card(state, detail)
        self.state, self.detail = state, detail
        log.debug("state -> %s %s", state, detail)
        await self.broadcast({"type": "state", "state": state, "detail": detail})

    async def send_list(self, name: str, items: list[dict], changed: str | None = None, *, kind: str | None = None,
                        label: str | None = None, ref: float | None = None, note: str | None = None,
                        slow: bool = False) -> None:
        """Show a list on the face: ``items`` are ``{"text", "done"}``; ``changed`` is the item just added or ticked.

        ``kind="bars"`` draws a small bar chart instead (#788): ``items`` are ``{"text", "value", "today"}``, ``label``
        is the line above the title, ``ref`` the value the dashed tick marks, ``note`` the footer and ``slow`` starts
        it with "Slower than usual". A plain list leaves them out, so its message is unchanged."""
        self._list_at = time.monotonic()
        message: dict = {"type": "list", "name": name, "items": items, "changed": changed}
        if kind is not None:
            message.update(kind=kind, label=label, ref=ref, note=note, slow=slow)
        await self.broadcast(message)

    @property
    def list_view(self) -> bool:
        """True while the face shows the list card, as far as the backend can tell (the face also hides it itself).

        Hearing a request hides the card on the face, but that turn's skill must still see it ("hide that"), so this
        stays true until the turn moves on to speaking, idle or another listen."""
        if self._list_turn:
            return True
        if self._list_at is None:
            return False
        return self.state == SPEAKING or time.monotonic() - self._list_at < LIST_CARD_SECONDS

    def _follow_list_card(self, state: str, detail: str) -> None:
        """Clear `list_view` on the same state changes that hide the card on the face (onState in web/list-card.js)."""
        fresh = state == LISTENING and detail != "follow-up"  # wake, hotkey or barge-in: a new turn
        if state != THINKING and not fresh:
            self._list_turn = False  # the turn that heard the request has moved on
        if self._list_at is None:
            return
        was = (self.state, self.detail)
        heard = was[0] == LISTENING or was == (THINKING, "transcribing")
        if (fresh and not (was[0] == LISTENING and was[1] != "follow-up")) or (
                state == THINKING and detail != "transcribing" and heard):  # or the follow-up heard a new request
            self._list_turn = self.list_view  # only if it was still up (not timed out) when the turn began
            self._list_at = None
        elif was[0] == SPEAKING and state != SPEAKING:
            self._list_at = time.monotonic()  # the face's clock restarts when speech ends

    async def hide_list(self) -> None:
        self._list_at = None
        self._list_turn = False
        await self.broadcast({"type": "list", "hide": True})

    def note_panel(self, name: str, open_: bool) -> None:
        """Remember a panel opening or closing. They share a spot, so opening one replaces the other."""
        if name not in PANELS:
            return
        if open_:
            self.panel = name
        elif self.panel == name:
            self.panel = None

    async def set_panel(self, name: str, open_: bool) -> None:
        """Open or close a side panel on the face (one of PANELS). Carries no personal data."""
        self.note_panel(name, open_)
        await self.broadcast({"type": "panel", "name": name, "open": open_})
