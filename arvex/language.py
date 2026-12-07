"""Which language ARVEX works in, set by voice and kept across restarts (#67).

Three values: `en` (English, the default), `si` (Sinhala) and `auto` (follow whichever language
Dilshan uses). The default comes from `ARVEX_LANGUAGE`; a spoken choice is saved in
data/language.json and beats it. A bad value in either place means `en`, with one warning in the log.
`Brain.system` swaps the "Reply in plain spoken English" line of the system prompt for the chosen
language and adds a short Sinhala style note (#73), so each language always gives the same prompt and
prompt caching holds. English leaves the prompt exactly as it was. Brain does not read this setting
yet: speech recognition, the voice and the face will follow it in their own tickets (#286).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .config import PROJECT_ROOT, _env_str

log = logging.getLogger(__name__)

EN, SI, AUTO = "en", "si", "auto"
LANGUAGES = (EN, SI, AUTO)


def normalise(value: str | None) -> str:
    """`en`, `si` or `auto`; anything else, empty or None is English."""
    lang = (value or "").strip().lower()
    if lang in LANGUAGES:
        return lang
    if lang:
        log.debug("Unknown reply language %r; using English.", value)  # debug: #286 may pass heard words
    return EN


ENV_NAME = "ARVEX_LANGUAGE"
DEFAULT_PATH = PROJECT_ROOT / "data" / "language.json"


def env_default() -> str:
    """`ARVEX_LANGUAGE`, or `en` when it is unset or not one of the three values."""
    raw = _env_str(ENV_NAME, EN).lower()
    if raw in LANGUAGES:
        return raw
    log.warning("%s must be en, si or auto; using en.", ENV_NAME)
    return EN


class Language:
    """The chosen language, saved to `path` so a spoken choice lasts across restarts."""

    def __init__(self, path: Path | None, default: str | None = None) -> None:
        self.path = path
        self.value = env_default() if default is None else default
        if self.value not in LANGUAGES:
            raise ValueError(f"unknown language {self.value!r}")
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("language") in LANGUAGES:
            self.value = data["language"]
            return
        log.warning("The saved language in %s can't be read; using en.", self.path.name)
        self.value = EN

    def set(self, value: str) -> tuple[bool, bool]:
        """Switch and save: (changed, saved). Unchanged when it was already that language."""
        if value not in LANGUAGES:
            raise ValueError(f"unknown language {value!r}")
        if self.value == value:
            return False, True
        self.value = value
        return True, self._save()

    def _save(self) -> bool:
        if self.path is None:
            return True
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"language": self.value}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Couldn't save the language (%s); it lasts until ARVEX restarts.", type(exc).__name__)
            return False
        return True


_current: Language | None = None


def current() -> Language:
    """The setting ARVEX uses, loaded on first use."""
    global _current
    if _current is None:
        _current = Language(DEFAULT_PATH)
    return _current
