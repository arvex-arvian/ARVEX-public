"""Which brain sources ARVEX may use, switched in settings or by voice (#963, docs/design/brain-sources.md).

Three sources: the Claude API (`api`), Claude Code on Dilshan's Max plan (`max`, for work jobs) and free
models (`free`). The defaults come from `ARVEX_SOURCE_API`, `ARVEX_SOURCE_MAX` and `ARVEX_SOURCE_FREE`.
A choice made by voice is saved in data/brain_sources.json and wins over the setting until it is changed
again. Max is off by default: Anthropic's current terms for using a subscription this way are checked first.

ARVEX never switches off its last brain for live chat: the API can only go off once a free brain that
can answer is set up (`free_ready`, set by the free brain when it starts).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .config import PROJECT_ROOT, _env_bool
from .usage import API, FREE, MAX, SOURCES

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "brain_sources.json"
ENV = {API: "ARVEX_SOURCE_API", MAX: "ARVEX_SOURCE_MAX", FREE: "ARVEX_SOURCE_FREE"}
DEFAULTS = {API: True, MAX: False, FREE: True}
LOCAL_TOOLS, LOCAL_TOOLS_ENV = "local_tools", "ARVEX_LOCAL_TOOLS"  # saved beside the sources (#50)


class SourceSwitches:
    """On or off for each source, saved to `path` so a spoken choice lasts across restarts."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.on = {s: _env_bool(ENV[s], DEFAULTS[s]) for s in SOURCES}
        self.free_ready = False  # a free brain is set up and can answer live chat
        # The local brain may use its few safe tools (#50, arvex.local_tools). Off unless ARVEX_LOCAL_TOOLS is on.
        self.local_tools = _env_bool(LOCAL_TOOLS_ENV, False)
        self._local_tools_spoken = False  # saved only once spoken, so the setting still works until then
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved brain sources in %s can't be read; using the settings.", self.path.name)
            return
        if isinstance(data, dict):
            for source in SOURCES:
                if isinstance(data.get(source), bool):
                    self.on[source] = data[source]
            if isinstance(data.get(LOCAL_TOOLS), bool):
                self.local_tools = data[LOCAL_TOOLS]
                self._local_tools_spoken = True

    def is_on(self, source: str) -> bool:
        return self.on[source]

    def can_turn_off(self, source: str) -> bool:
        """False for the API while no free brain could take over live chat."""
        if source == API:
            return self.on[FREE] and self.free_ready
        if source == FREE:
            return self.on[API]
        return True

    def set(self, source: str, on: bool) -> bool:
        """Switch and save. False when it was already that way. Call `can_turn_off` first."""
        if source not in SOURCES:
            raise ValueError(f"unknown source {source!r}")
        if self.on[source] == on:
            return False
        self.on[source] = on
        self._save()
        return True

    def set_local_tools(self, on: bool) -> bool:
        """Let the local brain use its safe tools, or not, and save. False when it was already that way."""
        if self.local_tools == on:
            return False
        self.local_tools = on
        self._local_tools_spoken = True
        self._save()
        return True

    def _save(self) -> None:
        if self.path is None:
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            saved = {**self.on, LOCAL_TOOLS: self.local_tools} if self._local_tools_spoken else self.on
            tmp.write_text(json.dumps(saved), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Couldn't save the brain sources (%s); the choice lasts until ARVEX restarts.",
                        type(exc).__name__)


_current: SourceSwitches | None = None


def switches() -> SourceSwitches:
    """The switches ARVEX uses, loaded on first use."""
    global _current
    if _current is None:
        _current = SourceSwitches(DEFAULT_PATH)
    return _current
