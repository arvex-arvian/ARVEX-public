"""Speed guard (#1571): Dilshan hears that HQ or Gitea is slow, or that rounds run long, before he has to ask.

On 12 Nov, HQ took 9 s on his phone, Gitea API calls timed out at 60 s and a round took 591 s, and no guard measured
speed. Each Delivery Lead round calls `check()`, which times:
- one HQ page load (the office page on the tailnet),
- one real Gitea API read (through the database, so a slow Gitea shows),
- reads how long the last round took (`round_seconds` in delivery_lead_state.json),
- and reads the size of Gitea's SQLite write log (#1570), `WAL`. On 12 Nov it was 445 MB: its checkpoints fall behind
  and every Gitea write waits. Only the file's size is read (`stat`): the database is never opened and no checkpoint
  is forced. A missing or unreadable file is "no data" (`wal_mb: null`), never slow. Over `SLOW_WAL_MB` it is slow.

When HQ or Gitea take over 5 s, the last round over 5 minutes, or the WAL is over 300 MB, in two rounds in a row, it
pushes once. It repeats at most every 2 hours while that lasts, and says "fast again" once when all four are back under
the limits. A single slow reading pushes nothing. A call that times out or fails counts as slow.

The last numbers are kept in speed_guard_state.json (its own file, like docker_guard_state.json); the health page
reads it for its "Speed" row. A missing file starts clean; a corrupt one starts from its `.bak` (#1647). No tokens or
ticket text go into the state file or the push: only seconds and megabytes.
"""
from __future__ import annotations

import json
import pathlib
import sys
import threading
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_file  # noqa: E402 - sits next to this file

STATE = HERE / "speed_guard_state.json"
ROUND_STATE = HERE / "delivery_lead_state.json"
HQ_URL = "https://dilshan.example-tailnet.ts.net/hq/"  # HQ itself; :8443 is Gitea, whose /office/ is only a redirect
GITEA_PATH = "/repos/arvex/ARVEX/issues?type=issues&limit=1"
SLOW_HQ = 5.0
SLOW_GITEA = 5.0
SLOW_ROUND = 5 * 60
WAL = pathlib.Path(r"C:\gitea\data\gitea.db-wal")  # Gitea's SQLite write log, next to gitea.db
SLOW_WAL_MB = 300.0  # MB (1024 * 1024 bytes); a log that stays over this means checkpoints fall behind
TIMEOUT = 30  # a read that takes this long is recorded as this many seconds, and is slow
IN_A_ROW = 2
REPEAT = 2 * 3600


def fetch_hq(url: str = HQ_URL) -> None:
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
        r.read(65536)


def timed(fn, clock=time.monotonic, cap: float | None = None) -> float:
    """Seconds `fn` took. An error, a timeout or a read still going after `cap` seconds counts as TIMEOUT: that is
    slow, never a crash. #2187: urlopen's timeout is per socket step, so a trickling answer once held the round for
    225 s; the read now runs in a daemon thread the round stops waiting for at `cap`. The read itself is not stopped:
    it is left running and ends on its own (each read opens its own request, so it shares nothing with the round)."""
    cap = TIMEOUT if cap is None else cap
    start = clock()
    done, failed = threading.Event(), []

    def run():
        try:
            fn()
        except Exception as err:  # noqa: BLE001 - a dead HQ or Gitea is the slowest reading there is
            failed.append(err)
        finally:
            done.set()

    threading.Thread(target=run, name="speed-guard-read", daemon=True).start()
    if not done.wait(cap) or failed:
        return float(TIMEOUT)
    return min(round(clock() - start, 1), float(TIMEOUT))


def load(path: pathlib.Path | None = None, log=None, push=None) -> dict:
    return state_file.load(path or STATE, log, push)


def save(st: dict, path: pathlib.Path | None = None, log=None) -> bool:
    return state_file.save(path or STATE, st, log)  # #1647: fsynced, with a .bak


def last_round(path: pathlib.Path | None = None) -> float | None:
    try:
        value = json.loads((path or ROUND_STATE).read_text(encoding="utf-8")).get("round_seconds")
    except (OSError, ValueError, AttributeError):
        return None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def wal_mb(path: pathlib.Path | None = None) -> float | None:
    """The WAL's size in MB, one decimal, from `stat` alone (never opened). Missing or unreadable: None."""
    try:
        return round((path or WAL).stat().st_size / (1024 * 1024), 1)
    except OSError:
        return None


def message(hq: float, gitea: float, rnd: float | None, wal: float | None = None) -> str:
    parts = []
    if hq > SLOW_HQ:
        parts.append(f"HQ took {hq:g} s")
    if gitea > SLOW_GITEA:
        parts.append(f"Gitea took {gitea:g} s")
    if rnd is not None and rnd > SLOW_ROUND:
        parts.append(f"the last office round took {rnd / 60:.0f} min")
    if wal is not None and wal > SLOW_WAL_MB:
        parts.append(f"Gitea's write log (WAL) is {wal:g} MB")
    return " and ".join(parts)


def check(call, push, log, now: float | None = None, hq_fetch=fetch_hq, clock=time.monotonic,
          state_path: pathlib.Path | None = None, round_path: pathlib.Path | None = None,
          wal_path: pathlib.Path | None = None) -> str:
    """One Delivery Lead round. Returns "ok", "slow" (not yet two in a row), "pushed", "waiting" or "fast again"."""
    now = time.time() if now is None else now
    st = load(state_path, log, push)
    hq = timed(hq_fetch, clock)
    gitea = timed(lambda: call("GET", GITEA_PATH, timeout=TIMEOUT), clock)
    rnd = last_round(round_path)
    wal = wal_mb(wal_path)
    what = message(hq, gitea, rnd, wal)
    streak = st["streak"] if isinstance(st.get("streak"), int) and not isinstance(st.get("streak"), bool) else 0
    told = st["told"] if isinstance(st.get("told"), (int, float)) else None
    result = "ok"
    if what:
        streak += 1
        result = "slow"
        if streak >= IN_A_ROW:
            if told is None or now - told >= REPEAT:
                push("ARVEX office is slow", f"{what[0].upper()}{what[1:]}, {streak} rounds in a row.")
                log(f"SPEED GUARD slow: {what}")
                told = now
                result = "pushed"
            else:
                result = "waiting"
    else:
        streak = 0
        if told is not None:
            push("ARVEX office is fast again", f"HQ {hq:g} s, Gitea {gitea:g} s, last round "
                 + ("no data" if rnd is None else f"{rnd:g} s") + ", WAL "
                 + ("no data" if wal is None else f"{wal:g} MB") + ": all under the limits.")
            log("SPEED GUARD fast again")
            told = None
            result = "fast again"
    out = {"hq": hq, "gitea": gitea, "round": rnd, "wal_mb": wal, "slow": bool(what), "streak": streak,
           "at": int(now)}
    if told is not None:
        out["told"] = told
    save(out, state_path, log)
    return result
