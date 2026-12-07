"""Which voice ARVEX speaks with: the saved choice and `VoiceSelector`, moved out of `voiceclone.py` (#1732).

`arvex.voiceclone` imports every name here back, so `from arvex.voiceclone import VoiceSelector` still works.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from .text import is_sinhala
from .tts import KokoroSynthesizer, SinhalaVoice, Synthesizer
from .voices import PRESETS, VoicePreset, next_preset, preset_named

if TYPE_CHECKING:
    from .voiceclone import CloneSynthesizer

log = logging.getLogger("arvex.voiceclone")  # moved code keeps logging under its old name

NOT_SET_UP = "I haven't got your voice set up yet, so I'm staying with my normal one."
STARTUP_NOTICE = "Your voice isn't set up yet, so I'm using my normal one."
USING_CLONE = "Using your voice."
USING_STOCK = "Back to my normal voice."
WHICH_CLONE = "I'm using your voice."
WHICH_STOCK = "I'm using my normal British voice."
NO_LOCAL_VOICE = "I can't change voices until my voice on this PC is downloaded."
SAVED_FILE = "voice.json"  # the chosen voice, next to the recording in the voice data dir
ENGINES = ("edge", "clone")


def _load_saved(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("The saved voice choice in %s can't be read; ignoring it.", path.name)
        return {}
    return data if isinstance(data, dict) else {}


def load_choice(path: Path | None) -> str | None:
    """The saved voice ("edge" or "clone"), or None when nothing usable is saved."""
    choice = _load_saved(path).get("engine")
    return choice if choice in ENGINES else None


def load_preset(path: Path | None) -> VoicePreset | None:
    """The saved voice preset (see `voices.py`), or None when nothing usable is saved."""
    key = _load_saved(path).get("preset")
    return preset_named(key) if isinstance(key, str) else None


def save_choice(path: Path | None, engine: str, preset: VoicePreset | None = None) -> None:
    """Remember the voice across restarts. A disk problem is logged, never raised."""
    if path is None:
        return
    tmp = path.with_name(path.name + ".tmp")
    data = {"engine": engine}
    if preset is not None:
        data["preset"] = preset.key
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("Couldn't save the voice choice (%s).", exc)


class VoiceSelector:
    """The one `Synthesizer` the assistant holds; picks the clone or the stock voice chain."""

    def __init__(self, stock: Synthesizer, clone: CloneSynthesizer | None = None, engine: str = "edge",
                 saved_path: Path | None = None, local: KokoroSynthesizer | None = None,
                 sinhala: SinhalaVoice | None = None) -> None:
        self.stock = stock
        self.clone = clone
        self.sinhala = sinhala  # speaks the sentences written in Sinhala script, whichever voice is chosen
        self.local = local  # the voice on this PC, whose preset "change voice" swaps
        self.engine = "edge"
        self.saved_path = saved_path
        self.notice: str | None = None  # said once, before the next reply
        saved_preset = load_preset(saved_path)
        if local is not None and local.preset is not None and saved_preset is not None:
            local.preset = saved_preset  # what Dilshan last chose beats ARVEX_VOICE_PRESET, unless that is "none"
        wanted = load_choice(saved_path) or engine  # what Dilshan last chose beats ARVEX_TTS_ENGINE
        if wanted == "clone" and not self._switch("clone"):
            self.notice = STARTUP_NOTICE  # the saved choice stays on disk for when the clone is ready
            log.warning("The cloned voice is wanted, but your recording or the voice engine is missing; "
                        "starting with the normal voice.")

    def use(self, engine: str) -> bool:
        """Switch voice and save it. False (and no change, nothing saved) when the clone isn't set up."""
        if not self._switch(engine):
            return False
        save_choice(self.saved_path, self.engine, self.preset)
        if self.engine == "clone":
            self.clone.start_warm_up()  # the normal voice speaks until it is loaded
        return True

    @property
    def preset(self) -> VoicePreset | None:
        return self.local.preset if self.local is not None else None

    def use_preset(self, request: str) -> VoicePreset | None:
        """Switch to a preset ("next" or its key) and save it. None when there is no voice on this PC."""
        if self.local is None:
            return None
        # From the clone, "change voice" starts the presets again.
        current = None if self.engine == "clone" else self.local.preset
        preset = next_preset(current) if request == "next" else preset_named(request)
        if preset is None:
            return None
        self.local.preset = preset
        self.engine = "edge"  # a preset is one of ARVEX's own voices, so it also leaves the clone
        save_choice(self.saved_path, self.engine, preset)
        return preset

    def next_is_own(self) -> bool:
        """True when "change voice" should go on to Dilshan's voice: after the last preset, once it is set up."""
        return (self.engine != "clone" and self.local is not None and self.local.preset == PRESETS[-1]
                and self.clone is not None and self.clone.ready)

    def describe(self) -> str:
        """ARVEX's answer to "which voice are you using?"."""
        if self.engine == "clone":
            return WHICH_CLONE
        preset = self.preset
        if preset is None:
            return WHICH_STOCK
        return f"I'm using the {preset.name} voice, number {PRESETS.index(preset) + 1} of {len(PRESETS)}."

    def _switch(self, engine: str) -> bool:
        if engine == "clone":
            if self.clone is None or not self.clone.ready:
                return False
            self.engine = "clone"
        else:
            self.engine = "edge"
        return True

    def take_notice(self) -> str | None:
        notice, self.notice = self.notice, None
        return notice

    async def synthesize(self, text: str) -> bytes:
        if self.sinhala is not None and is_sinhala(text):  # a CPU check only: English makes no extra call
            return await self.sinhala.synthesize(text)
        if self.engine == "clone" and self.clone is not None:
            return await self.clone.synthesize(text)
        return await self.stock.synthesize(text)
