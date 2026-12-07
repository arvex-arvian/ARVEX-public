"""The Hisense TV through a Google TV Streamer on its HDMI (#1015), as a `TvAdapter`.

The Streamer speaks the Android TV Remote protocol (v2) on the home network, after a one-time pairing (the TV shows a
code, Dilshan types it: `python -m arvex.skills._tv_google pair`); the certificate is kept in the data folder. ARVEX
opens YouTube and Netflix, pauses and plays, sets volume and mute, and powers the TV on and off. Nothing leaves the
home network: `ARVEX_TV_HOST` must be on the LAN, as for the Hisense itself.

Every action is one connection (read the state, send the keys picked from it) inside `tv.CALL_TIMEOUT`, one at a time.
The protocol is the free `androidtvremote2` package (`requirements-googletv.txt`), imported only when
`ARVEX_TV_KIND=googletv`; tests pass a fake remote or a fake package, so they never touch a network.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from typing import Protocol

from . import tv
from ._tv_base import NO_ANSWER, NO_VOLUME, App, TvUnavailable, lan_host

CERT, KEY = "googletv-cert.pem", "googletv-key.pem"
LINKS = {"YouTube": "https://www.youtube.com", "Netflix": "https://www.netflix.com/title"}  # opens the app itself
NOT_PAIRED = "The TV streamer isn't paired yet."
NEEDS_PACKAGE = "Google TV control needs one setup step, see the TV guide."
MAX_STEPS = 50  # volume keys in one action
KEY_GAP = 0.02  # seconds between keys, so they go out in order and the time limit can stop a long run


@dataclass(frozen=True)
class State:
    on: bool
    level: int | None  # volume percent, None when the Streamer doesn't report it
    muted: bool


Plan = Callable[[State], list[str]]  # Android key code names, such as "POWER" or "MEDIA_PAUSE"


def _nothing(state: State) -> list[str]:
    return []


class Remote(Protocol):
    """What the adapter needs from the Streamer. Blocking: the tools call it with asyncio.to_thread."""

    def press(self, plan: Plan) -> State: ...  # one connection: read the state, send plan(state)'s keys
    def open(self, link: str) -> None: ...


class GoogleTvAdapter:
    def __init__(self, remote: Remote) -> None:
        self.remote = remote
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """One action at a time, waited for at most one TV action."""
        if not self._lock.acquire(timeout=tv.CALL_TIMEOUT):
            raise TvUnavailable(NO_ANSWER)
        try:
            yield
        finally:
            self._lock.release()

    def _press(self, plan: Plan) -> State:
        with self._locked():
            return self.remote.press(plan)

    def wake(self) -> None:
        self._press(lambda s: [] if s.on else ["POWER"])

    def is_on(self) -> bool:
        return self._press(_nothing).on

    def power_off(self) -> None:
        self._press(lambda s: ["POWER"] if s.on else [])

    def pause(self) -> None:
        self._press(lambda s: ["MEDIA_PAUSE"])  # never the toggle: pausing twice must not play

    def play(self) -> None:
        self._press(lambda s: ["MEDIA_PLAY"])

    def launch(self, app: App) -> None:
        with self._locked():
            self.remote.open(LINKS[app])

    def volume(self) -> tuple[int, bool]:
        state = self._press(_nothing)
        if state.level is None:
            raise TvUnavailable(NO_VOLUME)
        return state.level, state.muted

    def set_volume(self, percent: int) -> None:
        self.change_volume(lambda level: percent)

    def change_volume(self, target: Callable[[int], int | None]) -> int | None:
        """Read the level and step towards `target(level)` on one connection (no 'set to' in the protocol)."""
        new: int | None = None

        def steps(state: State) -> list[str]:
            nonlocal new
            if state.level is None:
                raise TvUnavailable(NO_VOLUME)
            new = target(state.level)
            if new is None:
                return []
            n = round((new - state.level) / 2)  # a Google TV volume step is about 2 points
            return ["VOLUME_UP" if n > 0 else "VOLUME_DOWN"] * min(abs(n), MAX_STEPS)

        self._press(steps)
        return new

    def set_mute(self, muted: bool) -> None:
        self._press(lambda s: ["VOLUME_MUTE"] if s.muted != muted else [])


class AndroidTvRemote:
    """The real remote: one short connection per action, in this worker thread's own event loop."""

    def __init__(self, host: IPv4Address, data: Path) -> None:
        self.host, self.cert, self.key_file = str(host), data / CERT, data / KEY

    def _run(self, work):
        try:
            import androidtvremote2 as lib
        except ImportError as exc:
            raise TvUnavailable(NEEDS_PACKAGE) from exc
        if not self.cert.is_file():
            raise TvUnavailable(NOT_PAIRED)

        async def go():
            remote = lib.AndroidTVRemote("ARVEX", str(self.cert), str(self.key_file), self.host)
            await remote.async_connect()
            try:
                return await work(remote)
            finally:
                remote.disconnect()

        try:  # connect and keys together inside one limit, so the thread never lingers after the answer
            return asyncio.run(asyncio.wait_for(go(), tv.CALL_TIMEOUT))
        except lib.InvalidAuth:
            raise TvUnavailable(NOT_PAIRED) from None  # the Streamer forgot the pairing
        except (lib.CannotConnect, lib.ConnectionClosed, asyncio.TimeoutError, OSError):
            raise TvUnavailable(NO_ANSWER) from None

    def press(self, plan: Plan) -> State:
        async def work(remote) -> State:
            info = remote.volume_info
            level = round(100 * (info.get("level") or 0) / (info.get("max") or 100)) if info else None
            state = State(bool(remote.is_on), level, bool(info and info.get("muted")))
            for code in plan(state):
                remote.send_key_command(code)
                await asyncio.sleep(KEY_GAP)
            return state

        return self._run(work)

    def open(self, link: str) -> None:
        async def work(remote) -> None:
            remote.send_launch_app_command(link)

        self._run(work)


async def pair(host: IPv4Address, data: Path, ask=input) -> None:  # pragma: no cover  (the one-time pairing, by hand)
    from androidtvremote2 import AndroidTVRemote

    data.mkdir(parents=True, exist_ok=True)
    remote = AndroidTVRemote("ARVEX", str(data / CERT), str(data / KEY), str(host))
    await remote.async_generate_cert_if_missing()
    await remote.async_start_pairing()
    await remote.async_finish_pairing(ask("Type the code the TV shows: ").strip())
    print("Paired. Set ARVEX_TV_KIND=googletv and restart ARVEX.")


def main(argv: list[str]) -> int:
    """`pair <address>`: the address must be on the home network, and the pairing goes where ARVEX reads it."""
    if len(argv) != 2 or argv[0] != "pair":
        print("python -m arvex.skills._tv_google pair <the Streamer's address>")
        return 2
    host = lan_host(argv[1])
    if host is None:
        print("That isn't an IPv4 address on the home network (10.x, 172.16-31.x, 192.168.x).")
        return 2
    from ..config import Settings

    asyncio.run(pair(host, Path(Settings.from_env().db_path).parent))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
