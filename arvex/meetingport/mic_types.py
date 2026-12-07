"""The microphone mutes Meetingport uses: the `CaptureMixer` protocol, `NoMixer` and `MuteResult` (#1473).

Moved out of `mic.py` (#1739), which imports them back.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class CaptureMixer(Protocol):
    """The PC's microphone mutes. Every call blocks; tests use a fake."""

    def app_sessions(self, apps: tuple[str, ...]) -> list[tuple[str, bool]]:
        """(key, muted) for every microphone session of these programs, never ARVEX's. Key: "chrome.exe:1234"."""
        ...

    def set_app_mute(self, key: str, muted: bool) -> None: ...

    def endpoints(self) -> list[tuple[str, bool]]:
        """(device id, muted) for every active microphone device."""
        ...

    def set_endpoint_mute(self, device: str, muted: bool) -> None: ...


class NoMixer:
    """Used where the mutes can't be reached (not Windows, no pycaw): nothing can be muted."""

    def app_sessions(self, apps: tuple[str, ...]) -> list[tuple[str, bool]]:
        raise OSError("no sound control on this PC")

    def set_app_mute(self, key: str, muted: bool) -> None:
        raise OSError("no sound control on this PC")

    def endpoints(self) -> list[tuple[str, bool]]:
        raise OSError("no sound control on this PC")

    def set_endpoint_mute(self, device: str, muted: bool) -> None:
        raise OSError("no sound control on this PC")


@dataclass(frozen=True)
class MuteResult:
    how: str  # "app": the browser's mic is off; "endpoint": the mic device is off (ARVEX is deaf too); "none"
    was_muted: bool  # the mic was already muted before: it stays muted afterwards
