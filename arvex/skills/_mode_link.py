"""Game mode on both laptops (#1944 part 2): the PC that hears "game mode" or "game mode off" tells the other one
over the room show's signed link (`_show_wire`, the PC's shared `LinkInbox`), so all five side screens go black and
the desk goes to M2 whichever PC heard it. Same key, peer check, 5 s window and nonces as the show; no new port.

Every message is stamped and sealed and sent twice, 100 ms apart, from this PC's inbox to the other's:
- `mode_set` {mode, on, desk, id}: applied once (each copy has its own nonce, so the `id` drops the second copy) and
  answered once with `mode_ok` {re, on, black, black_ms}. `desk` is true only when the hearing PC's voice lock let
  a desk press through; the receiver then taps only if it owns the desk (`ModeDesk`'s own gates).
- `mode_stop` {mode, id}: the desk owner halts game mode's desk move, answered with `mode_ok` {re, stopped}.
- `mode_ok` only ends the sender's wait (a log line, or a stop's answer).

No echo: a received message is applied through `on_set` / `on_stop`, which never send; only `GameModeSkill.run`
and `stop_now` send. The receiver never speaks. A new `mode_set` within 300 ms of the last one is ignored.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from ._show_desk import STOP_WINDOW
from ._show_udp import LinkInbox, now_ms
from ._show_wire import stamp

log = logging.getLogger("arvex.game_mode")

COPY_GAP_S = 0.1
REPLY_S = 1.0  # no mode_ok by then: the log says the other laptop wasn't reached
STOP_REPLY_S = 0.5
SEEN_CAP, SEEN_MS = 32, 10_000  # ids of the messages already applied, so a second copy does nothing
MIN_SET_MS = 300
QUIET_S = 2.0  # this PC took the same state from the other one this recently: it doesn't send it back
HOLD = "mode"
RETRY_S = (2.0, 5.0, 15.0, 30.0, 60.0)  # the inbox couldn't open (no tailnet address yet): try again after these

OnSet = Callable[[bool, bool], Awaitable[int]]  # (on, desk) -> how many screens are black here
OnStop = Callable[[], Awaitable["bool | None"]]


class ModePeer:
    def __init__(self, inbox: LinkInbox, on_set: OnSet, on_stop: OnStop, clock: Callable[[], int] = now_ms,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self.inbox, self._on_set, self._on_stop, self._clock, self._mono = inbox, on_set, on_stop, clock, mono
        self._seen: OrderedDict[str, int] = OrderedDict()
        self._waits: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._last_set_ms: int | None = None
        self._last_on: float | None = None  # an "on" with a desk move last went across: a stop may be for it
        self._applied: tuple[bool, float] | None = None  # the last state taken from the other PC, and when
        self._jobs: set[asyncio.Task] = set()
        self._closed = False
        inbox.route("mode_", self.handle)

    async def start(self) -> bool:
        return await self.inbox.hold(HOLD)

    async def keep_open(self) -> None:
        """Listen from the start, and keep trying (the last gap repeats) while the port can't open: ARVEX may start at
        sign-in before Tailscale has its 100.x address, and the other PC's messages must still get here later."""
        tries = 0
        while not self._closed and not await self.start():
            await asyncio.sleep(RETRY_S[min(tries, len(RETRY_S) - 1)])
            tries += 1

    def send_set(self, on: bool, desk: bool) -> None:
        """Tell the other PC; the first copy is out before this returns, ahead of this PC's own screens and desk."""
        msg = {"type": "mode_set", "mode": "game", "on": on, "desk": desk and on, "id": secrets.token_hex(6)}
        self._applied = None  # this PC's own say now: the quiet time is only for a state taken from the other PC
        began = time.perf_counter()
        answer = self._send(msg)
        if answer is not None:
            if msg["desk"]:  # only a desk move the other PC was asked for can need a stop there
                self._last_on = self._mono()
            self._spawn(self._note(msg, answer, began))

    def from_peer_lately(self, on: bool) -> bool:
        return self._applied is not None and self._applied[0] == on and self._mono() - self._applied[1] < QUIET_S

    async def send_stop(self) -> bool | None:
        """Ask the desk owner to stop game mode's move: None when no game mode move can be under way, else whether
        it stopped (False also when no answer came)."""
        if self._last_on is None or self._mono() - self._last_on > STOP_WINDOW:
            return None
        msg = {"type": "mode_stop", "mode": "game", "id": secrets.token_hex(6)}
        answer = self._send(msg)
        reply = None if answer is None else await self._wait(msg["id"], answer, STOP_REPLY_S)
        if reply is None:
            log.info("Game mode: the other laptop didn't answer the desk stop")
            return False
        stopped = reply.get("stopped")
        return stopped if stopped is None or isinstance(stopped, bool) else False

    def handle(self, msg: dict[str, Any], now: int) -> None:
        """The inbox's `mode_` route: a good packet from the other PC. Never sends a `mode_set` or `mode_stop`."""
        kind, mid = msg["type"], msg.get("id")
        if kind == "mode_ok":
            answer = self._waits.get(msg["re"]) if isinstance(msg.get("re"), str) else None
            if answer is not None and not answer.done():
                answer.set_result(msg)
            return None
        if msg.get("mode") != "game" or not isinstance(mid, str) or not 0 < len(mid) <= 32:
            log.info("Game mode: dropped an odd message from the other laptop")
            return None
        if not self._first(mid, now):
            return None  # the second copy
        if kind == "mode_stop":
            self._spawn(self._stop(mid))
            return None
        on, desk = msg.get("on"), msg.get("desk")
        if type(on) is not bool or type(desk) is not bool:
            log.info("Game mode: dropped an odd message from the other laptop")
            return None
        if self._last_set_ms is not None and 0 <= now - self._last_set_ms < MIN_SET_MS:
            log.info("Game mode: ignored a second on or off from the other laptop within %d ms", MIN_SET_MS)
            return None
        self._last_set_ms, self._applied = now, (on, self._mono())
        if on and desk:
            self._last_on = self._mono()
        self._spawn(self._apply(mid, on, desk))
        return None

    async def close(self) -> None:
        self._closed = True
        self.inbox.release(HOLD)
        for job in list(self._jobs):
            job.cancel()
        for answer in self._waits.values():
            answer.cancel()

    def _send(self, msg: dict[str, Any]) -> asyncio.Future[dict[str, Any]] | None:
        if not self.inbox.send([stamp(msg, self._clock())]):
            log.info("Game mode: the other laptop wasn't reached (this PC's link isn't open)")
            return None
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waits[msg["id"]] = answer
        self._spawn(self._second_copy(msg))
        return answer

    async def _second_copy(self, msg: dict[str, Any]) -> None:
        await asyncio.sleep(COPY_GAP_S)
        self.inbox.send([stamp(msg, self._clock())])

    async def _wait(self, mid: str, answer: asyncio.Future[dict[str, Any]], timeout: float) -> dict[str, Any] | None:
        try:
            return await asyncio.wait_for(answer, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self._waits.pop(mid, None)

    async def _note(self, msg: dict[str, Any], answer: asyncio.Future[dict[str, Any]], began: float) -> None:
        reply = await self._wait(msg["id"], answer, REPLY_S)
        if reply is None:
            log.info("Game mode: the other laptop wasn't reached (no answer within %.0f s)", REPLY_S)
            return
        rtt = (time.perf_counter() - began) * 1000
        black, black_ms = _count(reply.get("black")), _count(reply.get("black_ms"))
        log.info("Game mode %s on the other laptop: %d screens black about %d ms after the command (round trip %d ms)",
                 "on" if msg["on"] else "off", black, rtt / 2 + black_ms, rtt)

    def _first(self, mid: str, now: int) -> bool:
        for old in [i for i, until in self._seen.items() if until < now]:
            del self._seen[old]
        if mid in self._seen:
            return False
        self._seen[mid] = now + SEEN_MS
        while len(self._seen) > SEEN_CAP:
            self._seen.popitem(last=False)
        return True

    async def _apply(self, mid: str, on: bool, desk: bool) -> None:
        began = time.perf_counter()
        black = await self._on_set(on, desk and on)
        self.inbox.send([stamp({"type": "mode_ok", "re": mid, "on": on, "black": black,
                                "black_ms": round((time.perf_counter() - began) * 1000)}, self._clock())])

    async def _stop(self, mid: str) -> None:
        stopped = await self._on_stop()
        self.inbox.send([stamp({"type": "mode_ok", "re": mid, "stopped": stopped}, self._clock())])

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(coro, name="arvex-game-mode-link")
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        task.add_done_callback(_log_failure)


def _count(value: Any) -> int:
    return value if type(value) is int and 0 <= value < 100_000 else 0


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Game mode: a step with the other laptop failed (%s)", type(task.exception()).__name__)
