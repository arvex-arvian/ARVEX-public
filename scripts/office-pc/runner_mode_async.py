r"""Light and full mode without waiting (#2289, PR 2b): `drain(names)` / `undrain(names)` start gentle_runner.py's own
light or full mode as a detached, windowless process and return at once.

gentle_runner.set_mode waits for each runner's jobs to finish (up to 2 hours 5 minutes a runner), far too long for a
10-minute Delivery Lead round. So the round starts `gentle_runner.py light|full --capacity N --runners a,b` on its own
and goes on; that process does the gentle Ctrl+C and restart exactly as by hand (nothing is cut off), writes the
drain marks and the "Runner mode" row the health page reads, and appends its output to LOG.

Nothing is started, and the result is [] (the caller tries again later), while:
- another run's drain mark is live for any of these runners (gentle_runner.live_drains): one change at a time;
- the Docker guard holds the runners (runner_pause.runners_may_run, lesson 30): a pause is never undone from here;
- for full mode, it is a weekday 9:00-17:00 Melbourne: DILSHAN stays light then, whoever asks (the pacer or the
  battery guard's resume after charging; the battery guard tries again each round, so full comes at 5pm).
A start that Windows refuses raises OSError, for the caller to log.

Used by the usage pacer's step 3 (usage_pacer_runners.py) and by the battery guard (delivery_lead.runner_drain).
gentle_runner.py re-exports drain and undrain; gentle_runner is imported inside the functions, since it imports this.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
import runner_pause  # noqa: E402 - sits next to this file
import state_file  # noqa: E402 - sits next to this file
import usage_pacer_ladder  # noqa: E402 - Dilshan's weekday 9-5 rule, in one place

LIGHT, FULL = 3, 10  # jobs at once per runner in light and full mode (README: Dilshan's work hours / full speed)
LOG = HERE / "runner_mode_async.log"  # the detached gentle_runner's own output, appended
# no CREATE_NO_WINDOW: Windows ignores it next to DETACHED_PROCESS, which already gives no console (as shrink.py)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
BREAKAWAY = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)  # outlive the round's scheduled task


def _state(state_path: pathlib.Path | None) -> tuple[object, dict]:
    import gentle_runner  # here, not at the top: it imports this module

    return gentle_runner, state_file.load(state_path or gentle_runner.STATE, read_only=True)


def current_mode(state_path: pathlib.Path | None = None) -> str | None:
    """The last mode gentle_runner.py set ("light" or "full"), or None when it never ran or the file is odd."""
    mode = _state(state_path)[1].get("mode")
    return mode if mode in ("light", "full") else None


def held(names: list[str], now: float | None = None, state_path: pathlib.Path | None = None, may_run=None,
         mode: str = "light") -> str:
    """Why a change for `names` must wait ("" when it may start now): a live drain, a Docker guard pause, or (for
    full mode) weekday work hours, when DILSHAN stays light whoever asks (#2289)."""
    now = time.time() if now is None else now
    if mode == "full" and usage_pacer_ladder.dilshan_light(datetime.fromtimestamp(now, timezone.utc)):
        return "weekday 9-5: DILSHAN stays light"
    gr, st = _state(state_path)
    busy = sorted(set(names) & set(gr.live_drains(st, now)))
    if busy:
        return f"{', '.join(busy)} still draining"
    ok, why = (may_run or runner_pause.runners_may_run)()
    return "" if ok else why


def start(mode: str, names: list[str], *, spawn=None, now: float | None = None, state_path: pathlib.Path | None = None,
          log_path: pathlib.Path | None = None, may_run=None) -> list[str]:
    """Starts `mode` for `names` detached. The names it was started for, or [] when it must wait (see held). It never
    waits for the process: the round goes on at once."""
    names = [n for n in names if isinstance(n, str) and n]
    if mode not in ("light", "full") or not names or held(names, now, state_path, may_run, mode):
        return []
    spawn = spawn or subprocess.Popen
    cmd = [sys.executable, str(HERE / "gentle_runner.py"), mode, "--capacity", str(LIGHT if mode == "light" else FULL),
           "--runners", ",".join(names)]
    with open(log_path or LOG, "a", encoding="utf-8") as out:
        try:  # a job that forbids breakaway refuses the first; the second still outlives a normal round's end
            spawn(cmd, cwd=HERE, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                  creationflags=DETACHED | BREAKAWAY, close_fds=True)
        except OSError:
            if not BREAKAWAY:
                raise
            spawn(cmd, cwd=HERE, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                  creationflags=DETACHED, close_fds=True)
    return names


def drain(names: list[str], **kw) -> list[str]:
    """Light mode for `names`, without waiting: fewer jobs at once, running jobs finish. [] when it must wait."""
    return start("light", list(names), **kw)


def undrain(names: list[str], **kw) -> list[str]:
    """Full mode for `names`, without waiting. [] when it must wait."""
    return start("full", list(names), **kw)
