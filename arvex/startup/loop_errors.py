"""The event loop's exception handler (#1966).

On Windows the Proactor loop raises `ConnectionResetError` (WinError 10054, or 10053) inside
`_ProactorBasePipeTransport._call_connection_lost` when the other side (a reloaded face tab, a dropped phone page, a
child process that exited) already closed the socket or pipe. The connection is gone either way, so nothing is lost,
but asyncio's default handler logs it at ERROR and the bug watcher files it. Only that case is logged at DEBUG;
every other loop error still goes to the handler that was there before, as it did.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("arvex")

_HANGUP_WINERRORS = {10053, 10054}  # WSAECONNABORTED, WSAECONNRESET
_HANGUP_CALLBACK = "_call_connection_lost"


def is_hangup(context: dict[str, Any]) -> bool:
    """True only for a peer that hung up, seen by `_call_connection_lost`."""
    exc = context.get("exception")
    reset = isinstance(exc, ConnectionResetError)
    if not reset and not (isinstance(exc, OSError) and getattr(exc, "winerror", None) in _HANGUP_WINERRORS):
        return False
    where = f"{context.get('message', '')} {context.get('handle', '')}"
    return _HANGUP_CALLBACK in where


def install_hangup_handler(loop: asyncio.AbstractEventLoop) -> None:
    """Log a peer's hang-up at DEBUG; pass everything else on unchanged."""
    previous = loop.get_exception_handler()

    def handle(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        if is_hangup(context):
            log.debug("A connection closed from the other side (%s)", type(context["exception"]).__name__)
            return
        if previous is not None:
            previous(loop, context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(handle)
