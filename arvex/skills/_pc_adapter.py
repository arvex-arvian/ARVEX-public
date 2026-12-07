"""What a PC adapter can do, the error when it can't, and the adapter used off Windows (#1748)."""

from __future__ import annotations

from typing import Protocol

from ._pc_text import CANT, MediaKey


class PcUnavailable(Exception):
    """This machine can't do that (not Windows, pycaw missing, no speaker)."""


class PcAdapter(Protocol):
    """Every call blocks, so the tools run it with asyncio.to_thread."""

    def volume(self) -> tuple[int, bool]: ...
    def set_volume(self, percent: int) -> None: ...
    def set_mute(self, muted: bool) -> None: ...
    def media_key(self, key: MediaKey) -> None: ...
    def brightness(self) -> int | None: ...
    def set_brightness(self, percent: int) -> bool: ...
    def lock(self) -> None: ...
    def sleep(self) -> None: ...
    def shutdown(self) -> None: ...


class UnavailableAdapter:
    """Used off Windows or without pycaw: every call says so."""

    def __init__(self, why: str = "") -> None:
        self.why = why

    def _no(self, *args, **kwargs):
        raise PcUnavailable(self.why or CANT)

    volume = set_volume = set_mute = media_key = brightness = set_brightness = lock = sleep = shutdown = _no
