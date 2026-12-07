"""Quick listening on/off by voice (#1980): "turn off quick listening", "turn quick listening back on".

Quick listening ends a listen turn once the words stop changing (`audio_endpoint.py`). The choice is saved in
`data/quick_listening.json` so it lasts across restarts; `ARVEX_QUICK_LISTENING=off` is the hard rollback and wins
over the saved choice.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from .commands_text import _MAX_WORDS, _QUESTION_STARTS

log = logging.getLogger("arvex.commands")

ENV = "ARVEX_QUICK_LISTENING"
SETTING_PATH = Path(__file__).resolve().parent.parent / "data" / "quick_listening.json"

QUICK_ON = "Quick listening on. I'll answer once your words stop, not wait for the room to go quiet."
QUICK_OFF = "Quick listening off. I'll wait for a proper pause before I answer."
QUICK_ALREADY_ON = "Quick listening is already on."
QUICK_ALREADY_OFF = "Quick listening is already off."
QUICK_NEVER_ON = "Quick listening was switched off in my settings when I started, so I can't turn it on from here."
QUICK_UNAVAILABLE = "Quick listening can't run with my current speech model, so I'll keep waiting for a pause."

_QUICK = r"(?:the )?quick(?:er)? listen(?:ing)?"  # Whisper sometimes drops the "-ing"
_QUICK_OFF = (rf"(?:turn|switch|shut) off {_QUICK}", rf"(?:turn|switch) {_QUICK} off",
              rf"(?:stop|disable|no more|no) {_QUICK}", rf"{_QUICK} off")
_QUICK_ON = (rf"(?:turn|switch) on {_QUICK}(?: again)?", rf"(?:turn|switch) {_QUICK} (?:back )?on(?: again)?",
             rf"(?:start|enable|resume) {_QUICK}(?: again)?", rf"{_QUICK} (?:back )?on(?: again)?")


def quick_listening_command(text: str) -> bool | None:
    """True to turn quick listening on, False to turn it off, None if the request isn't the switch.

    Strict like `web_search_command`: the whole utterance must be the switch (bar "ARVEX" and "please"), so
    "what is quick listening" or "turn off quick listening when the TV is on" go to Claude.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)  # the wake word, if it was heard
    t = re.sub(r"\b(please|can you|could you|will you|would you|now)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if any(re.fullmatch(p, t) for p in _QUICK_OFF):
        return False
    if any(re.fullmatch(p, t) for p in _QUICK_ON):
        return True
    return None


def env_allows() -> bool:
    """False only when ARVEX_QUICK_LISTENING says off: then quick listening stays off for this run."""
    return os.environ.get(ENV, "on").strip().lower() not in ("0", "off", "false", "no")


class QuickSetting:
    """Whether quick listening is on, saved to `path`. A missing or unreadable file means on."""

    def __init__(self, path: Path | None, allowed: bool = True) -> None:
        self.path = path
        self.allowed = allowed  # ARVEX_QUICK_LISTENING: off means never on this run
        self.chosen = True  # the saved voice choice
        self._load()

    @property
    def on(self) -> bool:
        return self.allowed and self.chosen

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("The saved quick listening choice in %s can't be read; it stays on.", self.path.name)
            return
        if isinstance(data, dict) and isinstance(data.get("on"), bool):
            self.chosen = data["on"]

    def switch(self, on: bool, partials_ok: bool = True) -> str:
        """Switch and save; what ARVEX says about it. `partials_ok` False: the transcriber can't do partials."""
        if on and not self.allowed:
            return QUICK_NEVER_ON
        if on and not partials_ok:
            return QUICK_UNAVAILABLE
        if self.on == on:
            return QUICK_ALREADY_ON if on else QUICK_ALREADY_OFF
        self.chosen = on
        self._save()
        return QUICK_ON if on else QUICK_OFF

    def _save(self) -> None:
        if self.path is None:
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"on": self.chosen}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Couldn't save the quick listening choice (%s); it lasts until ARVEX restarts.",
                        type(exc).__name__)
