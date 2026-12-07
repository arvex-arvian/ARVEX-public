"""Who holds one of ARVEX's ports (#1097): ARVEX itself, another ARVEX, the starter or another program.

Read-only, with psutil (already a dependency): no subprocess, no network call, and nothing is ever stopped.
The command line goes only into the log, redacted and cut short; a push or a spoken line names only the program
and its process id. Any psutil or OS error counts as "don't know" (None), so start-up goes on as before.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

from .starter_procs import is_arvex_command, is_starter_command

log = logging.getLogger(__name__)

SELF, ARVEX, STARTER, FOREIGN = "self", "arvex", "starter", "foreign"
MAX_CMDLINE = 200  # characters of a holder's command line in the log
HIDDEN = "***"

# A value after a secret-looking flag or variable, then any long token-like run of characters.
_SECRET_ARG = re.compile(r"(?i)(--?(?:token|key|password|passwd|pwd?|secret|api[-_]?key)[= ]|\w*(?:_TOKEN|_KEY|"
                         r"_SECRET|PASSWORD)=)\S+")
_URL_PASSWORD = re.compile(r"(://[^\s/:@]+:)[^\s/@]+@")  # the password in http://user:pass@host
_LONG_RUN = re.compile(r"[A-Za-z0-9+=_-]{24,}")


@dataclass(frozen=True)
class Holder:
    pid: int
    name: str  # "python.exe"; "" when Windows won't say (an elevated or system process)
    cmdline: str  # redacted and cut to MAX_CMDLINE: for the log only
    kind: str  # SELF, ARVEX, STARTER or FOREIGN

    @property
    def label(self) -> str:
        """The program's name for a person: its name, or "a program" when Windows won't say."""
        return self.name or "a program"


def redact(cmdline: list[str]) -> str:
    """The command line as one string with secrets masked, cut to MAX_CMDLINE characters."""
    text = " ".join(cmdline)
    text = _SECRET_ARG.sub(lambda m: m.group(1) + HIDDEN, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + HIDDEN + "@", text)
    text = _LONG_RUN.sub(HIDDEN, text)
    return text if len(text) <= MAX_CMDLINE else text[: MAX_CMDLINE - 1] + "…"


def _kind(pid: int, cmdline: list[str], own_pid: int, arvex_pid: int | None) -> str:
    if pid == own_pid:
        return SELF
    if is_starter_command(cmdline):
        return STARTER
    if (arvex_pid is not None and pid == arvex_pid) or is_arvex_command(cmdline):
        return ARVEX
    return FOREIGN


def _other_arvex() -> int | None:
    from . import lifeline  # lazy: lifeline reads its record file only when asked

    try:
        return lifeline.other_run(lifeline.EXIT_FILE)
    except OSError:
        return None


def holder(port: int, *, own_pid: int | None = None, arvex_pid: int | None = None,
           psutil_module=None) -> Holder | None:
    """The process listening on `port` on any local address, or None when it's free or can't be told.
    Blocking (it lists the PC's connections): call it from a thread on the event loop."""
    psutil = psutil_module
    if psutil is None:
        try:
            import psutil  # lazy: tests pass a fake module
        except ImportError:
            return None
    try:  # the first listener only: two on one port (127.0.0.1 and 0.0.0.0) still need just one name in the message
        pid = next((c.pid for c in psutil.net_connections(kind="tcp")
                    if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr[1] == port and c.pid), None)
    except (psutil.Error, OSError) as exc:
        log.debug("Couldn't list the PC's ports (%s)", type(exc).__name__)
        return None
    if pid is None:
        return None
    name, cmdline = "", []
    try:
        proc = psutil.Process(pid)
        name = proc.name() or ""
        cmdline = proc.cmdline() or []
    except (psutil.Error, OSError) as exc:  # AccessDenied for an elevated program, or it just ended
        log.debug("Couldn't read process %d (%s)", pid, type(exc).__name__)
    if arvex_pid is None:
        arvex_pid = _other_arvex()
    own = os.getpid() if own_pid is None else own_pid
    return Holder(pid, name, redact(cmdline), _kind(pid, cmdline, own, arvex_pid))


def holder_line(port: int, h: Holder) -> str:
    """The log line naming a port's holder, with its redacted command line."""
    return f"Port {port} is held by {h.label} (process {h.pid}): {h.cmdline or 'command line unknown'}"


def busy_text(role: str, port: int, h: Holder, *, named: bool = True) -> str:
    """What Dilshan is told (console, push or voice) when another program holds `role`'s port. No command line.
    `named=False` leaves the program's name out, for a push: the ntfy server may be public, and a name can say
    what runs on the PC."""
    label = h.label if named else "a program"
    if role == "face":
        return (f"Something else is using ARVEX's face address ({port}): {label}, process {h.pid}. "
                "Close it and start me again.")
    if role == "phone":
        return f"Something else is using my phone address: {label}. The phone app won't reach me until it's closed."
    return f"Something else is using the starter's address ({port}): {label}, process {h.pid}."


def port_report(wanted: dict[str, int]) -> list[tuple[str, int, Holder | None]]:
    """Each named port with its holder (None = free), for "what's using your ports?". Blocking, like holder()."""
    return [(role, port, holder(port)) for role, port in wanted.items()]
