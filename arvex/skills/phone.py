"""The iPhone web app: starts the phone server and answers "pair my phone" and "forget my phones".

Off unless ARVEX_PHONE=on. The server itself is in arvex/phone.py; setup is in docs/IPHONE.md.
The wording is in `phone_words.py`, the Quick actions and Face ID side in `phone_bridge.py` (#1750).
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from ..audio_noise import SegmenterConfig
from ..notify.webpush import STORE
from ..phone import (
    CODE_SECONDS,
    DEFAULT_PHONE_PORT,
    TOO_MANY_PHONES,
    create_phone_app,
    shared_devices,
    warn_about_phone_host,
)
from ..phone_dashboard import build_dashboard
from ..ports import busy_text
from ..tools import Tier
from . import Skill, SkillContext, env_bool, env_int, env_str
from ._phone_port import foreign_holder, log_holder, say_when_ready
from .pc_health import PsutilReader
from .phone_bridge import AssistantApprover, AssistantQuick, _transcriber
from .phone_words import (  # noqa: F401 - moved there (#1750), re-exported
    ALERTS_ARE_OFF,
    HANDS_FREE_AT_PC,
    HANDS_FREE_SAID,
    NO_ALERTS_YET,
    PAIR_AT_PC,
    PUSH_SAID,
    TEST_TEXT,
    PhoneWords,
    phones_line,
    spoken_code,
)
from .youtube_long import long_root
from .youtube_visuals import ROOT as SHORTS_ROOT

log = logging.getLogger(__name__)


class PhoneSkill(PhoneWords, Skill):
    name = "phone"
    needs_speaker = True  # a pairing code is never given to a phone, so one paired phone can't add another (#19)

    def __init__(self) -> None:
        self.devices = shared_devices()  # the push channel reads the same list
        self.ready = False
        self._task: asyncio.Task | None = None
        self._ctx = SkillContext()

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_PHONE", False):
            return False
        self._ctx = ctx
        port = env_int("ARVEX_PHONE_PORT", DEFAULT_PHONE_PORT)
        host_name = env_str("ARVEX_PHONE_HOST", "")
        face = getattr(ctx.settings, "face", "contour") or "contour"
        if ctx.hub is None:
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log.info("The iPhone app needs ARVEX's server running; it's off for this command")
            return False
        warn_about_phone_host(host_name, log)
        wake_word = getattr(ctx.settings, "wake_word", "arvex") or "arvex"
        reader = PsutilReader()
        pc = SegmenterConfig()  # set like the PC mic's (startup/wiring.py), so /api/check tells the phone the same
        vad = SegmenterConfig(threshold=getattr(ctx.settings, "vad_threshold", pc.threshold),
                              silence_seconds=getattr(ctx.settings, "silence_seconds", pc.silence_seconds))

        def dashboard():
            assistant = ctx.assistant  # set after skills start, so looked up on each call
            watch = next((sk for sk in getattr(assistant, "skills", []) if sk.name == "watch"), None)
            return build_dashboard(reader=reader, jobs=getattr(assistant, "jobs", None),
                                   watchlist=getattr(watch, "watchlist", None),
                                   actions=getattr(assistant, "actions", None), paused=ctx.hub.paused,
                                   speed=getattr(assistant, "speed", None))

        app = create_phone_app(ctx.hub, self.devices, face=face, host_name=host_name, dashboard=dashboard,
                               transcribe=lambda: _transcriber(ctx), wake_word=wake_word,
                               opening=lambda: getattr(ctx.assistant, "opening", None), quick=AssistantQuick(ctx),
                               shorts_root=SHORTS_ROOT, long_root=long_root(), approver=AssistantApprover(ctx),
                               follow_up_seconds=getattr(ctx.settings, "follow_up_seconds", 6.0), vad=vad)
        self._task = loop.create_task(self._serve(app, port), name="arvex-phone-server")
        self._task.add_done_callback(_log_failure)
        return True

    async def _serve(self, app: web.Application, port: int) -> None:
        await asyncio.to_thread(self.devices.load)
        await asyncio.to_thread(STORE.get)  # makes the push key on the first run; push stays off if that fails
        held = await foreign_holder(port)  # another program on the port: say so once, face and voice go on (#1097)
        if held is not None:
            await say_when_ready(self._ctx, busy_text("phone", port, held))
            return
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            # 127.0.0.1 only. Tailscale's `tailscale serve` passes the phone's HTTPS requests in.
            await web.TCPSite(runner, "127.0.0.1", port).start()
        except OSError as exc:
            await runner.cleanup()
            log.error("The iPhone app couldn't open port %d (%s). Set ARVEX_PHONE_PORT to a free one.",
                      port, type(exc).__name__)
            await log_holder(port)
            return
        self.ready = True
        log.info("iPhone app running on port %d (%d phone(s) paired)", port, len(self.devices.phones))
        try:
            await asyncio.Event().wait()
        finally:
            self.ready = False
            await runner.cleanup()

    def tier_for(self, request: str) -> Tier:
        if request in ("connected", "quick on", "quick off", "hands_free on", "hands_free off"):
            return Tier.SAFE  # two counts, a panel or the mic switch on the phone: nothing private, nothing runs
        return Tier.CONFIRM  # speaking a pairing code (or unpairing phones) is for the owner only

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request.startswith("toolbars"):
            # The phone hides its bar and message box until asked; the PC's face ignores this message.
            show = request == "toolbars on"
            if ctx.hub is None:
                return "I can't reach your phone right now."
            await ctx.hub.broadcast({"type": "toolbars", "open": show})
            return "Toolbars are open on your phone." if show else "Toolbars hidden."
        if request.startswith("hands_free"):
            # The phone's own mic switch: only a phone turn may flip it, so the PC never turns a phone mic on.
            if getattr(ctx.speaker, "trigger", "") != "remote":
                return HANDS_FREE_AT_PC
            on = request == "hands_free on"
            if ctx.hub is None:
                return "I can't reach your phone right now."
            await ctx.hub.broadcast({"type": "hands_free", "on": on})  # phone_socket sends it to the asker only
            return HANDS_FREE_SAID[on]
        if request.startswith("quick"):
            show = request == "quick on"
            if ctx.hub is None:
                return "I can't reach your phone right now."
            await ctx.hub.broadcast({"type": "quick", "open": show})
            return "Quick actions are open on your phone." if show else "Quick actions hidden."
        if request.startswith("push"):
            return await self._push(ctx, request)
        if request == "connected":
            return phones_line(len(self.devices.phones), self.devices.online_count())
        if request == "forget":
            count = self.devices.forget_all()
            try:
                await asyncio.to_thread(self.devices.save)
            except OSError as exc:
                log.warning("Couldn't save the paired phones list (%s)", type(exc).__name__)
                return "I've unpaired them for now, but couldn't save that, so they may come back after a restart."
            if not count:
                return "No phones were paired."
            return f"Done. I've unpaired {'your phone' if count == 1 else f'all {count} phones'}."
        if getattr(ctx.speaker, "trigger", "") == "remote":
            return PAIR_AT_PC
        if not self.ready:
            return "The iPhone app isn't running. Check the console window for why."
        if self.devices.full:
            return TOO_MANY_PHONES
        code = self.devices.new_code()
        minutes = CODE_SECONDS // 60
        return f"Your phone pairing code is {spoken_code(code)}. It works once, for the next {minutes} minutes."


    async def _push(self, ctx: SkillContext, request: str) -> str:
        """Phone alerts: a test push, or switch them off or on (kept across restarts)."""
        if request == "push test":
            if not (self.devices.push_on and self.devices.push_subs()):
                return NO_ALERTS_YET if self.devices.push_on else ALERTS_ARE_OFF
            if ctx.notifier is None:
                return "I can't send alerts right now."
            outcome = await ctx.notifier.send_to("push", TEST_TEXT)
            return PUSH_SAID.get(outcome, PUSH_SAID["failed"])
        self.devices.push_on = request == "push on"
        try:
            await asyncio.to_thread(self.devices.save)
        except OSError as exc:
            log.warning("Couldn't save the phone alerts setting (%s)", type(exc).__name__)
            return "Done for now, but I couldn't save that, so it may change back after a restart."
        if not self.devices.push_on:
            return ALERTS_ARE_OFF
        return "Phone alerts are on." if self.devices.push_subs() else f"Phone alerts are on. {NO_ALERTS_YET}"


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("The iPhone app stopped", exc_info=task.exception())
