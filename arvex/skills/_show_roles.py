"""Which part this PC plays in the room show (#1719 part C2), from `ARVEX_SHOW_ROLE`:

- blank: solo on this PC's screens, no socket (part C1).
- `leader` (PRIVATE): `JoinedScreens`, which asks DILSHAN to join each show over the signed link.
- `follower` (DILSHAN): its own `SandScreens`, played only by the leader's signed shows (`ShowFollower`), on the
  PC's shared `LinkInbox`, held for the show only while the wake show is on (game mode may hold it too, #1944).
  Its own wake and sleep start no show (`RoomShow`).

A role with a missing or wrong setting (bind, peer, key, port) plays solo with no socket at all, and one log line
names the setting. The key is never logged.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

from ._mode_screens import BlackScreens
from ._show_dark import ShowDark, route_rects
from ._show_follow import ShowFollower
from ._show_joined import JoinedScreens
from ._show_link import route_sha256
from ._show_ports import ScreenRunner
from ._show_screens import SandScreens
from ._show_udp import LeaderLink, LinkInbox, shared_inbox
from ._show_wire import link_settings

log = logging.getLogger("arvex.room_show")


class FollowerRole:
    """The follower's link and show: held for the show only while the wake show is on."""

    def __init__(self, follower: ShowFollower, link: LinkInbox) -> None:
        self.follower, self.link = follower, link
        self._switching: asyncio.Task | None = None
        self._warming: asyncio.Task | None = None

    async def switch(self, on: bool) -> None:
        if on:
            await self.link.hold("show")
            if self.follower.dark is not None:
                # in the background, so the first dark start doesn't wait for Python and tkinter
                self._warming = asyncio.create_task(self.follower.dark.warm(), name="arvex-room-show-dark-warm")
                self._warming.add_done_callback(_log_failure)
            return
        self.link.release("show")
        await self.follower.close()  # "wake show off" also ends a leader show playing here
        if self.follower.dark is not None:
            await self.follower.dark.close()

    def switch_soon(self, on: bool) -> None:
        """From the sync skill set-up: open the link on the running loop (ARVEX sets skills up inside it)."""
        try:
            self._switching = asyncio.get_running_loop().create_task(self.switch(on), name="arvex-room-show-link")
        except RuntimeError:
            log.info("Room show: not following the leader yet (no event loop at set-up)")
            return
        self._switching.add_done_callback(_log_failure)

    async def close(self) -> None:
        await self.switch(False)


def build_screens(env: Mapping[str, str], host: str, on: Callable[[], bool],
                  cue: Callable[[float], Awaitable[None]] | None,
                  web: Callable[[dict], None] | None = None,
                  hold: Callable[[bool], None] = lambda on: None) -> tuple[ScreenRunner, FollowerRole | None]:
    """The screens for this PC's role, and the follower's role when it follows. `web`: ARVEX's own sand (#1976)."""
    local = SandScreens(host=host, web=web)
    cfg, why = link_settings(env)
    if cfg is None:
        if why:
            log.warning("Room show: the sand plays on this PC only, %s", why)
        return local, None
    if cfg.role == "leader":
        log.info("Room show: leading the show; DILSHAN is asked to join each one")
        return JoinedScreens(local, LeaderLink(cfg)), None
    if not local.available or local.cfg is None:
        log.warning("Room show: this PC can't draw the sand, so it won't follow the leader's shows")
        return local, None
    follower = ShowFollower(local, route_sha256(local.cfg), on, cue,
                            ShowDark(BlackScreens(), lambda: route_rects(host=host), hold=hold),
                            lambda: len(route_rects(host=host)))
    inbox = shared_inbox(cfg)
    inbox.route("show_", follower.on_packet)
    return local, FollowerRole(follower, inbox)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Room show: switching the follower link failed (%s)", type(task.exception()).__name__)
