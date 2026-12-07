"""Only one starter (#1097): a second `arvex.starter` (venv or system Python) leaves quietly when one already holds
its port, and names any other program that holds it. Read-only: nothing is ever stopped.
"""

from __future__ import annotations

import logging

from . import ports
from .starter_procs import clashing_port

log = logging.getLogger("arvex.starter")


def port_refused(port: int, face_port: int, phone_port: int) -> int | None:
    """The exit code when the starter must not open `port`: it is one of ARVEX's own, or something holds it."""
    clash = clashing_port(port, face_port, phone_port)
    if clash:
        log.error("ARVEX_STARTER_PORT %d is the same as %s. Give the starter a port of its own.", port, clash)
        return 1
    return already_held(port)


def already_held(port: int) -> int | None:
    """The exit code when something already holds the starter's port: 0 for another starter, 1 for anything else.
    None when the port is free or its holder can't be told, so the starter goes on and binds."""
    held = ports.holder(port)
    if held is None or held.kind == ports.SELF:
        return None
    if held.kind == ports.STARTER:
        log.info("A starter is already running (process %d), so this one closes.", held.pid)
        return 0
    log.error("%s %s", ports.busy_text("starter", port, held), ports.holder_line(port, held))
    return 1


def bind_failed(port: int, exc: OSError) -> int:
    """The exit code after the bind itself failed: looked at again, since the port may have been taken just now."""
    code = already_held(port)
    if code is None:
        log.error("The starter couldn't open port %d (%s). Is it running already? Set ARVEX_STARTER_PORT "
                  "to a free one.", port, type(exc).__name__)
        return 1
    return code
