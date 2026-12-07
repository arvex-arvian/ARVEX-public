"""The PC side of the muscle-signal switch (#2191, after #1933): a UDP listener that turns the sensor board's signed
level stream (`emg_wire`) into "single" and "double" gestures (`emg_switch.Switch`). Off by default.

- Binds `ARVEX_EMG_BIND:ARVEX_EMG_PORT` only (never `0.0.0.0`), and only between `start()` and `stop()`.
- Every packet goes through `open_packet`; a dropped one is counted, with at most one info line a minute.
- Sample times come from the board's own count (100 a second), not from when packets land, so network jitter never
  stretches or shortens a clench. A new boot starts a fresh gesture state with the same levels. A skipped seq
  (lost packets) moves the clock past `LINK_GAP`, so a half-seen gesture is forgotten: two clenches with lost
  packets between them never squeeze into a "double".
- Boot and seq are saved in `data/emg_stream.json` (`StreamState`), so recorded packets stay dropped after a restart.
- `muted` (set while ARVEX speaks) ignores the signal, as `Switch` does.
- What a gesture does is the owner's choice (#1933): `on_gesture` gets "single" or "double", nothing more.
  No level is kept or logged, and nothing leaves the PC.

Sockets come from `endpoint` (asyncio's datagram endpoint), so tests use a fake network and no port is opened.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .emg_switch import LINK_GAP, Switch
from .emg_wire import STATE_PATH, EmgSettings, StreamState, emg_settings, open_packet
from .skills._show_udp import Endpoint, udp_endpoint

log = logging.getLogger("arvex.emg_switch")

RATE = 100.0  # samples a second from the board
NOTE_EVERY = 60.0


class _Inbox(asyncio.DatagramProtocol):
    def __init__(self, got: Callable[[bytes, tuple[Any, ...]], None]) -> None:
        self._got = got

    def datagram_received(self, data: bytes, addr: tuple[Any, ...]) -> None:
        self._got(data, addr)

    def error_received(self, exc: Exception) -> None:
        log.debug("EMG switch: socket error (%s)", type(exc).__name__)


class EmgListener:
    def __init__(self, cfg: EmgSettings, on_gesture: Callable[[str], None], endpoint: Endpoint | None = None,
                 clock: Callable[[], float] = time.monotonic, state_path: Path | None = None) -> None:
        self.cfg, self._on_gesture, self._endpoint, self._clock = cfg, on_gesture, endpoint or udp_endpoint, clock
        self._state = StreamState(state_path)
        self._switch = Switch(cfg.levels)
        self._samples = 0
        self._transport: Any = None
        self.dropped: dict[str, int] = {}
        self._noted = -NOTE_EVERY

    @property
    def muted(self) -> bool:
        return self._switch.muted

    @muted.setter
    def muted(self, value: bool) -> None:
        self._switch.muted = value

    @property
    def listening(self) -> bool:
        return self._transport is not None

    async def start(self) -> None:
        """Open the socket. Raises OSError when it can't (ARVEX_EMG_BIND isn't this PC's, or the port is taken)."""
        if self._transport is None:
            self._transport, _ = await self._endpoint(lambda: _Inbox(self.got), (self.cfg.bind, self.cfg.port))
            log.info("EMG switch: listening on the home network for the sensor board")

    def stop(self) -> None:
        transport, self._transport = self._transport, None
        if transport is not None:
            transport.close()

    def got(self, data: bytes, addr: tuple[Any, ...]) -> None:
        last_seq = self._state.seq
        levels, why = open_packet(data, str(addr[0]), self.cfg, self._state)
        if levels is None:
            return self._drop(why)
        if why == "new boot":
            muted, self._switch, self._samples = self._switch.muted, Switch(self.cfg.levels), 0
            self._switch.muted = muted
        elif self._state.seq != last_seq + 1:
            self._samples += int(LINK_GAP * RATE) + 1  # packets were lost: time went on, so the Switch sees a gap
        for level in levels:
            self._samples += 1
            for gesture in self._switch.update(level, self._samples / RATE):
                self._tell(gesture)

    def _tell(self, gesture: str) -> None:
        log.info("EMG switch: %s clench", gesture)
        try:
            self._on_gesture(gesture)
        except Exception as exc:  # noqa: BLE001 - one bad handler never stops the switch
            log.warning("EMG switch: the %s gesture's action failed (%s)", gesture, type(exc).__name__)

    def _drop(self, why: str) -> None:
        self.dropped[why] = self.dropped.get(why, 0) + 1
        now = self._clock()
        if now - self._noted >= NOTE_EVERY:
            self._noted = now
            log.info("EMG switch: dropped packets so far: %s", dict(sorted(self.dropped.items())))


def listener_from_env(on_gesture: Callable[[str], None], env: Any = None,
                      endpoint: Endpoint | None = None, state_path: Path | None = STATE_PATH) -> EmgListener | None:
    """A listener when ARVEX_EMG_SWITCH is on and its settings are good; None (and one warning naming the setting
    when it is on but wrong) otherwise."""
    cfg, why = emg_settings(os.environ if env is None else env)
    if cfg is None:
        if why:
            log.warning("EMG switch is on but not started: %s", why)
        return None
    return EmgListener(cfg, on_gesture, endpoint, state_path=state_path)
