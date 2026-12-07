"""The sand show overlay (#1719 part C1): `python -m arvex.skills._sand_main --show wake --start-at <epoch ms>
--host private|dilshan [--joined]`. ARVEX starts it (`SandScreens.play`) as a child process, so the 60 fps
drawing, tkinter's own main loop and its DPI setting never touch ARVEX's event loop, mic or windows. `--joined`
(part C2) plays the whole route's timeline, so this PC's sand lines up with the other laptop's.

It reads the route, opens black overlay windows on this PC's route screens only, plays the show on the clock
(`--start-at`, so a late start skips ahead), then closes them. Each window is up only while the sand is on its
screen (`SandModel.span`), so the other displays keep the normal ARVEX background meanwhile. It prints
`ready late_ms=<n>` once the windows are up and `done <reason> ...` at the end (`late` when the windows came up
after the show was over). No network, no lights, no desk: the lights and the
desk are ARVEX's own parts.

It ends at the show's end, or at once on: Esc, ARVEX closing its stdin (stopped, or ARVEX gone), a frame loop
frozen for 2 s, or 4 s past the show's planned end. The windows close in a `finally`, and when the watchdog has
to end the process Windows removes them with it.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ._sand_draw import SandArt
from ._sand_model import OVERRUN_S
from ._sand_route import HOSTS, ROUTE_FILE, load_route, local_screens, show_model
from ._sand_stage import Stage, below_normal, esc_down, fine_timer

FPS = 60
FROZEN_S = 2.0  # a frame loop that hasn't ticked for this long is stuck: end the process


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="arvex.skills._sand_main")
    p.add_argument("--show", choices=("wake", "sleep"), required=True)
    p.add_argument("--start-at", type=int, required=True, help="epoch ms when the show's clock is 0")
    p.add_argument("--host", choices=HOSTS, required=True)
    p.add_argument("--config", type=Path, default=ROUTE_FILE)
    p.add_argument("--joined", action="store_true", help="both laptops play: the whole route's timeline (part C2)")
    return p.parse_args(argv)


def end_reason(t: float, total: float, tick_age: float, stdin_closed: bool) -> str:
    """Why the watchdog ends the process now, or "" to let it run."""
    if stdin_closed:
        return "stopped"
    if tick_age > FROZEN_S:
        return "frozen"
    if t > total + OVERRUN_S:
        return "overrun"
    return ""


class Player:
    """The frame loop: draw at `FPS` on the stage until the show ends, Esc or `quit_reason` is set."""

    def __init__(self, stage: Any, art: SandArt, clock: Callable[[], float], total: float,
                 esc: Callable[[], bool] = esc_down, perf: Callable[[], float] = time.perf_counter,
                 spans: dict[str, tuple[float, float] | None] | None = None) -> None:
        self.stage, self.art, self.clock, self.total, self.esc, self.perf = stage, art, clock, total, esc, perf
        self.spans = spans  # each window is up only in its span (`SandModel.span`); None: always up
        self.reason = ""
        self.quit_reason = ""  # set from the watchdog thread; read on the next tick
        self.frames, self.sum_ms = 0, 0.0
        self.last_tick = perf()
        self._next = self.last_tick

    def play(self) -> str:
        """Run until the show ends; the windows are closed after, whatever happened."""
        try:
            self.stage.after(20, self.tick)
            self.stage.mainloop()
        finally:
            self.stage.close()
        return self.reason or "closed"

    def tick(self) -> None:
        if self.reason:
            return
        started = self.last_tick = self.perf()
        try:
            t = self.clock()
            if self.quit_reason or self.esc():
                return self._end(self.quit_reason or "esc")
            if t >= self.total:  # "late": the windows came up after the show was over, so nothing could draw
                return self._end("finished" if self.frames else "late")
            canvases = self.stage.canvases if self.spans is None else self._shown(t)
            if t >= -0.5:
                self.art.frame(t, canvases)
                self.stage.paint()
                self.frames += 1
                self.sum_ms += (self.perf() - started) * 1000
            self._next = max(self._next + 1 / FPS, self.perf() - 0.05)
            self.stage.after(max(1, int((self._next - self.perf()) * 1000)), self.tick)
        except Exception as exc:  # one bad frame must never leave the screens black
            self._end(f"error-{type(exc).__name__}")

    def _shown(self, t: float) -> dict[str, Any]:
        """Put each window up or down for time t; the canvases of the ones up (hidden ones aren't drawn)."""
        up = {}
        for sid, canvas in list(self.stage.canvases.items()):
            span = (self.spans or {}).get(sid)
            on = span is not None and span[0] <= t < span[1]
            self.stage.show(sid, on)
            if on:
                up[sid] = canvas
        return up

    def _end(self, reason: str) -> None:
        self.reason = reason
        self.stage.quit()

    def summary(self) -> str:
        return f"frames={self.frames} avg_ms={self.sum_ms / max(self.frames, 1):.1f}"


def say(line: str) -> None:
    print(line, flush=True)


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    cfg = load_route(args.config)
    if cfg is None:
        say("done no-route")
        return 1
    from ..monitors import list_monitors  # also makes this process per-monitor DPI aware, before any window

    rects = local_screens(cfg, args.host, list_monitors())
    model = show_model(cfg, args.show, rects, args.joined)
    if not rects or not model.segs:
        say("done no-screens")
        return 0
    import tkinter

    fine_timer()
    player = Player(Stage(rects, tkinter), SandArt(model, {sid: (r[2], r[3]) for sid, r in rects.items()}),
                    lambda: (time.time() * 1000 - args.start_at) / 1000, model.total,
                    spans={sid: model.span(sid) for sid in rects})
    say(f"ready late_ms={max(0, round(player.clock() * 1000))}")  # how far into the show the windows came up
    below_normal()  # started at normal priority so it is up in time (#1961); the drawing never slows the mic
    threading.Thread(target=_watchdog, args=(player,), name="sand-watchdog", daemon=True).start()
    reason = player.play()
    say(f"done {reason} {player.summary()}")
    return 0


def _watchdog(player: Player) -> None:
    stdin_closed = threading.Event()
    threading.Thread(target=_wait_for_eof, args=(stdin_closed,), daemon=True).start()
    while not player.reason:
        time.sleep(0.1)
        reason = end_reason(player.clock(), player.total, player.perf() - player.last_tick, stdin_closed.is_set())
        if reason == "stopped":
            player.quit_reason = reason  # the frame loop closes the windows on its next tick
            time.sleep(0.3)
        if reason and not player.reason:
            say(f"done {reason} {player.summary()}")
            os._exit(0)  # the windows go with the process


def _wait_for_eof(closed: threading.Event) -> None:
    """ARVEX holds our stdin open while the show may play; EOF means it stopped the show or is gone."""
    if sys.stdin is None:
        return  # started without a stdin: ARVEX's terminate is the only stop
    try:
        sys.stdin.buffer.read()
    except (OSError, ValueError):
        pass
    closed.set()


def run(argv: list[str] | None = None) -> None:
    """Run the show and end the process at once. A normal exit tears down Tk and Python with the stdin and
    watchdog threads still running, and on Windows that teardown crashed with 0xC0000005 after every show (#1961);
    `os._exit` skips it, as the watchdog already does, and the windows are already closed."""
    code = 1
    try:
        code = main(argv)
    except Exception as exc:  # #2210: os._exit below would lose it, so ARVEX's log would show only "code 1"
        traceback.print_exc()  # the whole error, in ARVEX's debug lines
        print(f"done error {type(exc).__name__}", flush=True)  # a "done" line: ARVEX logs it at info
    finally:  # a Tk error still ends here, not in the crashing teardown (review of #1971)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


if __name__ == "__main__":
    run()
