"""Which surface shows the TV board: the TV's screen, the face or a side screen (#84). Moved out of `tvboard.py`
(#1730) as a base class of `TvBoard`, which sets every attribute used here."""

from __future__ import annotations

import asyncio
import logging

from .monitors import Monitor
from .tvboard_text import MONITOR_CACHE_SECONDS, MONITOR_READ_TIMEOUT, PRIVATE_SECONDS, Target

log = logging.getLogger("arvex.tvboard")  # the name its lines had before the split


class TvWhere:
    """`TvBoard`'s "where" methods: reading the TV's screen and picking the surface."""

    # --- where -------------------------------------------------------------
    @property
    def tv(self) -> int | None:
        """The TV's screen number as last read (saved choice, then ARVEX_TV_SCREEN, then the `tv` nickname)."""
        return self._tv

    async def refresh(self, force: bool = False) -> None:
        """Read the TV number and the screens again, at most every 30 s unless `force`. Never raises."""
        if not force and self._fresh():
            return
        async with self._lock:
            if not force and self._fresh():
                return  # read by whoever held the lock
            try:
                self._tv, monitors = await asyncio.wait_for(asyncio.to_thread(self._read), MONITOR_READ_TIMEOUT)
            except Exception as exc:  # noqa: BLE001 - a failed read keeps what was read last time
                log.warning("Couldn't read the screens for the TV (%s).", type(exc).__name__)
                return
            finally:
                self._read_at = self._mono()
            if monitors:
                self._monitors = list(monitors)
            else:
                plan = getattr(self._screens(), "plan", None)
                self._monitors = list(getattr(plan, "monitors", ()) or ())

    def _fresh(self) -> bool:
        return self._read_at is not None and self._mono() - self._read_at < MONITOR_CACHE_SECONDS

    def start(self) -> None:
        """Read the TV once at startup, so a side-screen TV shows job rows before the first alert."""
        self._track(self._sync(), "arvex-tv-start")

    async def _sync(self) -> None:
        await self.refresh()
        self._publish(self.target())

    def _read(self) -> tuple[int | None, list[Monitor]]:
        tv = self._tv_screen()
        return tv, (self._read_monitors() if tv is not None else [])

    def connected(self, number: int) -> bool:
        return any(m.number == number for m in self._monitors)

    def target(self) -> Target | None:
        """"face" when the face is on the TV, "side" when a side screen is, else None (from the last read)."""
        tv = self._tv
        if tv is None:
            return None
        if not self.connected(tv):
            if tv not in self._warned:
                self._warned.add(tv)
                log.warning("The TV is set to screen %d, but that screen isn't connected; no alerts on the TV.", tv)
            return None
        self._warned.discard(tv)  # warn again if it goes missing later
        screens = self._screens()
        face = getattr(getattr(screens, "plan", None), "face", None)
        if face is not None and face.number == tv:
            return "face"
        if getattr(screens, "on", False) and tv in getattr(screens, "by_number", {}):
            return "side"
        return None

    def private(self) -> bool:
        if self.private_forced is not None:
            return self.private_forced
        heard = self._guest_heard_at()
        return heard is not None and self._clock() - heard < PRIVATE_SECONDS
