"""Is Mouse Without Borders (PowerToys) linked? Read-only, for the voice answer and the phone Dashboard (#1875).

The link is a TCP connection on port 15100 or 15101. Only the PC ARVEX runs on can be read (through `psutil`:
no shell, no subprocess, no network); the other PC is "unknown" until something supplies its reading. The three
states are the same words on the Dashboard and in the spoken answer, so the two never disagree.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from typing import Any

PORTS = (15100, 15101)
PCS = ("DILSHAN", "PRIVATE")
LINKED, DOWN, UNKNOWN = "linked", "not linked", "unknown"


def parse_link(connections: Iterable[Any]) -> str:
    """`linked` when a connection on a Mouse Without Borders port is ESTABLISHED, else `not linked`.

    A missing port (PowerToys not running, nothing listening) is `not linked`. `connections` are psutil's
    `sconn` rows (`status`, `laddr`, `raddr`); a row that doesn't look like one is skipped.
    """
    for c in connections:
        if str(getattr(c, "status", "")).upper() != "ESTABLISHED":
            continue
        ports = {getattr(a, "port", None) for a in (getattr(c, "laddr", None), getattr(c, "raddr", None)) if a}
        if ports & set(PORTS):
            return LINKED
    return DOWN


def read_local() -> str:
    """This PC's state. Raises when the connection list can't be read (the caller turns that into unknown)."""
    import psutil

    return parse_link(psutil.net_connections(kind="tcp"))


def local_pc() -> str | None:
    """"DILSHAN" or "PRIVATE" for this PC, None for any other name."""
    name = (os.environ.get("COMPUTERNAME") or "").upper()
    return name if name in PCS else None


def read_states(read: Callable[[], str] | None = None, pc: str | None = None) -> dict[str, str]:
    """{"DILSHAN": state, "PRIVATE": state}: this PC read, the other one unknown."""
    states = {name: UNKNOWN for name in PCS}
    read = read or read_local
    pc = pc if pc is not None else local_pc()
    if pc in states:
        try:
            states[pc] = read()
        except Exception:  # noqa: BLE001 - psutil missing, access denied: unknown, never "not linked"
            pass
    return states


def say(states: dict[str, str]) -> str:
    """One spoken sentence. Unknown is "can't reach", never a failure and never a success."""
    got = {pc: states.get(pc, UNKNOWN) for pc in PCS}
    known = [pc for pc in PCS if got[pc] != UNKNOWN]
    if not known:
        return "I can't check the mouse link right now."
    if len(known) == 1:
        other = next(pc for pc in PCS if pc not in known)
        if got[known[0]] == LINKED:
            return f"Mouse sharing looks linked on {known[0]}, but I can't reach {other} to check."
        return f"Mouse sharing is down on {known[0]}, and I can't reach {other} to check."
    down = [pc for pc in PCS if got[pc] == DOWN]
    if not down:
        return "Mouse sharing is linked on both PCs."
    if len(down) == 2:
        return "Mouse sharing is down on both PCs."
    return f"Mouse sharing is down on {down[0]}."
