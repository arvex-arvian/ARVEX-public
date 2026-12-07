"""The keyboard skill's errors, `Combo`, `Focus`, the adapter protocol and `UnavailableAdapter`. Split from
keyboard.py (#1748)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ._keyboard_text import CANT, MODS


class KeyboardUnavailable(Exception):
    """This machine can't do that (not Windows, comtypes missing, the focus check failed)."""


class FocusUnknown(KeyboardUnavailable):
    """The focus check could not run (no window, UI Automation failed): treated like a password field."""


class FocusChanged(Exception):
    """The foreground window is not the one that was checked."""


class InputBlocked(Exception):
    """Windows took none or only some of the keys (for example an elevated window)."""


@dataclass(frozen=True)
class Combo:
    """One key combination, already checked against the allow-list."""

    mods: frozenset[str]
    key: str

    def spoken(self) -> str:
        names = {"pageup": "Page Up", "pagedown": "Page Down", "esc": "Escape"}
        key = names.get(self.key, self.key.upper() if len(self.key) <= 3 else self.key.title())
        return "+".join([m.title() for m in MODS if m in self.mods] + [key])


@dataclass(frozen=True)
class Focus:
    hwnd: int
    is_password: bool
    exe: str = ""  # the front window's program; "" if unknown, and then nothing is typed


class KeyboardAdapter(Protocol):
    """Every call blocks, so the tools run it with asyncio.to_thread."""

    def focus(self) -> Focus: ...  # raises KeyboardUnavailable if it can't tell
    def modifiers_held(self) -> bool: ...  # Ctrl, Alt or Win physically down
    def type_text(self, text: str, hwnd: int) -> None: ...  # raises FocusChanged, InputBlocked
    def press(self, combo: Combo, hwnd: int) -> None: ...


class UnavailableAdapter:
    """Used off Windows or without comtypes: every call says so."""

    def __init__(self, why: str = "") -> None:
        self.why = why

    def _no(self, *args, **kwargs):
        raise KeyboardUnavailable(self.why or CANT)

    focus = modifiers_held = type_text = press = _no
