"""Global push-to-talk hotkey (works even when the ARVEX window isn't focused)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)


def register_hotkey(
    hotkey: str, callback: Callable[[], None], loop: asyncio.AbstractEventLoop
) -> Callable[[], None] | None:
    """Call `callback` on the event loop whenever `hotkey` is pressed. Returns an unregister function."""
    if not hotkey:
        return None
    try:
        import keyboard
    except ImportError:
        log.warning("The 'keyboard' package is not installed; the global hotkey is disabled.")
        return None
    try:
        handle = keyboard.add_hotkey(hotkey, lambda: loop.call_soon_threadsafe(callback), suppress=False)
    except Exception as exc:  # e.g. needs root on Linux, or an invalid key name
        log.warning("Couldn't register hotkey %r (%s). Click the face or press Space in the UI instead.", hotkey, exc)
        return None
    log.info("Hotkey %s ready", hotkey)
    return lambda: keyboard.remove_hotkey(handle)
