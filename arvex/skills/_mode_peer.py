"""Which other laptop game mode talks to (#1944 part 2): `ModePeer` over the room show's signed link when the mode
says `both_pcs` and `ARVEX_SHOW_ROLE`, `_BIND`, `_PEER`, `_KEY` and `_PORT` are all good; else `NoPeer`, and game mode
plays on this PC alone, as in part 1. `"both_pcs": false` in `config/modes/game.json` is the rollback switch."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from ..modes import Mode
from ._mode_link import ModePeer, OnSet, OnStop
from ._show_udp import shared_inbox
from ._show_wire import link_settings

log = logging.getLogger("arvex.game_mode")


class NoPeer:
    """No other laptop: nothing is sent, nothing is listened for."""

    async def start(self) -> bool:
        return False

    async def keep_open(self) -> None:
        return None

    def send_set(self, on: bool, desk: bool) -> None:
        return None

    def from_peer_lately(self, on: bool) -> bool:
        return False

    async def send_stop(self) -> bool | None:
        return None

    async def close(self) -> None:
        return None


def mode_peer(mode: Mode, env: Mapping[str, str], on_set: OnSet, on_stop: OnStop) -> ModePeer | NoPeer:
    """The other laptop for game mode, or `NoPeer` when the mode is for this PC only or the link isn't set up. The
    reason is logged once; the key never is."""
    if not mode.both_pcs:
        return NoPeer()
    cfg, why = link_settings(env)
    if cfg is None:
        if why:
            log.info("Game mode: this PC only, %s", why)
        return NoPeer()
    if cfg.role == "leader" and not env.get("ARVEX_DESK_URL", "").strip():
        log.warning("Game mode: ARVEX_DESK_URL isn't set on the leader; only the PC that has it taps the desk")
    return ModePeer(shared_inbox(cfg), on_set, on_stop)
