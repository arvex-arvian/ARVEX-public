"""DeskPeer in the room show (#1982 part 2, #2135): the leader with no desk asks the laptop that has it.

Both laptops on the room show's signed link (`ARVEX_SHOW_ROLE` and the rest, `_show_wire.link_settings`) get a
`DeskPeer` on the shared inbox, so no new port opens and nothing changes about the desk bridge:

- **The desk owner** (the PC with `ARVEX_DESK_URL`) answers `desk_move` with `OwnerDesk.on_move`: game mode's own
  `ModeDesk` (one per PC, so game mode's stop, the room show's stop and "one move at a time" all cover a move the
  other laptop asked for) with its gates (`why_not`: the bridge, the permission gate, tools not paused,
  `desk_press` allowed), a preset as two taps, every press in the action log. The voice lock was checked by the PC
  that heard it. The answer goes back as soon as the move is under way, not when it ends: two taps 1 s apart take
  as long as the leader waits. `desk_stop` runs `ModeDesk.halt`, never gated. A PC without the desk answers "not moved".
- **The leader with no desk** (`ShowDesk.peer`): its show asks for M4 on wake and M1 on sleep after its own gates
  (`remote_move` in `_show_desk_remote.py`), and a stop asks the peer to stop.

With no link, or the room show alone on one PC, nothing here runs and the show behaves as before. With the link set
up, the peer holds the shared socket ("desk") only while the wake show or desk moves is on (`follow_switch`), as the
follower's own socket does; only signed packets from the peer's address are taken.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from . import SkillContext
from ._desk_peer import DeskPeer
from ._mode_desk import ModeDesk
from ._show_udp import shared_inbox
from ._show_wire import link_settings

log = logging.getLogger("arvex.desk_peer")


class OwnerDesk:
    """The desk owner's side: a preset move through game mode's gates, and a stop."""

    def __init__(self, desk: ModeDesk | Callable[[], ModeDesk]) -> None:
        self._desk = desk

    @property
    def desk(self) -> ModeDesk:
        return self._desk() if callable(self._desk) else self._desk

    async def on_move(self, preset: str) -> bool:
        """True once the move is under way (any stop on either PC can still end it); False when nothing was sent
        (not the owner, or a gate said no). `_mode_desk` logs a move that fails later."""
        return self.desk.start(preset, None, time.perf_counter(), voice_checked=True) is not None

    async def on_stop(self) -> bool | None:
        return await self.desk.halt()


def shared_desk(ctx: SkillContext) -> Callable[[], ModeDesk]:
    """Game mode's `ModeDesk` when game mode is loaded (looked up each time: it sets up after the room show), else
    one of this PC's own, made once."""
    own: list[ModeDesk] = []

    def desk() -> ModeDesk:
        skills = getattr(getattr(ctx, "assistant", None), "skills", None) or ()
        mode = next((getattr(s, "desk", None) for s in skills if getattr(s, "name", "") == "game_mode"), None)
        if isinstance(mode, ModeDesk):
            return mode
        if not own:
            own.append(ModeDesk(ctx))
        return own[0]

    return desk


def desk_peer(ctx: SkillContext, env: Mapping[str, str], desk: ModeDesk | None = None) -> DeskPeer | None:
    """The DeskPeer for this PC, or None when the room show's link isn't set up (the reason is logged once)."""
    cfg, why = link_settings(env)
    if cfg is None:
        if why:
            log.info("Desk link: off, %s", why)
        return None
    owner = OwnerDesk(desk or shared_desk(ctx))
    return DeskPeer(shared_inbox(cfg), owner.on_move, owner.on_stop)


def attach(show_desk: Any, ctx: SkillContext, env: Mapping[str, str], settings: Any) -> DeskPeer | None:
    """Give the show's desk its peer and start listening; None (and nothing opened) with no link, no event loop, or
    the wake show and desk moves both off."""
    if not (settings.scenes or settings.desk):
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    peer = desk_peer(ctx, env)
    if peer is None:
        return None
    show_desk.peer = peer
    task = loop.create_task(peer.start(), name="arvex-desk-peer-start")
    task.add_done_callback(lambda t: t.cancelled() or t.exception() is None or log.warning(
        "Desk link: couldn't open (%s)", type(t.exception()).__name__))
    return peer


async def follow_switch(show: Any, ctx: SkillContext, env: Mapping[str, str], settings: Any) -> None:
    """The wake show or desk moves went on or off: open the peer's socket for the first, close it after the last.
    `settings` None (or `show` None) closes it. A show with no desk (a test's stand-in) has nothing to open or close."""
    if show is None or not hasattr(show, "desk"):
        return
    if settings is not None and (settings.scenes or settings.desk):
        if getattr(show.desk, "peer", None) is None:
            attach(show.desk, ctx, env, settings)
    else:
        await detach(show.desk)


async def detach(show_desk: Any) -> None:
    """Stop any move on this PC's shared desk first (one the other laptop asked for has no other stop once the peer
    is gone), then close the socket."""
    peer = getattr(show_desk, "peer", None)
    if peer is not None:
        show_desk.peer = None
        try:
            await peer.stop_here()
        finally:
            await peer.close()
