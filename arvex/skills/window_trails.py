"""Turn the particle trail on the face off and on by voice, remembered across restarts (#1213).

When a window moves to another screen the face draws a short stream of particles from the old screen's side to
the new one's (the `window_moved` message from the windows skill). "Turn window trails off" / "on" switches it;
W on the face does the same. The setting is saved in `window_trails.json` next to `arvex.db` and sent to each
face when it connects. The face does the skipping: the windows skill sends its message either way.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from . import Skill, SkillContext
from .captions import CaptionSetting

log = logging.getLogger(__name__)

SAVED_FILE = "window_trails.json"  # in the data folder next to arvex.db
SAID_ON = "Window trails on."
SAID_OFF = "Window trails off."
SAID_ALREADY_ON = "They're already on."
SAID_ALREADY_OFF = "They're already off."

_MAX_WORDS = 8  # a longer sentence is a question for Claude, not a command
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ")
_TRAIL_WORDS = re.compile(r"\bwindow trails?\b")
_OFF = re.compile(r"\b(off|stop|no|hide|disable)\b")
_ON = re.compile(r"\b(on|show|enable)\b")
_LEADING = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    return _LEADING.sub("", t)


def trails_command(text: str) -> bool | None:
    """True to turn window trails on, False to turn them off, None if `text` isn't about them."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if not _TRAIL_WORDS.search(t):
        return None
    if _OFF.search(t):
        return False
    if _ON.search(t):
        return True
    return None


class WindowTrailsSkill(Skill):
    name = "window_trails"

    def __init__(self, setting: CaptionSetting | None = None) -> None:
        self.setting = setting
        self.ctx: SkillContext | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        if self.setting is None:
            db_path = getattr(ctx.settings, "db_path", None)
            self.setting = CaptionSetting(Path(db_path).parent / SAVED_FILE if db_path else None)
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_face_message)
        return True

    def match(self, text: str) -> bool | None:
        return trails_command(text)

    async def run(self, ctx: SkillContext, request: bool) -> str:
        self.ctx = ctx
        return await self.switch(request)

    async def switch(self, on: bool) -> str:
        """Turn the trail on or off, and what ARVEX says about it."""
        log.info("Window trails %s", "on" if on else "off")
        changed = self.setting.set(on)
        await self._send()  # also when unchanged, so every open face agrees
        if changed:
            return SAID_ON if on else SAID_OFF
        return SAID_ALREADY_ON if on else SAID_ALREADY_OFF

    async def _on_face_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "window_trails" and isinstance(message.get("on"), bool):  # W on the face
            self.setting.set(message["on"])
            await self._send()
        elif kind == "face_shown":  # a face has just connected (or changed design): tell it the setting
            await self._send()

    async def _send(self) -> None:
        hub = self.ctx.hub if self.ctx is not None else None
        if hub is not None:
            await hub.broadcast({"type": "window_trails", "on": self.setting.on})
