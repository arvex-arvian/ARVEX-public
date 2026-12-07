"""The clipboard adapter interface, its errors and the off-Windows adapter. Split from clipboard.py (#1748)."""

from __future__ import annotations

from typing import Protocol

from ._clipboard_text import CANT


class ClipboardBusy(Exception):
    """Another app still has the clipboard open after the retries."""


class ClipboardUnavailable(Exception):
    """This machine has no clipboard ARVEX can reach (not Windows)."""


class ClipboardPrivate(Exception):
    """A password manager marked the item private; its text is not read."""


class ClipboardAdapter(Protocol):
    """Every call blocks, so the tools run it with asyncio.to_thread."""

    def read_text(self) -> str | None:  # None: empty, or an image or files (no text format)
        ...  # raises ClipboardPrivate, checked in the same open as the read

    def write_text(self, text: str) -> None: ...
    def clear(self) -> None: ...


class UnavailableAdapter:
    """Used off Windows: every call says so."""

    def __init__(self, why: str = "") -> None:
        self.why = why

    def _no(self, *args, **kwargs):
        raise ClipboardUnavailable(self.why or CANT)

    read_text = write_text = clear = _no
