"""ARVEX's opening music: the sound it plays when it starts, and the spoken command that changes it."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path

log = logging.getLogger(__name__)

# The sounds Dilshan picked (samples 7 and 8 from dilshans-requests/startup-sounds/), in switching order.
SOUNDS = ("abyss", "collapse")
SOUND_FILES = {"abyss": "opening-abyss.mp3", "collapse": "opening-collapse.mp3"}
SPOKEN = {"abyss": "Abyss", "collapse": "Collapse"}
OPENING_CHOICES = (*SOUNDS, "off")  # what ARVEX_OPENING_SOUND may be
SAVED_FILE = "opening.json"  # the last spoken choice, in the data folder next to arvex.db

SAID_OFF = "Opening music is off."
SAID_ALREADY_OFF = "Opening music is already off."


def load_saved(path: Path | None) -> dict:
    """The saved choice, or {} if there is none or it can't be read."""
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("The saved opening music choice in %s can't be read; ignoring it.", path.name)
        return {}
    if not isinstance(data, dict):
        return {}
    saved = {}
    if data.get("sound") in SOUNDS:
        saved["sound"] = data["sound"]
    if isinstance(data.get("enabled"), bool):
        saved["enabled"] = data["enabled"]
    return saved


def save_choice(path: Path | None, sound: str, enabled: bool) -> None:
    """Remember the choice across restarts. A failed write only costs the memory of it."""
    if path is None:
        return
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"sound": sound, "enabled": enabled}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Couldn't save the opening music choice (%s); it lasts until ARVEX restarts.", exc)


class OpeningSound:
    """Which opening music plays, and whether any does. Spoken choices beat ARVEX_OPENING_SOUND."""

    def __init__(self, sound_dir: Path, setting: str = "abyss", saved_path: Path | None = None) -> None:
        self.sound_dir = sound_dir
        self.saved_path = saved_path
        saved = load_saved(saved_path)
        self.sound = saved.get("sound", setting if setting in SOUNDS else SOUNDS[0])
        self.enabled = saved.get("enabled", setting != "off")

    def change(self, request: str) -> str:
        """Act on an opening-music command ("next", "on", "off" or a sound's name) and say what happened."""
        if request == "off":
            if not self.enabled:
                return SAID_ALREADY_OFF
            self.enabled = False
            save_choice(self.saved_path, self.sound, self.enabled)
            return SAID_OFF
        if request == "next":
            self.sound = SOUNDS[(SOUNDS.index(self.sound) + 1) % len(SOUNDS)]
        elif request in SOUNDS:
            self.sound = request
        was_on, self.enabled = self.enabled, True
        save_choice(self.saved_path, self.sound, self.enabled)
        if request == "on" and was_on:
            return f"Opening music is already on. It's {SPOKEN[self.sound]}."
        if request == "on":
            return f"Opening music is back on. It's {SPOKEN[self.sound]}."
        return f"Opening music changed to {SPOKEN[self.sound]}."

    async def audio(self) -> bytes | None:
        """The chosen sound as MP3 bytes, or None when it is off or the file can't be read."""
        if not self.enabled:
            return None
        path = self.sound_dir / SOUND_FILES[self.sound]
        try:
            return await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            log.warning("Couldn't read the opening music %s (%s); starting without it.", path.name, exc)
            return None


_SOUND_WORDS = r"(?:music|sound|tune|song|theme|jingle)"
_OPENING = rf"(?:opening|startup|start up|starting|boot|boot up|intro|welcome) {_SOUND_WORDS}"
_NAMES = {"abyss": ("abyss", "seven", "7", "number seven", "number 7"),
          "collapse": ("collapse", "eight", "8", "number eight", "number 8")}
_QUESTION_STARTS = ("why", "what", "how", "when", "who", "which", "where", "is ", "are ", "does ", "did ", "do ")
_MAX_WORDS = 12


def opening_command(text: str) -> str | None:
    """"next", "on", "off", "abyss" or "collapse" for a spoken request about the opening music, else None.

    It needs the words "opening music" (or "startup sound", "intro music"...), so "play some
    music" or "change the song" go to Claude, and so do questions about it.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+|ok\s+|okay\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|now|for me)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if re.search(rf"\b{_OPENING}\b", t) is None:
        return None
    if re.search(r"\b(off|mute|disable|silence|no)\b|\bdont play\b", t):
        return "off"
    named = [name for name, words in _NAMES.items() if any(re.search(rf"\b{w}\b", t) for w in words)]
    if len(named) == 1:
        return named[0]
    if re.search(r"\b(back on|turn on|switch on|enable|unmute)\b|\bon$", t):
        return "on"
    if re.search(r"\b(change|switch|swap|next|another|different|other|new|use|try)\b", t):
        return "next"
    return None
