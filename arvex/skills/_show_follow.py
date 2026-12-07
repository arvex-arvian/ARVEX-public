"""The follower's side of the room show (#1719 part C2): `ShowFollower` plays the leader's signed shows on this
PC's screens (DILSHAN) and nothing else. It holds no lights and no desk, so a leader show never plays a scene or
moves the desk here: the leader already does both.

`FollowerLink` hands it each packet that passed the signature, time and nonce checks:
- `show_hello`: answered with this PC's route sha256, runner version and `ready` (its windows have been up for
  `READY_AFTER_S`, so the sand has somewhere to play; the leader may wait for it). Only a hello whose hash and runner
  match ours (`follower_may_play`) is remembered, for 5 s.
- `show_play`: plays only when it names that remembered hello (`re`), which it then uses up, and only while the
  wake show is on. A second copy with the same play id is ignored. The start is relative (`start_in_ms`).
- `show_stop`: ends the show with that play id.
- `show_ping`: answered with `show_pong`, nothing else changes (#1996). `heard_ms` is the last good packet's time.
- `show_dark`: names a fresh hello too, and uses it up; this PC's screens go black for at most `max_ms` while the
  leader lowers the desk (`ShowDark`). `show_sleep` is the same, with no time limit, and it fades to
  black over `fade_ms`.
  `show_undark` with its id ends it; the black waits `UNDARK_S` for the play
  that normally follows, so the desktop doesn't flash between the two, and lifts as that sand starts.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..window_front import arvex_windows
from . import _start_black
from ._show_dark import MAX_DARK_MS, MIN_DARK_MS, ShowDark
from ._show_link import RUNNER, follower_may_play
from ._show_ports import ScreenRunner, Which
from ._show_spawn import spawn as _spawn
from ._show_wire import WINDOW_MS, stamp

log = logging.getLogger("arvex.room_show")

MAX_START_MS = 5000  # a play may start at most this far ahead
STEP_TIMEOUT = 3.0
WINDOWS_S = 8.0  # the black waits this long for ARVEX's own windows, so the desktop never shows through
WINDOWS_POLL_S = 0.1
FADE_MS, MAX_FADE_MS = 6000, 20_000  # the sleep goes slowly black (Dilshan, 24 Nov)
READY_AFTER_S = 3.0  # a new window needs this long to load its page
UNDARK_S = 2.0  # after show_undark the black waits this long for the leader's hello and play


class ShowFollower:
    def __init__(self, screens: ScreenRunner, sha: str | None, on: Callable[[], bool],
                 cue: Callable[[float], Awaitable[None]] | None = None, dark: ShowDark | None = None,
                 wanted: Callable[[], int] = lambda: 1) -> None:
        self._wanted = wanted  # how many ARVEX windows this PC should have: one per route screen
        self.screens, self.sha, self._on, self._cue = screens, sha, on, cue
        self._up_since: float | None = None
        self._hello: tuple[str, int] | None = None  # the accepted hello's nonce and when it came (our clock)
        self.dark = dark
        self._dark_id: str | None = None  # the last dark, so its second copy never blacks again
        self._undark: asyncio.Task | None = None
        self._play_id: str | None = None
        self._task: asyncio.Task | None = None
        self.mode_active: Callable[[], bool] = lambda: False  # game mode on here (#1944): leader shows don't play
        self.heard_ms: int | None = None  # when the leader's last good packet came (our clock), for the face (#1996)

    def on_packet(self, msg: dict[str, Any], now_ms: int) -> dict[str, Any] | None:
        """Handle one good packet; the reply to send back, if any."""
        kind = msg["type"]
        self.heard_ms = now_ms
        if kind == "show_ping":  # never touches the remembered hello, so a ping can't spoil a show about to play
            return stamp({"type": "show_pong", "re": msg["nonce"]}, now_ms)
        if kind == "show_hello":
            return self._hello_from(msg, now_ms)
        if kind == "show_play":
            self._play(msg, now_ms)
        elif kind == "show_stop" and self._play_id is not None and msg.get("id") == self._play_id:
            self._play_id = None
            if self._task is not None and not self._task.done():
                self._task.cancel()  # a child still starting is killed as soon as it exists (SandScreens)
            self._cancel_undark()
            _spawn(self._stop())
        elif kind == "show_stop" and self._dark_id is not None and msg.get("id") == self._dark_id:
            self._cancel_undark()
            _spawn(self._lift())
        elif kind in ("show_dark", "show_sleep"):
            self._go_dark(msg, now_ms, kind == "show_sleep")
        elif kind == "show_undark" and self._dark_id is not None and msg.get("id") == self._dark_id \
                and self._undark is None:
            self._undark = _spawn(self._undark_soon())
        return None

    async def close(self) -> None:
        """End any leader show here; never raises, so "wake show off" and ARVEX closing always go on."""
        self._play_id = self._hello = None
        self._cancel_undark()
        if self._task is not None and not self._task.done():
            self._task.cancel()
        try:
            await self._stop()
        except Exception as exc:  # as RoomShow.stop_screens: log the type, carry on
            log.warning("Room show: the leader's show here would not stop (%s)", type(exc).__name__)

    def _hello_from(self, msg: dict[str, Any], now_ms: int) -> dict[str, Any]:
        sha = msg.get("sha256") if isinstance(msg.get("sha256"), str) else None
        ok = msg.get("runner") == RUNNER and follower_may_play(sha, self.sha)
        self._hello = (msg["nonce"], now_ms) if ok else None
        if not ok:
            log.info("Room show: the leader's route or runner differs from this PC's, so its show won't play here")
        return stamp({"type": "show_hello_ok", "re": msg["nonce"], "sha256": self.sha or "", "runner": RUNNER,
                      "ready": self._ready()},
                     now_ms)

    def _all_up(self) -> bool:
        return len(arvex_windows()) >= max(1, self._wanted())

    def _ready(self) -> bool:
        now = time.monotonic()
        if not self._all_up():
            self._up_since = None
        elif self._up_since is None:
            self._up_since = now
        return self._up_since is not None and now - self._up_since >= READY_AFTER_S

    def _play(self, msg: dict[str, Any], now_ms: int) -> None:
        play_id, show, start = msg.get("id"), msg.get("show"), msg.get("start_in_ms")
        if not isinstance(play_id, str) or not 0 < len(play_id) <= 32 or play_id == self._play_id:
            return  # the second copy of the show already playing
        hello, self._hello = self._hello, None
        if hello is None or msg.get("re") != hello[0] or now_ms - hello[1] > WINDOW_MS:
            log.info("Room show: refused a leader show that didn't follow a matching hello")
            return
        if show not in ("wake", "sleep") or not isinstance(start, int) or isinstance(start, bool) \
                or not 0 <= start <= MAX_START_MS or not self._on() or self.mode_active():
            log.info("Room show: refused a leader show (wake show off, game mode on, or an odd show or start)")
            return
        self._play_id = play_id
        self._cancel_undark()  # this show lifts the black itself, as its sand starts
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = _spawn(self._run("wake" if show == "wake" else "sleep", start))

    def _go_dark(self, msg: dict[str, Any], now_ms: int, sleep: bool = False) -> None:
        dark_id, max_ms = msg.get("id"), None if sleep else msg.get("max_ms")
        if not isinstance(dark_id, str) or not 0 < len(dark_id) <= 32 or dark_id == self._dark_id:
            return  # the second copy, also after its undark
        hello, self._hello = self._hello, None
        if hello is None or msg.get("re") != hello[0] or now_ms - hello[1] > WINDOW_MS:
            log.info("Room show: refused a dark start that didn't follow a matching hello")
            return
        fade = msg.get("fade_ms", FADE_MS) if sleep else 0
        if sleep and (type(fade) is not int or not 0 <= fade <= MAX_FADE_MS):
            fade = FADE_MS  # an odd fade never keeps the screens awake
        fits = sleep or (isinstance(max_ms, int) and not isinstance(max_ms, bool)
                         and MIN_DARK_MS <= max_ms <= MAX_DARK_MS)
        if self.dark is None or not fits or not self._on() or self.mode_active():
            log.info("Room show: refused a dark start (wake show off, game mode on, or an odd length)")
            return
        self._dark_id = dark_id
        self._cancel_undark()
        self.dark.start(max_ms, fade)

    async def _undark_soon(self) -> None:
        await asyncio.sleep(UNDARK_S)
        await self._lift()

    def _cancel_undark(self) -> None:
        task, self._undark = self._undark, None
        if task is not None:
            task.cancel()

    async def _lift(self) -> None:
        if self.dark is not None:
            await self.dark.lift()

    async def _run(self, show: Which, start_in_ms: int) -> None:
        log.info("Room show: playing the leader's %s show (starts in %d ms)", show, start_in_ms)
        try:
            face_in = await asyncio.wait_for(self.screens.play(show, start_in_ms, False), STEP_TIMEOUT)
            if self.dark is not None and self.dark.on:
                await asyncio.sleep(start_in_ms / 1000)
                await self._windows_up()  # ARVEX's pinned windows are under the black by then
                face_in = max(0.0, face_in - start_in_ms / 1000)
        finally:
            await self._lift()  # also when the sand fails: the screens never stay black
            await asyncio.to_thread(_start_black.clear)  # a show without a dark ends the click's black too
        if show == "wake" and self._cue is not None:
            await asyncio.wait_for(self._cue(face_in), STEP_TIMEOUT)  # the face on TOP forms as the sand arrives

    async def _windows_up(self) -> None:
        """A start-up still opening its windows when the leader's sand begins: stay black until they are there."""
        end = asyncio.get_running_loop().time() + WINDOWS_S
        while not await asyncio.to_thread(self._all_up):
            if asyncio.get_running_loop().time() >= end:
                log.info("Room show: no ARVEX windows here after %.0f s; the black lifts anyway", WINDOWS_S)
                return
            await asyncio.sleep(WINDOWS_POLL_S)
        await asyncio.sleep(WINDOWS_POLL_S)

    async def _stop(self) -> None:
        try:
            await asyncio.wait_for(self.screens.stop(), STEP_TIMEOUT)
        finally:
            await self._lift()
