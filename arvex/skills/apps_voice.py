""""Open Chrome" and "close Spotify" as a voice command: what it listens for, the pick, the run and the gate.

Moved out of `apps.py` (#1750), which re-exports the public names. `AppsVoice` is the voice half of `AppsSkill`, which
sets `self.apps` and `self._pending`. It goes through the same gate as the tools (`ToolPolicy.authorize`).
"""

from __future__ import annotations

import logging
import re
import time

from ..apps import App, normalise
from ..tools import Tool
from . import SkillContext
from .apps_tools import NOT_FOUND, CloseAppTool, OpenAppTool

log = logging.getLogger("arvex.skills.apps")  # the same logger as before the split (#1750)

PICK_WINDOW = 60.0  # seconds a "Chrome or Chromium?" question stays open

_COMMAND = re.compile(r"(open|launch|close|quit)\s+(.+)")
_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_PRONOUNS = {"it", "that", "this", "them", "those", "these", "one", "that one", "this one"}
_FACE_PARTS = {"the panel", "panel", "the page", "page", "this panel", "that panel"}
_ORDINALS = {"first": 0, "1": 0, "one": 0, "second": 1, "2": 1, "two": 1}


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


class AppsVoice:
    """The voice command of `AppsSkill`: match, pick, run and gate."""

    def match(self, text: str) -> tuple[str, str | App] | None:
        t = _plain(text)
        pending, self._pending = self._pending, None  # anything but a pick clears the question
        if pending and time.monotonic() < pending[2]:
            pick = self._pick(t, pending[1])
            if pick is not None:
                return pending[0], pick
        found = _COMMAND.fullmatch(t)
        if not found or len(found.group(2).split()) > 5:
            return None
        target = found.group(2)
        # "close that", "open it", or a name that is no app on the list ("open YouTube on the other
        # screen") belong to Claude, which has the app tools as well as everything else.
        # #2188: "close the panel" or "the page" is the face's panel (the voice gate, the memory page), never an app,
        # even where the PC's app list fuzzily finds one (Control Panel on Windows)
        if target in _PRONOUNS or target in _FACE_PARTS or (
                self.apps is not None and self.apps.catalog.find(target).kind == "none"):
            return None
        verb = "open" if found.group(1) in ("open", "launch") else "close"
        return verb, target

    @staticmethod
    def _pick(t: str, choices: list[App]) -> App | None:
        words = t.replace("the ", "").replace(" one", "").strip()
        if words in _ORDINALS:
            return choices[_ORDINALS[words]]
        hits = [a for a in choices if words and (words == normalise(a.name) or words in normalise(a.name).split())]
        return hits[0] if len(hits) == 1 else None

    async def run(self, ctx: SkillContext, request) -> str:
        verb, target = request
        apps = self.apps
        if apps is None:
            return NOT_FOUND
        if isinstance(target, App):
            app = target
        else:
            match = await apps.locate(target)
            if match.kind == "none":
                return NOT_FOUND
            if match.kind == "tie":
                self._pending = (verb, match.apps, time.monotonic() + PICK_WINDOW)
                return apps.ask_which(match)
            app = match.apps[0]
        tool = OpenAppTool(apps) if verb == "open" else CloseAppTool(apps)
        refused = await self._gate(ctx, tool, app)
        if refused:
            return refused
        if verb == "open":
            return await apps.open(app)
        return await apps.close(app)

    @staticmethod
    async def _gate(ctx: SkillContext, tool: Tool, app: App) -> str | None:
        """The same gate as the tool path: pause, switched off, blocked, or a no from the confirmer."""
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:  # no brain, no way to ask: do nothing rather than act unchecked
            return "I can't do that just now."
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            log.info("Refused tool %s: tools are paused", tool.name)
            return "My tools are paused, so I've left it alone."
        args = {"name": app.name}  # the confirmer is told the app it found, not the words heard
        if await policy.authorize(tool, args, brain.confirm):
            return None
        verb = "opening" if tool.name == "open_app" else "closing"
        if not policy.is_enabled(tool.name):
            return f"{verb.capitalize()} apps is switched off."
        return f"Understood. I haven't {'opened' if verb == 'opening' else 'closed'} {app.name}."
