""""Set up Face ID on my phone" (#14): lets a paired phone register one passkey, so it can approve a
Confirm-tier action with Face ID. At the PC only, Confirm tier. The checks are in arvex/passkey.py and the
phone server in arvex/phone.py; "forget my phones" removes the passkeys with the phones.
"""

from __future__ import annotations

import logging
import re

from ..phone import SETUP_SECONDS, phone_rp_id, shared_devices
from ..tools import Tier
from . import Skill, SkillContext, env_bool, env_str, strip_fillers

log = logging.getLogger(__name__)

_EXTRA = ("can you", "could you", "will you", "would you", "now")
_SETUP = re.compile(r"(?:set ?up|register|add|turn on|enable) face ?id(?: approvals?)?"
                    r"(?: (?:on|for) (?:my |the )*(?:phone|iphone|mobile))?")
SAID_AT_PC = "Set up Face ID at the PC, not from the phone."
SAID_NO_HOST = "Face ID needs ARVEX_PHONE_HOST set to this PC's Tailscale name. It's in docs/IPHONE.md."
SAID_NO_PHONE = "No phone is paired. Say \"pair my phone\" first."
SAID_NO_HUB = "I can't reach your phone right now."
SAID_OPEN = "Open ARVEX on your phone and tap Set up Face ID in the next two minutes."


class PhoneFaceIdSkill(Skill):
    name = "phone_face_id"
    needs_speaker = True  # to turn down a setup asked for from the phone itself

    def __init__(self) -> None:
        self.devices = shared_devices()
        self.rp_id = ""

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_PHONE", False):
            return False
        self.rp_id = phone_rp_id(env_str("ARVEX_PHONE_HOST", ""))
        return True

    def match(self, text: str) -> str | None:
        return "setup" if _SETUP.fullmatch(strip_fillers(text, _EXTRA)) else None

    def tier_for(self, request: str) -> Tier:
        return Tier.CONFIRM  # it changes what can approve an action

    async def run(self, ctx: SkillContext, request: str) -> str:
        if getattr(ctx.speaker, "trigger", "") == "remote":
            return SAID_AT_PC
        if not self.rp_id:
            return SAID_NO_HOST
        if not self.devices.phones:
            return SAID_NO_PHONE
        if ctx.hub is None:
            return SAID_NO_HUB
        self.devices.open_passkey_setup(SETUP_SECONDS)
        await ctx.hub.broadcast({"type": "passkey_setup", "seconds": round(SETUP_SECONDS)})
        log.info("Face ID setup open for %d s", round(SETUP_SECONDS))
        return SAID_OPEN
