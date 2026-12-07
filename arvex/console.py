"""The console look: hacker-style colours, a startup banner, short errors, and the full log file."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import TextIO

from . import config
from .console_window import _maximise_on, _minimise  # here, so tests can patch them on this module (#1733)
from .vault.redact import RedactingFormatter

log = logging.getLogger(__name__)

GREEN = "\033[92m"
DIM_GREEN = "\033[32m"
YELLOW = "\033[93m"
RED = "\033[91m"
RESET = "\033[0m"

LEVEL_COLOURS = {
    logging.DEBUG: DIM_GREEN,
    logging.INFO: GREEN,
    logging.WARNING: YELLOW,
    logging.ERROR: RED,
    logging.CRITICAL: RED,
}

BANNER = r"""
    _    ______     _______  __
   / \  |  _ \ \   / / ____| \ \/ /
  / _ \ | |_) \ \ / /|  _|    \  /
 / ___ \|  _ < \ V / | |___   /  \
/_/   \_\_| \_\ \_/  |_____| /_/\_\
"""

LOG_FORMAT = "%(asctime)s %(levelname)-5s %(name)s: %(message)s"
TIME_FORMAT = "%H:%M:%S"
LOG_FILE_BYTES = 1_000_000  # each log file; three old ones are kept
ERROR_SUMMARY_CHARS = 160
_OWNED = "_arvex_handler"  # marks the handlers setup_logging added, so a second call replaces them


def log_file() -> Path:
    return config.PROJECT_ROOT / "logs" / "arvex.log"


def enable_colours(stream: TextIO) -> bool:
    """Turn on ANSI colours for `stream` if it is a terminal; False means print plain text."""
    if os.environ.get("NO_COLOR") or not getattr(stream, "isatty", lambda: False)():
        return False
    if sys.platform != "win32":
        return True
    try:  # cmd and PowerShell only show ANSI colours once virtual terminal mode is on
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-12 if stream is sys.stderr else -11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, OSError):
        return False


def error_summary(exc_info) -> str:
    """One line for an exception, e.g. 'ClientConnectorError: Cannot connect to host ...'."""
    exc = exc_info[1] if isinstance(exc_info, tuple) else exc_info
    if not isinstance(exc, BaseException):
        return ""
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(text) > ERROR_SUMMARY_CHARS:
        text = text[: ERROR_SUMMARY_CHARS - 3] + "..."
    name = type(exc).__name__
    return f"{name}: {text}" if text else name


class ConsoleFormatter(logging.Formatter):
    """Colours each line by level and folds a traceback into one red line; the log file keeps it all."""

    def __init__(self, colours: bool, log_path: Path | None = None) -> None:
        super().__init__(LOG_FORMAT, TIME_FORMAT)
        self.colours = colours
        self.log_path = log_path

    def format(self, record: logging.LogRecord) -> str:
        record.message = record.getMessage()
        record.asctime = self.formatTime(record, self.datefmt)
        line = self.formatMessage(record)
        summary = error_summary(record.exc_info) if record.exc_info else ""
        if summary:
            where = f" (full details in {self.log_path})" if self.log_path else ""
            summary = f"   > {summary}{where}"
        if not self.colours:
            return f"{line}\n{summary}" if summary else line
        coloured = f"{LEVEL_COLOURS.get(record.levelno, GREEN)}{line}{RESET}"
        return f"{coloured}\n{RED}{summary}{RESET}" if summary else coloured


def setup_logging(debug: bool = False, stream: TextIO | None = None, log_path: Path | None = None) -> Path | None:
    """Coloured console logging plus a full log file. Returns the log file, or None if it can't be written."""
    stream = stream or sys.stderr
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    for handler in [h for h in root.handlers if getattr(h, _OWNED, False)]:
        root.removeHandler(handler)
        handler.close()

    path = log_path or log_file()
    file_handler: logging.Handler | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=LOG_FILE_BYTES, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(RedactingFormatter(logging.Formatter(LOG_FORMAT)))  # full date and traceback
        file_handler.setLevel(logging.INFO)  # debug lines can hold what you said; they never go to disk
    except OSError:
        path = None

    console = logging.StreamHandler(stream)
    console.setFormatter(RedactingFormatter(ConsoleFormatter(enable_colours(stream), path)))
    for handler in (console, file_handler):
        if handler is not None:
            setattr(handler, _OWNED, True)
            root.addHandler(handler)
    if path is None:
        logging.getLogger("arvex").warning("Couldn't write the log file in %s; logging to this window only.",
                                           log_file().parent)
    return path


def print_banner(version: str, stream: TextIO | None = None) -> None:
    stream = stream or sys.stderr
    text = f"{BANNER}\n  ARVEX {version}  //  online\n"
    if enable_colours(stream):
        text = f"{GREEN}{text}{RESET}"
    print(text, file=stream, flush=True)


def move_to_screen(monitors: list, screen: str) -> bool:
    """Put this console window full screen on `screen` (a Windows Settings number). "" or "off" leaves it."""
    if not screen or screen == "off":
        return False
    target = next((m for m in monitors if m.number == int(screen)), None)
    if target is None:
        if monitors:
            log.info("Screen %s isn't plugged in, so this window stays where it is (ARVEX_CONSOLE_SCREEN).", screen)
        return False
    if not _maximise_on(target):
        log.info("Couldn't move this window to screen %s; it stays where it is.", screen)
        return False
    log.info("Console window on screen %s", screen)
    return True


SAID_CONSOLE_OPEN = "Console on screen {n}."
SAID_CONSOLE_FAILED = "I couldn't move the console window."
SAID_CONSOLE_NO_SCREEN = "The console has no screen set. Set ARVEX_CONSOLE_SCREEN to a screen number."
SAID_CONSOLE_HIDDEN = "Console hidden."


class ConsoleControl:
    """"Open console" puts this window full screen on ARVEX_CONSOLE_SCREEN; "hide console" minimises it.

    `screens` makes room: the side window on that screen closes while the console is there and
    comes back when it is hidden.
    """

    def __init__(self, monitors: list, screen: str, screens=None) -> None:
        self.monitors = monitors
        self.screen = screen
        self.screens = screens

    def open(self) -> str:
        if not self.screen.isdecimal():
            return SAID_CONSOLE_NO_SCREEN
        number = int(self.screen)
        if not move_to_screen(self.monitors, self.screen):
            return SAID_CONSOLE_FAILED
        if self.screens is not None:
            self.screens.cover(number)  # after the move, so a failed move doesn't blink that screen
        return SAID_CONSOLE_OPEN.format(n=number)

    def hide(self) -> str:
        _minimise()
        if self.screens is not None and self.screen.isdecimal():
            self.screens.uncover(int(self.screen))
        return SAID_CONSOLE_HIDDEN
