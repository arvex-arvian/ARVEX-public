"""'ARVEX, open drum studio' (#1275): opens the Air Drums page as a file in Chrome, or Edge, never the default browser.

The page is opened as `file://`, not from ARVEX's server, so its camera and CDN code never share the face's origin.
The camera starts only when Dilshan presses "Start camera" on the page itself; this command never turns it on. Same
gate as the tools (`ToolPolicy.authorize`, pause); Claude gets `open_drum_studio`, which takes no arguments. No Claude
call on the voice path.
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from ..apps import find_chrome, find_edge
from ..config import PROJECT_ROOT
from ..tools import Tier, Tool, ToolContext, ToolResult
from . import Skill, SkillContext, strip_fillers

log = logging.getLogger(__name__)

# The one file this command opens, in a browser, never imported (test_computer_use_spike.py allows this line only).
DRUM_PAGE = PROJECT_ROOT / "prototypes" / "air-drums" / "index.html"
OPEN_TIMEOUT = 5.0  # seconds to wait for the browser launch

SAID = "Drum studio's open."
NO_PAGE = "I can't find the drum studio page, so I haven't opened it."
NO_BROWSER = "I couldn't find Chrome or Edge, so I haven't opened drum studio."
FAILED = "I couldn't open drum studio."
OFF = "The drum studio is switched off."
_OPEN = re.compile(r"(?:open|start|launch|show)(?: the| my)? (?:drum studio|air drums|drums app|drum kit)")


def drum_page_args(exe: str, page: Path) -> list[str]:
    """The command line that opens the drum page in a new browser window. Raises ValueError for any other file."""
    if page.resolve() != DRUM_PAGE.resolve():
        raise ValueError("only the drum studio page opens")
    return [exe, "--new-window", page.resolve().as_uri()]


def _start(args: list[str]) -> None:
    subprocess.Popen(args)  # a list, never a shell


def _browser() -> str | None:
    """Chrome, else Edge. None when neither is there: the default browser is never used."""
    edge = find_edge()
    return find_chrome() or (str(edge) if edge else None)


class OpenDrumStudioTool(Tool):
    name = "open_drum_studio"
    description = ("Open Air Drums, the camera drum kit, in Chrome or Edge on this PC. No arguments. The camera "
                   "starts only when the user presses Start camera on the page.")
    input_schema = {"type": "object", "properties": {}, "additionalProperties": False}
    tier = Tier.SAFE
    untrusted = False

    def __init__(self, skill: DrumStudioSkill) -> None:
        self.skill = skill

    def describe(self, args: dict) -> str | None:
        return "open drum studio"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        if ctx.cancelled.is_set():
            return ToolResult("Stopped.", ok=False)
        said = await self.skill.open()
        ctx.log.info("Tool open_drum_studio: %s", "ok" if said == SAID else "failed")
        return ToolResult(said, ok=said == SAID)


class DrumStudioSkill(Skill):
    name = "drum_studio"
    order = 85  # before web (90) and apps (100), whose "open X" could take "drum studio" for an installed app

    def __init__(self, start: Callable[[list[str]], None] = _start, browser: Callable[[], str | None] = _browser,
                 page: Path = DRUM_PAGE) -> None:
        self._start = start
        self._browser = browser
        self.page = page

    def setup(self, ctx: SkillContext) -> bool:
        if self._start is _start and sys.platform != "win32":
            log.info("Drum studio skill needs Windows")
            return False
        return True

    def tools(self) -> list[Tool]:
        return [OpenDrumStudioTool(self)]

    def match(self, text: str) -> bool | None:
        return True if _OPEN.fullmatch(strip_fillers(text, ("for me", "now"))) else None

    async def run(self, ctx: SkillContext, request: bool) -> str:
        refused = await self._gate(ctx, OpenDrumStudioTool(self))
        return refused or await self.open()

    async def open(self) -> str:
        """Open the drum page and return the one line ARVEX says. Nothing opens without the page or a browser."""
        if not self.page.is_file():
            log.warning("Drum studio page is missing")
            return NO_PAGE
        exe = self._browser()
        if exe is None:
            return NO_BROWSER
        try:
            args = drum_page_args(exe, self.page)
            await asyncio.wait_for(asyncio.to_thread(self._start, args), OPEN_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - OSError from Windows, a timeout: a sentence, not a crash
            log.warning("Drum studio didn't open (%s)", type(exc).__name__)
            return FAILED
        return SAID

    @staticmethod
    async def _gate(ctx: SkillContext, tool: Tool) -> str | None:
        """The same gate as the tool path: pause, switched off, blocked, or a no from the confirmer."""
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:  # no brain, no way to ask: do nothing rather than act unchecked
            return "I can't do that just now."
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            log.info("Refused tool %s: tools are paused", tool.name)
            return "My tools are paused, so I've left it alone."
        if await policy.authorize(tool, {}, brain.confirm):
            return None
        if not policy.is_enabled(tool.name):
            return OFF
        return "Understood. I haven't opened drum studio."
