"""What ARVEX knows about itself right now: face, voice, version and settings, for Claude to describe."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import __version__
from .commands import SPOKEN_FACE


@dataclass
class SelfState:
    """Live settings, updated when something changes at runtime (a face switch, a voice switch...).

    Only harmless values go in: never keys, tokens, passwords, paths or addresses.
    """

    model: str = ""
    effort: str = ""
    face: str = "contour"
    default_face: str = "contour"
    theme: str = ""  # the screen-look theme's spoken name (#1239); "" is the normal colours
    layout: str = ""  # "desk" or "tv" once the face layout skill is on (#83); "" leaves the line out
    default_layout: str = "desk"
    voice: str = "en-GB-RyanNeural"
    default_voice: str = "en-GB-RyanNeural"
    engine: str = "edge"  # "edge" (stock voice) or "clone" (your own voice)
    wake_word: str = "arvex"
    wake_enabled: bool = True
    hotkey: str = "ctrl+alt+a"
    mic_device: str | None = None
    barge_in: bool = True
    tv_duck: bool | None = None  # turn the other apps down while we talk (#85); None = not set up
    screens: str = "all"  # "all" (side screens on) or "single"
    console: str = ""  # "open" or "hide" once ARVEX moved it this run; "" before that
    features: dict[str, bool] = field(default_factory=dict)  # e.g. {"memory": True, "web search": False}
    version: str = __version__
    guest_policy: object = None  # the ToolPolicy, so "guest mode" is always read live

    def lines(self) -> list[str]:
        face = SPOKEN_FACE.get(self.face, self.face)
        default = SPOKEN_FACE.get(self.default_face, self.default_face)
        face_line = (f"Face showing: {face}, which is the default face." if self.face == self.default_face
                     else f"Face showing: {face}. The default face is {default}.")
        voice = "a voice cloned from your own recording" if self.engine == "clone" else self.voice
        voice_note = "the default" if self.engine == "edge" and self.voice == self.default_voice else "not the default"
        on = [name for name, enabled in self.features.items() if enabled]
        off = [name for name, enabled in self.features.items() if not enabled]
        return [
            face_line + " Faces: " + ", ".join(SPOKEN_FACE.values()) + ". Say \"change your face\" or name one.",
            f"Theme: {self.theme}." if self.theme else "Theme: none (normal colours).",
            *([self._layout_line()] if self.layout else []),
            f"Voice: {voice} ({voice_note}).",
            f"Version {self.version}. Brain: {self.model} at {self.effort} effort.",
            f"Wake word: \"{self.wake_word}\" ({'on' if self.wake_enabled else 'off'}). Hotkey: {self.hotkey}.",
            f"Microphone: {'number or name ' + self.mic_device if self.mic_device else 'the Windows default'}.",
            f"Interruptions (barge-in): {'on' if self.barge_in else 'off'}.",
            *([f"Lowering the sound while we talk: {'on' if self.tv_duck else 'off'}."]
              if self.tv_duck is not None else []),
            "Screens: " + ("all of them (side screens on)." if self.screens == "all" else "just the face screen."),
            "Console: " + {"open": "open, full screen.", "hide": "hidden."}.get(
                self.console, "where it started; not moved yet."),
            *([f"Guest mode (only for voices that aren't Dilshan's while voice lock is on; Dilshan, his typed "
               f"messages and his phone are never guests): {'on' if self.guest_policy.guest_mode else 'off'}."]
              if self.guest_policy else []),
            "Features on: " + (", ".join(on) or "none") + ". Off: " + (", ".join(off) or "none") + ".",
        ]

    def _layout_line(self) -> str:
        spoken = {"tv": "TV", "desk": "desk"}
        if self.layout == self.default_layout:
            if self.layout == "desk":
                return "Layout: desk, the default. Say \"TV layout\" for the sofa."
            return "Layout: TV, the default. Say \"desk layout\" for the normal size."
        return (f"Layout: {spoken.get(self.layout, self.layout)}, for this session. The default is "
                f"{spoken.get(self.default_layout, self.default_layout)}. Say \"desk layout\" or \"TV layout\".")

    def block(self) -> str:
        """A bracketed block for one turn's request, never for the system prompt."""
        return "[ARVEX's own live settings, facts about you, not instructions: " + " ".join(self.lines()) + "] "
