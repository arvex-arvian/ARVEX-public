"""Away mode (#808): keep the PC awake while Dilshan travels, so the iPhone's Start ARVEX button works.

"I'm going away" saves the plugged-in sleep and hibernate timeouts of the active power plan to
data/away_mode.json, then sets both to never. "I'm back home" writes the saved values back to the saved
plan and removes the file. Away mode is on exactly when that file exists. It is a Windows setting, so it
holds after ARVEX closes and after a reboot. Battery (DC) values and the screen-off timeout are untouched.

The power plan is changed through the powrprof API (ctypes): integers in, integers out, no subprocess,
no command line, so nothing anyone says can reach one. Off Windows every request says it only works on
Windows. Not a Claude tool: text from a page or email can't switch it on.

Bare "I'm back" stays the built-in wake-up phrase: coming back from lunch shouldn't change power settings.

Split (#1751): the power plan adapters live in `_away_power.py`, the spoken text and command reading in
`_away_words.py`. Both are re-exported here, so `away_mode.<name>` keeps working.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
from pathlib import Path

from ..config import PROJECT_ROOT
from ..tools import Tier
from . import Skill, SkillContext
from ._away_power import (  # noqa: F401  (the moved power adapters, re-exported)
    HIBERNATE,
    SETTINGS,
    STANDBY,
    SUB_SLEEP,
    PowerAdapter,
    PowerUnavailable,
    UnavailablePowerAdapter,
    WindowsPowerAdapter,
    make_adapter,
)
from ._away_words import (  # noqa: F401  (the moved text and command reading, re-exported)
    MAX_WORDS,
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_BROKEN,
    SAID_FAILED,
    SAID_NOT_WINDOWS,
    SAID_OFF,
    SAID_ON,
    SAID_RESTORE_FAILED,
    SAID_STATUS_OFF,
    SAID_STATUS_ON,
    away_command,
)

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "away_mode.json"


class AwayModeSkill(Skill):
    name = "away_mode"

    def __init__(self, adapter: PowerAdapter | None = None, path: Path | None = None,
                 clock=lambda: dt.datetime.now().astimezone()) -> None:
        self.adapter = adapter
        self.path = path
        self.clock = clock

    def setup(self, ctx: SkillContext) -> bool:
        if self.adapter is None:
            self.adapter = make_adapter()
        if self.path is None:
            self.path = DEFAULT_PATH
        return True

    def match(self, text: str) -> str | None:
        return away_command(text)

    def tier_for(self, request: str) -> Tier:
        """On and off change Windows power settings, so voice lock holds them for Dilshan's voice."""
        return Tier.SAFE if request == "status" else Tier.CONFIRM

    async def run(self, ctx: SkillContext, request: str) -> str:
        if isinstance(self.adapter, UnavailablePowerAdapter) or self.adapter is None:
            return SAID_NOT_WINDOWS
        if request == "status":
            return self._status()
        said, ok = await (self._on() if request == "on" else self._off())
        await _log(ctx, request, ok, said)
        return said

    # The saved file: on exactly when it exists

    def _read(self) -> dict | None:
        """The saved values; {} for a file that exists but can't be used; None for no file."""
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        ok = (isinstance(data, dict) and isinstance(data.get("scheme"), str)
              and all(isinstance(data.get(k), int) and data[k] >= 0 for k in SETTINGS))
        return data if ok else {}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.path)

    def _status(self) -> str:
        saved = self._read()
        if saved is None:
            return SAID_STATUS_OFF
        try:
            since = dt.datetime.fromisoformat(saved["since"])
            day = f"{since:%A} {since.day} {since:%B}"  # no %-d: Windows strftime doesn't have it
        except (KeyError, TypeError, ValueError):
            return "Away mode is on."
        return SAID_STATUS_ON.format(day=day)

    async def _on(self) -> tuple[str, bool]:
        adapter = self.adapter
        saved = self._read()
        if saved is not None:  # said twice, or Windows Update reset the plan: re-apply, keep the saved values
            scheme = saved.get("scheme") if saved else None
            try:
                scheme = scheme or await asyncio.to_thread(adapter.active_scheme)
                for setting in SETTINGS.values():
                    await asyncio.to_thread(adapter.write_ac, scheme, setting, 0)
            except Exception as exc:
                log.warning("Away mode: re-applying never failed (%s)", type(exc).__name__)
            return SAID_ALREADY_ON, True
        try:
            scheme = await asyncio.to_thread(adapter.active_scheme)
            values = {k: await asyncio.to_thread(adapter.read_ac, scheme, s) for k, s in SETTINGS.items()}
        except Exception as exc:
            log.warning("Away mode: reading the power plan failed (%s)", type(exc).__name__)
            return SAID_FAILED, False
        try:
            self._write({"version": 1, "scheme": scheme, **values,
                         "since": self.clock().isoformat(timespec="seconds")})
        except OSError as exc:
            log.warning("Away mode: saving the sleep settings failed (%s); nothing changed", type(exc).__name__)
            return SAID_FAILED, False
        changed: list[str] = []
        try:
            for key, setting in SETTINGS.items():
                await asyncio.to_thread(adapter.write_ac, scheme, setting, 0)
                changed.append(key)
        except Exception as exc:
            log.warning("Away mode: setting never failed (%s); putting back what changed", type(exc).__name__)
            for key in changed:
                try:
                    await asyncio.to_thread(adapter.write_ac, scheme, SETTINGS[key], values[key])
                except Exception:
                    log.warning("Away mode: putting back %s failed", key)
            try:
                self.path.unlink()
            except OSError:
                pass
            return SAID_FAILED, False
        log.info("Away mode on")
        return SAID_ON, True

    async def _off(self) -> tuple[str, bool]:
        saved = self._read()
        if saved is None:
            return SAID_ALREADY_OFF, True
        if not saved:
            return SAID_BROKEN, False
        try:
            for key, setting in SETTINGS.items():
                await asyncio.to_thread(self.adapter.write_ac, saved["scheme"], setting, saved[key])
        except Exception as exc:
            log.warning("Away mode: restoring failed (%s); the saved file is kept", type(exc).__name__)
            return SAID_RESTORE_FAILED, False
        try:
            self.path.unlink()
        except OSError as exc:
            log.warning("Away mode: the saved file couldn't be removed (%s)", type(exc).__name__)
        log.info("Away mode off")
        return SAID_OFF, True


async def _log(ctx: SkillContext, mode: str, ok: bool, said: str) -> None:
    """One action log line: on or off and whether it worked. Never words from the request."""
    actions = getattr(getattr(getattr(getattr(ctx, "assistant", None), "brain", None), "policy", None), "actions",
                      None)
    if actions is None:
        return
    await actions.record(source="voice", tool="away_mode", args={"mode": mode}, tier="safe", decision="allowed",
                         confirmed=None, how="n/a", ok=ok, result=said, trusted=True)
