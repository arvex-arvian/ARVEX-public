"""The browser skill's links to the rest of ARVEX: its window pool, screens, face, voice and jobs (#1745: moved from
browser.py)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ..browser import BrowserPool, BrowserSession
from ..screens import load_saved_browser, load_saved_face


class BrowserLinksMixin:
    """BrowserSkill's pool connections, moved here verbatim (#1745)."""

    # The pool's connections to the rest of ARVEX. All read the assistant when needed, because it doesn't exist yet
    # when skills start.

    def _make_pool(self, session: BrowserSession, connector) -> BrowserPool:
        return BrowserPool(session.sites, connector, spot=self._spot, primary=session, screens=self._screens,
                           face=self._face, say=self._say, start_job=self._start_job)

    def _spot(self, number: int) -> tuple[int, int] | None:
        return _screen_spot(number, self._order)

    def _first_spot(self) -> tuple[int, int] | None:
        """Where Chrome's first window goes when it starts: the first browser screen, else ARVEX_BROWSER_SCREEN."""
        listed = self.pool.screen_list() if self.pool is not None else []
        number = listed[0] if listed else self._env_screen
        return _screen_spot(number, self._order)

    def _screens(self) -> list[int]:
        if self._chosen is not None:
            return self._chosen
        listed = load_saved_browser(self._saved)
        if listed:
            return listed
        return [self._env_screen] if self._env_screen > 0 else []

    def _face(self) -> int | None:
        plan = getattr(getattr(getattr(self._ctx, "assistant", None), "screens", None), "plan", None)
        face = getattr(getattr(plan, "face", None), "number", None)
        if isinstance(face, int):
            return face
        saved = load_saved_face(self._saved)
        if saved is not None:
            return saved
        configured = str(getattr(getattr(self._ctx, "settings", None), "face_screen", "") or "")
        return int(configured) if configured.isdecimal() else None

    async def _say(self, line: str) -> bool:
        say = getattr(getattr(self._ctx, "assistant", None), "say", None)
        return bool(await say(line)) if callable(say) else False

    def _start_job(self, label: str, func: Callable[[], Awaitable[object]]) -> str:
        """A background fill as a job, so the kill switch (`jobs.cancel_all`) stops it with everything else."""
        jobs = getattr(getattr(self._ctx, "assistant", None), "jobs", None)
        if jobs is not None:
            return jobs.start_task(label, func)
        task = asyncio.create_task(func(), name="arvex-browser-fill")
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return ""

    def _monitor_numbers(self) -> list[int]:
        """The screens that exist, numbered like Windows Settings. Empty when they can't be read."""
        from ..monitors import list_monitors, renumber
        from ..screens import parse_order

        return sorted(m.number for m in renumber(list_monitors(), parse_order(self._order)))


def _screen_spot(number: int, order: str) -> tuple[int, int] | None:
    """Top-left of screen `number` for the new Chrome window, or None to let Chrome choose."""
    if number <= 0:
        return None
    from ..monitors import list_monitors, renumber, screen_by_number, window_box
    from ..screens import parse_order

    monitors = renumber(list_monitors(), parse_order(order))
    monitor = screen_by_number(monitors, number)
    if monitor is None:
        return None
    x, y, _, _ = window_box(monitor, monitors)
    return x, y
