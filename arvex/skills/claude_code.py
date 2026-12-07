"""Claude Code watcher (#65): ARVEX says when a Claude Code session finishes or needs an answer.

A Claude Code hook (`scripts/claude_hook.py`) posts only an event name and a folder name to the local
server; the route checks the token and hands them to `handle()`. Nothing Claude Code wrote or asked
ever reaches ARVEX. The alert goes through the notifier, so "away" sends it to the phone and quiet
hours hold it. "Stop telling me about Claude Code" turns it off, and the choice is kept in `meta`.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from pathlib import Path

from ..config import PROJECT_ROOT
from ..notify.notifier import Urgency
from . import Skill, SkillContext, env_str

log = logging.getLogger(__name__)

TOKEN_ENV = "ARVEX_CLAUDE_HOOK_TOKEN"
TOKEN_FILE = PROJECT_ROOT / "data" / "claude_hook_token"
DEDUPE_SECONDS = 30.0
MAX_TRACKED = 64
MAX_NAME = 40
META_KEY = "claude_code_alerts"

SAID_OFF = "Okay, I won't tell you about Claude Code."
SAID_ON = "Claude Code alerts are on."
SAID_OFF_RAM = "Okay, I won't tell you about Claude Code, until I restart. I have no memory to keep that in."
SAID_FAILED = "I couldn't save that just now. Please try again in a moment."

_LEAD = r"(?:(?:hey |ok |okay )?arvex[, ]+)?(?:(?:please|can you|could you|will you|would you) )*"
_OFF = re.compile(
    rf"{_LEAD}(?:stop telling me about claude code(?: (?:jobs|sessions|alerts))?|"
    rf"(?:turn|switch) off claude code (?:alerts|notifications)|"
    rf"(?:turn|switch) claude code (?:alerts|notifications) off)(?: please)?[.!]?", re.I)
_ON = re.compile(
    rf"{_LEAD}(?:(?:turn|switch) claude code (?:alerts|notifications)(?: back)? on|"
    rf"(?:turn|switch) (?:back )?on claude code (?:alerts|notifications)|"
    rf"start telling me about claude code(?: again)?)(?: please)?[.!]?", re.I)
_DROP = re.compile(r"[^A-Za-z0-9 _-]")


def clean_project(name: str) -> str:
    """A folder name safe to speak and send: letters, digits and spaces; `_` and `-` read as spaces."""
    name = _DROP.sub("", str(name)).replace("_", " ").replace("-", " ")
    return " ".join(name.split())[:MAX_NAME].strip()


def spoken(event: str, project: str) -> str:
    where = f" in {project}" if project else ""
    if event == "stop":
        return f"Your Claude Code job{where} has finished"
    return f"Claude Code needs your answer{where}"


def load_token(env_token: str = "", path: Path = TOKEN_FILE) -> str:
    """The shared token: the environment wins, else the data file, made once (owner-only where the OS allows)."""
    if env_token.strip():
        return env_token.strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(32))
    return path.read_text(encoding="utf-8").strip()


class ClaudeCodeSkill(Skill):
    name = "claude_code"

    def __init__(self, clock: Callable[[], float] = time.monotonic, token_file: Path = TOKEN_FILE) -> None:
        self._clock = clock
        self._token_file = token_file
        self._token = b""
        self._ctx: SkillContext | None = None
        self._enabled: bool | None = None  # read from meta on first use
        self._seen: dict[tuple[str, str], float] = {}

    def setup(self, ctx: SkillContext) -> bool:
        try:
            self._token = load_token(env_str(TOKEN_ENV, ""), self._token_file).encode("utf-8")
        except OSError:
            log.warning("Claude Code alerts are off: couldn't read or make the token file.")
            return False
        if not self._token:
            log.warning("Claude Code alerts are off: the token file is empty.")
            return False
        self._ctx = ctx
        if ctx.hub is not None:
            ctx.hub.claude_hook = self.handle
            ctx.hub.claude_hook_auth = self.token_ok
        return True

    def token_ok(self, given: str | None) -> bool:
        if not given:
            return False
        return hmac.compare_digest(given.encode("utf-8"), self._token)

    # --- the switch ---
    def _memory(self):
        memory = self._ctx.memory if self._ctx else None
        return memory if memory is not None and hasattr(memory, "run") else None

    async def _alerts_on(self) -> bool:
        if self._enabled is None:
            memory = self._memory()
            if memory is None:
                self._enabled = True
            else:
                try:
                    rows = await memory.run(
                        lambda: memory.store.execute("SELECT value FROM meta WHERE key = ?", (META_KEY,)))
                except Exception:
                    log.warning("Couldn't read the Claude Code alerts switch; leaving alerts on", exc_info=True)
                    return True
                self._enabled = not (rows and rows[0][0] == "0")
        return self._enabled

    async def _set_alerts(self, on: bool) -> bool:
        """Apply the choice now and keep it. False if there is no database (it lasts until a restart)."""
        memory = self._memory()
        if memory is not None:
            await memory.run(lambda: memory.store.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (META_KEY, "1" if on else "0")))
        self._enabled = on
        return memory is not None

    # --- the hook ---
    def _fresh(self, key: tuple[str, str]) -> bool:
        """True (and remembered) unless the same alert was announced in the last 30 seconds."""
        now = self._clock()
        self._seen = {k: t for k, t in self._seen.items() if now - t < DEDUPE_SECONDS}
        if key in self._seen:
            return False
        if len(self._seen) >= MAX_TRACKED:
            self._seen.pop(next(iter(self._seen)))
        self._seen[key] = now
        return True

    async def handle(self, event: str, project: str) -> None:
        """Announce one hook event. Never raises."""
        try:
            notifier = self._ctx.notifier if self._ctx else None
            if event not in ("stop", "notification") or notifier is None or not await self._alerts_on():
                return
            name = clean_project(project)
            if self._fresh((event, name)):
                await notifier.notify(spoken(event, name), Urgency.NORMAL)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Claude Code alert failed")

    # --- voice ---
    def match(self, text: str) -> str | None:
        text = text.strip()
        if _OFF.fullmatch(text):
            return "off"
        if _ON.fullmatch(text):
            return "on"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        try:
            saved = await self._set_alerts(request == "on")
        except Exception:
            log.warning("Couldn't save the Claude Code alerts switch", exc_info=True)
            return SAID_FAILED
        if request == "on":
            return SAID_ON
        return SAID_OFF if saved else SAID_OFF_RAM
