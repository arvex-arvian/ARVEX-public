"""The Windows desktop toast channel."""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable

from .policy import Urgency

log = logging.getLogger("arvex.notify.channels")  # one logger name for the channels, as before the split

DESKTOP_TIMEOUT = 10.0  # seconds to hand a toast to Windows


def _timeout() -> float:
    """DESKTOP_TIMEOUT as `arvex.notify.channels` has it now, so a patch on that public name still applies."""
    from . import channels  # here, not at the top: channels imports this module

    return channels.DESKTOP_TIMEOUT


def _load_winotify():
    """The winotify module, or None off Windows or when it isn't installed."""
    if sys.platform != "win32":
        return None
    try:
        import winotify
    except ImportError:
        return None
    return winotify


class DesktopChannel:
    """A real Windows toast. Clicking it opens the face at this PC's own server address, nothing else."""

    name = "desktop"

    def __init__(self, url: str, enabled: Callable[[], bool] = lambda: True, loader=_load_winotify) -> None:
        self._url = url  # from the server settings, never from alert text
        self._enabled = enabled
        self._loader = loader

    @property
    def configured(self) -> bool:
        try:
            return bool(self._enabled()) and self._loader() is not None
        except Exception:
            return False

    def _show(self, winotify, text: str, urgency: Urgency) -> None:
        urgent = urgency is Urgency.URGENT
        toast = winotify.Notification(app_id="ARVEX", title="ARVEX", msg=text,
                                      duration="long" if urgent else "short", launch=self._url)
        toast.set_audio(winotify.audio.Reminder if urgent else winotify.audio.Default, loop=False)
        toast.show()

    async def send(self, text: str, urgency: Urgency) -> bool:
        try:
            winotify = self._loader()
            if winotify is None or not self._enabled():
                return False
            await asyncio.wait_for(asyncio.to_thread(self._show, winotify, text, urgency), _timeout())
            log.debug("Desktop toast shown (%d characters).", len(text))
            return True
        except Exception as exc:  # a toast library error must never stop an alert reaching the face
            log.warning("Desktop toast failed: %s", type(exc).__name__)
            return False
