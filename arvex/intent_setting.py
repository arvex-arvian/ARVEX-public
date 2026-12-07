# Command router setting: the env switch, the saved Haiku choice, and the handle for asking about a guess.
# Part of arvex/intent.py (#1728).

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .intent_base import DEFAULT_MODEL, ENV, Target
from .tools.base import Tier, Tool, ToolContext, ToolResult

log = logging.getLogger("arvex.intent")


class GuessedCommand(Tool):
    """Only a handle for the spoken confirmer: a guessed command whose tier is above SAFE but which has no spoken
    question of its own ("guest mode off"). Never offered to Claude, and never run. The question is the target's
    own fixed description, never the words heard."""

    untrusted = False
    irreversible = False

    def __init__(self, target: Target, tier: Tier) -> None:
        self.name = target.name
        self.description = target.description
        self.tier = tier

    def describe(self, args: dict) -> str | None:
        return self.description.split(". ")[0].rstrip(".")

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise RuntimeError("only used to ask")


# ------------------------------------------------------------------ the setting


def env_enabled() -> bool:
    """False only when ARVEX_COMMAND_ROUTER says off: the rollback switch for both passes."""
    return os.environ.get(ENV, "on").strip().lower() not in ("0", "off", "false", "no")


class RouterSetting:
    """Whether the Haiku pass is on, saved to `path` so "stop guessing commands" lasts across restarts."""

    def __init__(self, path: Path | None, enabled: bool = True, model: str = DEFAULT_MODEL) -> None:
        self.path = path
        self.enabled = enabled  # ARVEX_COMMAND_ROUTER: off means no routing at all
        self.model = model
        self.haiku = True
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved command router choice in %s can't be read; guessing stays on.", self.path.name)
            return
        if isinstance(data, dict) and isinstance(data.get("haiku"), bool):
            self.haiku = data["haiku"]

    def set_haiku(self, on: bool) -> tuple[bool, bool]:
        """Switch and save: (changed, saved)."""
        if self.haiku == on:
            return False, True
        self.haiku = on
        return True, self._save()

    def _save(self) -> bool:
        if self.path is None:
            return True
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"haiku": self.haiku}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Couldn't save the command router choice (%s); it lasts until ARVEX restarts.",
                        type(exc).__name__)
            return False
        return True
