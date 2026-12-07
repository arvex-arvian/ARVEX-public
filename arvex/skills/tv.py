"""The Hisense TV by open protocols only (#86): Wake-on-LAN, DIAL for YouTube and Netflix, UPnP volume.

Everything that talks to the TV sits behind `TvAdapter`, so tests use a fake. The TV is one fixed private
IPv4 address (`ARVEX_TV_HOST`) and a MAC (`ARVEX_TV_MAC`). Every address the TV hands back (the SSDP
LOCATION, the DIAL Application-URL, the UPnP controlURL) must point at that same address, or it is refused.
No hostnames (so no DNS), no proxy, no redirects, no new listening port, standard library only.
Power off and inputs need Hisense's VIDAA remote protocol and its client certificate, so ARVEX says
"use the remote" and sends nothing.

Split for size (#1746): settings, sentences and address checks in `_tv_base.py`, the LAN adapter's network side
in `_tv_upnp.py` and its calls in `_tv_lan.py`, the tools' own parts in `_tv_tools.py`, the voice fast path in
`_tv_voice.py`. What reads `CALL_TIMEOUT` stays here, so patching `tv.CALL_TIMEOUT` still reaches it.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client  # noqa: F401
import logging
import re  # noqa: F401
import socket  # noqa: F401
import threading  # noqa: F401
import time  # noqa: F401
import xml.etree.ElementTree as ET  # noqa: F401
from collections.abc import Iterator
from ipaddress import IPv4Address, ip_network  # noqa: F401
from pathlib import Path
from typing import Literal, Protocol  # noqa: F401
from urllib.parse import urljoin, urlsplit  # noqa: F401

from ..config import DEFAULT_DB_PATH
from ..tools import Tool, ToolContext, ToolResult
from . import Skill, SkillContext, env_str, strip_fillers  # noqa: F401
from ._tv_base import (  # noqa: F401
    _MAC,
    APPS,
    COULDNT_OPEN,
    DIAL_ST,
    LAN_NETWORKS,
    LEFT_ALONE,
    MAX_REPLY,
    NO_ANSWER,
    NO_APP,
    NO_GATE,
    NO_VOLUME,
    NOT_SET,
    ODD_ANSWER,
    ONLY_APPS,
    PAUSED,
    RC_ST,
    SOCKET_TIMEOUT,
    SSDP_PORT,
    STEP,
    SWITCHED_OFF,
    USE_REMOTE,
    WAKING,
    WOL_PACKETS,
    WOL_PORT,
    App,
    NotConfiguredAdapter,
    TvAdapter,
    TvUnavailable,
    lan_host,
    magic_packet,
    parse_mac,
)
from ._tv_lan import _LanTvCalls
from ._tv_tools import _TvAppPart, _TvPowerPart, _TvVolumePart
from ._tv_upnp import _local, _parse_xml  # noqa: F401
from ._tv_voice import _IS_TV, _NUM_WORDS, _NUMBER, _RULES, _TV, _number, tv_command  # noqa: F401
from .pc import _ONES, _TENS, _clamp, _new_level, say_number  # noqa: F401

log = logging.getLogger(__name__)

CALL_TIMEOUT = 3.0  # seconds for one whole TV action, then "The TV didn't answer."


def make_adapter(host: str, mac: str, kind: str = "lan", data: Path | None = None) -> TvAdapter:
    if not host:
        return NotConfiguredAdapter()
    ip = lan_host(host)
    if ip is None:
        log.warning("ARVEX_TV_HOST is not an IPv4 address on the home network; TV control is off")
        return NotConfiguredAdapter()
    if kind.strip().lower() == "googletv":  # #1015: a Google TV Streamer on the Hisense's HDMI
        from ._tv_google import AndroidTvRemote, GoogleTvAdapter

        return GoogleTvAdapter(AndroidTvRemote(ip, data or DEFAULT_DB_PATH.parent))
    parsed = parse_mac(mac) if mac else None
    if mac and parsed is None:
        log.warning("ARVEX_TV_MAC is not six hex pairs; the TV can't be woken")
    return LanTvAdapter(ip, parsed)


class LanTvAdapter(_LanTvCalls):
    """The real TV on the LAN. One call at a time; what it found is cached and forgotten on any failure."""

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """The adapter lock, waited for no longer than one TV action. A call that timed out may still hold it."""
        if not self._lock.acquire(timeout=CALL_TIMEOUT):
            raise TvUnavailable(NO_ANSWER)
        try:
            yield
        finally:
            self._lock.release()


# --- tools ---------------------------------------------------------------------------------


class _TvTool(Tool):
    untrusted = False  # the TV's own text never reaches a result: only our sentences and numbers
    timeout = CALL_TIMEOUT + 0.5  # our own limit answers first, in plain words

    def __init__(self, adapter: TvAdapter) -> None:
        self.adapter = adapter

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            return await asyncio.wait_for(self.act(args, ctx), CALL_TIMEOUT)
        except TvUnavailable as e:
            return ToolResult(str(e), ok=False)
        except (asyncio.TimeoutError, OSError):
            return ToolResult(NO_ANSWER, ok=False)

    async def act(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError


class TvPowerTool(_TvPowerPart, _TvTool):
    pass


class TvAppTool(_TvAppPart, _TvTool):
    pass


class TvVolumeTool(_TvVolumePart, _TvTool):
    pass


class TvSkill(Skill):
    name = "tv"
    order = 40  # before web (90) and apps (100), which would take "open YouTube on the TV" for the PC
    needs_speaker = True  # the gate gets this turn's voice lock verdict, as on the tool path

    def __init__(self, adapter: TvAdapter | None = None) -> None:
        self.adapter = adapter

    def setup(self, ctx: SkillContext) -> bool:
        if self.adapter is None:
            data = Path(getattr(ctx.settings, "db_path", None) or DEFAULT_DB_PATH).parent  # where `pair` writes
            self.adapter = make_adapter(env_str("ARVEX_TV_HOST", ""), env_str("ARVEX_TV_MAC", ""),
                                        env_str("ARVEX_TV_KIND", "lan"), data)
        if isinstance(self.adapter, NotConfiguredAdapter):
            log.info("No TV is set up (ARVEX_TV_HOST); TV commands will say so")
        return True

    def _tools(self) -> dict[str, _TvTool]:
        if self.adapter is None:
            self.adapter = NotConfiguredAdapter()
        return {t.name: t for t in (TvPowerTool(self.adapter), TvAppTool(self.adapter), TvVolumeTool(self.adapter))}

    def tools(self) -> list[Tool]:
        return list(self._tools().values())

    def match(self, text: str):
        return tv_command(text)

    async def run(self, ctx: SkillContext, request) -> str:
        name, args = request
        action = args.get("action") if name == "tv_power" else None
        needs = {"off": "power_off", "pause": "pause", "play": "play"}.get(action or "")
        if name == "remote" or (needs and not hasattr(self.adapter, needs)):
            return USE_REMOTE  # inputs, and off/pause/play without the Streamer (#1015): nothing is sent
        tool = self._tools()[name]
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:
            return NO_GATE
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            return PAUSED
        verdict = await policy.check(tool, args, brain.confirm, speaker=ctx.speaker)
        if not verdict.allowed:
            return SWITCHED_OFF if not policy.is_enabled(tool.name) else LEFT_ALONE
        result = await tool.run(args, ToolContext())
        await policy.finish(tool, args, verdict, result.ok, result.text)  # allowed actions reach the action log
        return result.spoken or result.text
