"""The warm black-screen helper for game mode (#1944): `python -m arvex.skills._black_main`. ARVEX starts it once
(`BlackScreens`, `_mode_screens.py`) and keeps it waiting, so "game mode" only has to show windows, not start
Python and tkinter. Its windows (`Blackout`, `_black_windows.py`) are black, borderless, topmost and never take
focus, so the middle screen keeps the keyboard and the game.

It reads JSON lines on stdin and answers each one on stdout with the same `id`:
- `{"op": "show", "id": 1, "rects": [[x, y, w, h], ...]}`: one black window on each rect, and none elsewhere.
  Answer `{"id": 1, "ok": "shown", "n": 3}`. With `"fade_ms"` (0 to 20000) they go slowly from clear to black.
- `{"op": "hide", "id": 2}`: every window down. Answer `{"id": 2, "ok": "hidden"}`.
- `{"op": "quit"}`: close the windows and end.
Anything else gets `{"id": ..., "error": ...}`. Esc twice within `ESC_TWICE_S` hides every window (the escape
hatch, as in Dilshan's prototype) and prints `{"ok": "esc"}`. When stdin closes (ARVEX stopped or crashed) the
windows close and the process ends, so game mode is always off after a restart. No network, no desk.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from ._black_windows import Blackout
from ._sand_stage import esc_down

POLL_MS = 10  # how often the window thread reads the commands that came in
ESC_TWICE_S = 0.8
MAX_RECTS = 8
MAX_FADE_MS = 20_000
MAX_LINE = 4096
EXIT_AFTER_EOF_S = 1.0  # a window thread that hasn't closed by then is ended with the process


def parse_command(line: str) -> dict[str, Any] | None:
    """A checked command, or None when the line isn't one."""
    try:
        cmd = json.loads(line)
    except ValueError:
        return None
    if not isinstance(cmd, dict) or cmd.get("op") not in ("show", "hide", "quit"):
        return None
    if cmd["op"] != "show":
        return cmd
    rects = cmd.get("rects")
    if not isinstance(rects, list) or len(rects) > MAX_RECTS:
        return None
    for r in rects:
        if not isinstance(r, list) or len(r) != 4 or not all(type(v) is int for v in r) or r[2] <= 0 or r[3] <= 0:
            return None
    fade = cmd.get("fade_ms", 0)
    if type(fade) is not int or not 0 <= fade <= MAX_FADE_MS:
        return None
    return {**cmd, "rects": [tuple(r) for r in rects], "fade_ms": fade}


class Helper:
    """Handles the commands that came in, on the window thread. `pump()` is False once it should end."""

    def __init__(self, black: Blackout, inbox: queue.Queue, out: Callable[[dict], None],
                 esc: Callable[[], bool] = esc_down, clock: Callable[[], float] = time.monotonic) -> None:
        self.black, self.inbox, self.out, self.esc, self.clock = black, inbox, out, esc, clock
        self._esc_was_down, self._last_esc = False, -ESC_TWICE_S * 2

    def pump(self) -> bool:
        while True:
            try:
                line = self.inbox.get_nowait()
            except queue.Empty:
                break
            cmd = None if line is None else parse_command(line)
            if line is None or (cmd is not None and cmd["op"] == "quit"):
                return False
            if cmd is None:
                self.out({"id": _id_of(line), "error": "bad command"})
                continue
            try:
                if cmd["op"] == "show":
                    self.out({"id": cmd.get("id"), "ok": "shown", "n": self._show(cmd)})
                else:
                    self.black.hide()
                    self.out({"id": cmd.get("id"), "ok": "hidden"})
            except Exception as exc:  # one failed window never stops the helper answering
                self.out({"id": cmd.get("id"), "error": type(exc).__name__})
        self._check_esc()
        return True

    def _show(self, cmd: dict) -> int:
        fade = cmd["fade_ms"]
        return self.black.show(cmd["rects"], fade) if fade else self.black.show(cmd["rects"])

    def _check_esc(self) -> None:
        down = self.esc()
        pressed, self._esc_was_down = down and not self._esc_was_down, down
        if not pressed or not self.black.up:
            return
        now = self.clock()
        if now - self._last_esc <= ESC_TWICE_S:
            self.black.hide()
            self.out({"ok": "esc"})
        self._last_esc = now


def _id_of(line: str) -> Any:
    try:
        cmd = json.loads(line)
    except ValueError:
        return None
    return cmd.get("id") if isinstance(cmd, dict) else None


def say(msg: dict) -> None:
    print(json.dumps(msg), flush=True)


def read_stdin(inbox: queue.Queue, exit_soon: Callable[[], None] | None = None) -> None:
    """Every line from ARVEX into `inbox`, then None at EOF; then ends the process if the window thread hasn't."""
    try:
        for raw in iter(lambda: sys.stdin.buffer.readline(MAX_LINE), b""):
            inbox.put(raw.decode("utf-8", "replace"))
    except (OSError, ValueError, AttributeError):
        pass
    inbox.put(None)
    (exit_soon or _exit_soon)()


def _exit_soon() -> None:
    time.sleep(EXIT_AFTER_EOF_S)
    os._exit(0)  # the windows go with the process


def main() -> int:
    from ..monitors import list_monitors

    list_monitors()  # makes this process per-monitor DPI aware before any window, as ARVEX's rects are
    import tkinter

    inbox: queue.Queue = queue.Queue()
    black = Blackout(tkinter)
    helper = Helper(black, inbox, say)
    threading.Thread(target=read_stdin, args=(inbox,), name="black-stdin", daemon=True).start()

    def tick() -> None:
        if helper.pump():
            black.root.after(POLL_MS, tick)
        else:
            black.root.quit()

    say({"ok": "ready"})
    try:
        black.root.after(POLL_MS, tick)
        black.root.mainloop()
    finally:
        black.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
