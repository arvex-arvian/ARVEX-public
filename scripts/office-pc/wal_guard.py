"""WAL guard (#2357): one push, with what to do, when Gitea's write log passes 500 MB.

On 2 Dec gitea.db-wal grew to 1.9 GB and Gitea took 40 to 75 s a call from 3pm to midnight: 402 jobs failed. The speed
guard (#1570) only says "slow" at 300 MB. Each Delivery Lead round calls `check()`, first of the guards since it is
only a `stat`: the database is never opened and no checkpoint is forced (that needs Gitea stopped; the 2am backup does
it, #2357). Over `WAL_ALERT_MB` it pushes once per episode, naming the size and the runbook section. The episode ends
when the size is back under the limit, so the next crossing pushes again. Exactly the limit is not over.

A missing or unreadable file is "no data": nothing is pushed and the episode is left as it was. The state is kept in
wal_guard_state.json (its own file); a corrupt one starts from its `.bak` or clean (#1647). Only megabytes go into the
state file and the push: no paths beyond the file name, no URLs, no tokens.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_file  # noqa: E402 - sits next to this file

STATE = HERE / "wal_guard_state.json"
WAL = pathlib.Path(r"C:\gitea\data\gitea.db-wal")  # Gitea's SQLite write log, next to gitea.db
WAL_ALERT_MB = 500  # MB (1024 * 1024 bytes)
TITLE = "ARVEX: Gitea's write log is too big"


def wal_mb(path: pathlib.Path | None = None) -> float | None:
    """The WAL's size in MB, one decimal, from `stat` alone (never opened). Missing or unreadable: None. Its own copy
    of speed_guard's reading, so this guard still runs when the speed guard can't be imported."""
    try:
        return round((path or WAL).stat().st_size / (1024 * 1024), 1)
    except OSError:
        return None


def message(mb: float) -> str:
    return (f"gitea.db-wal is {mb:g} MB (over {WAL_ALERT_MB} MB), so Gitea is slow. "
            "See \"WAL push arrived\" in the Gitea slow runbook: an admin restart of Gitea fixes it now.")


def check(push, log, now: float | None = None, state_path: pathlib.Path | None = None,
          wal_path: pathlib.Path | None = None) -> str:
    """One round. Returns "no data", "ok", "pushed", "push failed", "told" (over, already pushed this episode) or
    "back under"."""
    now = time.time() if now is None else now
    path = state_path or STATE
    st = state_file.load(path, log, push)
    over = st.get("over") is True
    mb = wal_mb(wal_path)
    if mb is None:
        return "no data"  # the episode stays as it was: a file that can't be read says nothing about the size
    if mb > WAL_ALERT_MB:
        if over:
            result = "told"
        else:
            log(f"WAL GUARD over: {mb:g} MB")
            # dl.push returns False when notify.py failed or hung: not told yet, so the next round tries again
            over = push(TITLE, message(mb)) is not False
            result = "pushed" if over else "push failed"
    else:
        result = "back under" if over else "ok"
        if over:
            log(f"WAL GUARD back under: {mb:g} MB")
        over = False
    state_file.save(path, {"wal_mb": mb, "over": over, "at": int(now)}, log)  # #1647: fsynced, with a .bak
    return result
