r"""PRIVATE takes no new jobs while Dilshan uses it or memory is low (#1665).

On 16 Nov PRIVATE had 0.6 GB free with 3 office jobs running while Dilshan worked on it. So, every minute, as SYSTEM
(a scheduled task with "don't start a new instance"), this script takes one step and exits:

- **in use** (keyboard or mouse input in the last 5 minutes, from activity_probe.py's file) or **low memory** (under
  2 GB free, `GlobalMemoryStatusEx`): the runner gets Ctrl+C once, the same gentle stop as light mode (#1617).
  act_runner takes no new job, finishes the running ones and exits. Later rounds only look whether it has exited.
  Nothing here runs `docker stop`, ends the task or kills a process.
- It starts the runner again (`schtasks /Run "ARVEX runner"`) only after 15 minutes in a row with no input and at
  least 2 GB free (a key press starts the 15 minutes again). A runner that died: private_watchdog.py (#2358).
- The probe file missing, older than 3 minutes or broken (or memory unreadable): 2 jobs at once, never 3. Logged once
  per spell. A runner at 3 is drained gently and restarted at 2; going back up to 3 is only written to its config
  and applies at its next restart, so a raise never holds up running jobs.
- Not while the Docker guard holds a pause (`runner_pause.runners_may_run`, lesson 30).

Thresholds and paths: private_pause_config.py. State: private_pause_state.json next to this file, the log:
private_pause.log (one line per change, cut at 512 KB). `python private_pause.py --status` prints the state line.
"""
from __future__ import annotations

import argparse
import ctypes
import math
import pathlib
import sys
import time
from dataclasses import dataclass

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path, not as a package
import private_watchdog  # noqa: E402 - sits next to this file
import state_file  # noqa: E402 - sits next to this file
from private_pause_config import ACTIVITY, FALLBACK, FULL, IN_USE, LOW_MEM_GB, QUIET, RUNNER, RUNNERS, STALE  # noqa: E402 - sits next to this file
from runner_change import WAIT, current_capacity, with_capacity  # noqa: E402 - sits next to this file
from runner_pause import runners_may_run  # noqa: E402 - sits next to this file
from runner_windows import Windows  # noqa: E402 - sits next to this file

STATE = HERE / "private_pause_state.json"
LOG = HERE / "private_pause.log"
LOG_MAX = 512 * 1024
PAUSES = ("in use", "low memory")


@dataclass(frozen=True)
class Reading:
    idle_s: int | None  # seconds without input when the probe wrote it; None: unknown
    at: float  # when the probe wrote it
    free_gb: float | None  # None: unknown


class _Mem(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32)] + [
        (f, ctypes.c_uint64) for f in ("total", "avail", "total_page", "avail_page", "total_virt", "avail_virt", "ext")]


def free_gb() -> float | None:
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]  # Windows only
    except AttributeError:
        return None
    m = _Mem()
    m.dwLength = ctypes.sizeof(_Mem)
    return m.avail / 1024 ** 3 if kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None


def read(now: float, path: pathlib.Path = ACTIVITY, mem=free_gb) -> Reading:
    """The probe's file and free memory. A missing, stale, future or broken file is unknown (`tick` logs that once)."""
    got = state_file.load(path, lambda _msg: None, read_only=True)
    idle, at = got.get("idle_s"), got.get("at")
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (idle, at))
    if not ok or idle < 0 or not now - STALE <= at <= now + 60:
        return Reading(None, now, mem())
    return Reading(int(idle), float(at), mem())


def want(r: Reading, st: dict, now: float) -> tuple[str | None, int]:
    """(reason, 0) for a pause, or (None, jobs at once). Updates when input and low memory were last seen."""
    if r.idle_s is not None:
        st["input_at"] = max(st.get("input_at") or 0, r.at - r.idle_s)
    if r.free_gb is not None and r.free_gb < LOW_MEM_GB:
        st["low_at"] = now
    if r.idle_s is not None and now - st["input_at"] < IN_USE:
        return "in use", 0
    if r.free_gb is not None and r.free_gb < LOW_MEM_GB:
        return "low memory", 0
    held = st.get("mode") in ("paused", "draining") and st.get("reason") in PAUSES
    if held and now - max(st.get("input_at") or 0, st.get("low_at") or 0) < QUIET:
        return st["reason"], 0  # not 15 quiet minutes in a row yet
    return None, FULL if r.idle_s is not None and r.free_gb is not None else FALLBACK


def tick(r: Reading, st: dict, now: float, win, log, may_run=runners_may_run) -> None:
    """One step. `win` is runner_windows.Windows (a fake in tests). Ctrl+C goes only to a runner not yet draining."""
    reason, cap = want(r, st, now)
    unknown = r.idle_s is None or r.free_gb is None
    if unknown and not st.get("told_unknown"):
        log(f"activity or memory reading unknown: {FALLBACK} jobs at once until it is back")
    st["told_unknown"] = unknown
    if st.get("mode") == "draining":
        if not (isinstance(st.get("pid"), int) and win.is_alive(st["pid"])):
            log(f"runner has finished its jobs and stopped ({st.get('reason')})")
            st.update(mode="paused", pid=None)
        elif now - (st.get("since") or now) < WAIT:
            st["reason"] = reason or st.get("reason")
            return
        else:  # past the runner's own shutdown timeout: the Ctrl+C never reached it (lesson 21)
            log(f"drain did not take after {WAIT // 60} minutes: the runner is still up ({st.get('reason')})")
            st.update(mode="running", pid=None)
    pid = win.find_pid(RUNNER)  # RuntimeError: this round does nothing, the next tries again
    if pid is not None and st.get("mode") == "paused":
        log("runner came back while paused (its task's restart-on-failure?)")
    if cap == 0:
        if pid is not None:
            _drain(pid, reason, st, now, win, log)
        elif st.get("mode") != "paused":
            log(f"runner not running: paused ({reason})")
            st.update(mode="paused", reason=reason, since=now)
        else:
            st["reason"] = reason
        return
    config = win.read_config(RUNNER)
    have = current_capacity(config)
    if st.get("mode") == "paused" and pid is None:
        free, why = may_run(log=log)
        if not free:
            log(f"runner left stopped: {why}")
            return
        if have is not None and have != cap:
            win.write_config(RUNNER, with_capacity(config, cap))
        if not win.start_task(RUNNER):
            log("could not start the runner task; trying again next minute")
            return
        log(f"runner started with {cap} jobs at once")
        st.update(mode="running", reason=None, since=now)
        return
    st.update(mode="running")  # running, or started by something else while paused
    if have is not None and cap < have and pid is not None:
        win.write_config(RUNNER, with_capacity(config, cap))  # first: a runner restarted after Ctrl+C takes `cap`
        if not _drain(pid, "fallback", st, now, win, log):
            win.write_config(RUNNER, config)  # back to `have`, so the next minute drains again
    elif have is not None and have != cap:
        win.write_config(RUNNER, with_capacity(config, cap))  # applies at its next restart
        log(f"config set to {cap} jobs at once")
    private_watchdog.look(st, now, pid, lambda: win.start_task(RUNNER), log, may_run)  # died, or after a reboot


def _drain(pid: int, reason: str, st: dict, now: float, win, log) -> bool:
    if not win.ctrl_c(pid):
        log(f"could not ask the runner to stop (Ctrl+C failed); trying again next minute ({reason})")
        return False
    log(f"runner asked to finish its jobs and take no new ones ({reason})")
    st.update(mode="draining", pid=pid, reason=reason, since=now)
    return True


def status_line(st: dict) -> str:
    """`PRIVATE: running`, `PRIVATE: paused (in use) since 11:55am` or `PRIVATE: paused (low memory) ...`."""
    since = time.strftime("%I:%M%p", time.localtime(st.get("since") or time.time())).lstrip("0").lower()
    mode, reason = st.get("mode", "running"), st.get("reason")
    if mode in ("paused", "draining") and reason in PAUSES:
        rest = ", running jobs finishing" if mode == "draining" else ""
        return f"{RUNNER}: paused ({reason}) since {since}{rest}"
    if mode == "draining":
        return f"{RUNNER}: going to {FALLBACK} jobs at once (activity unknown) since {since}, running jobs finishing"
    return f"{RUNNER}: running" + (f" ({FALLBACK} jobs at once, activity unknown)" if st.get("told_unknown") else "")


def file_log(msg: str, path: pathlib.Path = LOG) -> None:
    try:
        if path.exists() and path.stat().st_size > LOG_MAX:
            path.replace(path.with_name(path.name + ".old"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass  # a full disk must not stop the pause itself


def main(argv: list[str] | None = None, win=None, now=time.time, log=file_log, state_path: pathlib.Path = STATE,
         reader=read) -> int:
    ap = argparse.ArgumentParser(description="PRIVATE takes no new jobs while in use or low on memory.")
    ap.add_argument("--status", action="store_true", help="print the state line and change nothing")
    args = ap.parse_args(argv)
    st = state_file.load(state_path, log, read_only=args.status)
    if args.status:
        print(status_line(st))
        return 0
    t = now()
    try:
        tick(reader(t), st, t, win or Windows(runners=RUNNERS), log)
    except (RuntimeError, OSError) as err:
        log(f"private pause skipped this minute ({type(err).__name__})")
        return 1
    finally:
        state_file.save(state_path, st, log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
