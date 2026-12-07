"""The call card by voice and its HANG UP button (#1358).

"Show the call card" and "hide the call card" (also what the face's O key sends) bring back or take away the card
of the call ARVEX is on; "hide the card" and "clear the screen" hide it too (arvex/skills/cards.py).
HANG UP on the face sends {type: "call_hangup", id}. Only the id of the call on the card counts: an old card's id
or an empty one is ignored. A hang-up is written to the action log, every `on_hangup` hook is told (the call loop
ends ARVEX's part there) and the card moves to "ended". The phone call itself is ended on the phone.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..actionlog import ActionLog
from ..calls.card import is_active
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

SAID_SHOWN = "Here's the call card."
SAID_HIDDEN = "Done."
SAID_NO_CALL = "There's no call card to show."
SAID_NOTHING = "No call card is up."
_EXTRA = ("can you", "could you", "will you", "would you", "for me", "now", "again")
_SHOW = re.compile(r"(?:show|open|bring back) (?:me )?the call(?: card)?")
_HIDE = re.compile(r"(?:hide|close) the call card")

HOOK_SECONDS = 5.0  # a hang-up hook that takes longer is left behind, so the card still ends (handbook lesson 4)
HangupHook = Callable[[str], Awaitable[None] | None]
_hooks: list[HangupHook] = []


def on_hangup(hook: HangupHook) -> None:
    """Call `hook(call_id)` when Dilshan taps HANG UP on the card of a call that is going on."""
    _hooks.append(hook)


def clear_hooks() -> None:
    _hooks.clear()


class CallCardSkill(Skill):
    name = "call_card"
    guest_ok = False  # a call card holds who ARVEX is calling and why

    def __init__(self, actions: ActionLog | None = None) -> None:
        self._hub = None
        self.actions = actions
        self._hanging_up: set[str] = set()  # ids whose HANG UP is being handled: a second tap is ignored

    def setup(self, ctx: SkillContext) -> bool:
        self._hub = ctx.hub
        if self.actions is None and getattr(ctx.settings, "db_path", None):
            self.actions = ActionLog(Path(ctx.settings.db_path).parent / "actions.jsonl")
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        return True

    def match(self, text: str) -> str | None:
        t = strip_fillers(text, _EXTRA)
        if _SHOW.fullmatch(t):
            return "show"
        if _HIDE.fullmatch(t):
            return "hide"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        hub = ctx.hub or self._hub
        if request == "show":
            card = getattr(hub, "call_kept", None) if hub is not None else None
            if not card:  # no call, or only one that ended a while ago
                return SAID_NO_CALL
            await hub.show_call(card)
            return SAID_SHOWN
        if hub is None:
            return SAID_NOTHING
        showing = getattr(hub, "call_shown", None)
        await hub.hide_call()
        return SAID_HIDDEN if showing else SAID_NOTHING

    async def _on_face_message(self, message: dict) -> None:
        if message.get("type") != "call_hangup":
            return
        hub = self._hub
        card = getattr(hub, "call", None)
        call_id = message.get("id")
        if (not card or not isinstance(call_id, str) or not call_id or call_id != card.get("id")
                or not is_active(card) or call_id in self._hanging_up):
            log.info("Ignored a HANG UP for a call that isn't on the card")
            return
        log.info("HANG UP tapped on the call card")
        self._hanging_up.add(call_id)  # before any await, so a tap from a second face runs nothing twice
        try:
            await self._record(call_id)
            for hook in list(_hooks):
                try:
                    result = hook(call_id)
                    if result is not None:
                        await asyncio.wait_for(result, HOOK_SECONDS)
                except asyncio.TimeoutError:  # not the builtin TimeoutError on 3.10
                    log.warning("A hang-up hook took longer than %.0f s", HOOK_SECONDS)
                except Exception:  # one broken hook must not stop the others or the card
                    log.exception("A hang-up hook failed")
            now = hub.call  # the call loop may have sent a newer card while the hooks ran
            if now and now.get("id") == call_id and is_active(now):
                await hub.show_call({**now, "stage": "ended"})
        finally:
            self._hanging_up.discard(call_id)

    async def _record(self, call_id: str) -> None:
        if self.actions is None:
            return
        await self.actions.record(source="face", tool="call_hangup", args={"id": call_id}, tier="safe",
                                  decision="allowed", confirmed=None, how="button", ok=True,
                                  result="ARVEX's part of the call ended", trusted=True)
