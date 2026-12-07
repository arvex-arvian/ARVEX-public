"""The Docker guard's docker calls and its job network cleanup (#1337), moved out of docker_guard.py (#1778).

docker_guard.py re-exports every name here. watch_networks takes `dg`, docker_guard.py's globals
(module_view.ModuleView), read when used, so a patched `docker_guard.NET_STATE` still takes effect.
"""
from __future__ import annotations

import contextlib
import re
import sqlite3
import subprocess

import state_file  # sits next to this file

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the Delivery Lead runs under pythonw: no console flashes
JOB_PREFIX = "GITEA-ACTIONS-TASK-"  # act_runner names a job's containers and networks after its Gitea task id
TASK_ID = re.compile(r"GITEA-ACTIONS-TASK-(\d+)(?:[_-]|$)")
ENDED_FOR = 10 * 60  # a task must have ended this long ago before its leftovers are removed
ENDED = {1, 2, 3, 4}  # Gitea task status: success, failure, cancelled, skipped (6 is running)
MAX_REMOVALS = 20
LIST_CONTAINERS = ["ps", "-a", "--filter", f"name={JOB_PREFIX}", "--format", "{{.Names}}"]
LIST_NETWORKS = ["network", "ls", "--filter", f"name={JOB_PREFIX}", "--format", "{{.Name}}"]


class DockerError(Exception):
    """A docker command failed; `slow` when it gave no answer in time."""

    def __init__(self, what: str, slow: bool = False) -> None:
        super().__init__(what)
        self.slow = slow


def docker(args: list[str]) -> str:
    """Runs one docker command and returns its output, or raises DockerError."""
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise DockerError("no answer in 30 s", slow=True) from None
    except OSError as e:
        raise DockerError(type(e).__name__) from None
    if r.returncode:
        raise DockerError(f"exit {r.returncode}: {(r.stderr or '').strip()[:200]}")
    return r.stdout


def task_id(name: str) -> int | None:
    m = TASK_ID.match(name)
    return int(m.group(1)) if m else None


def job_names(run, args: list[str]) -> list[str]:
    return [n for n in run(args).split() if n.startswith(JOB_PREFIX)]


def ended_tasks(db, ids, now: float) -> set[int]:
    """The task ids Gitea says ended at least ENDED_FOR ago. Running, unknown or unfinished ones are not in it."""
    out = set()
    for tid in ids:
        row = db.execute("select status, stopped from action_task where id=?", (tid,)).fetchone()
        if row and row[0] in ENDED and row[1] and now - row[1] >= ENDED_FOR:
            out.add(tid)
    return out


def clear_leftovers(db, networks: list[str], log, now: float, run=docker) -> list[tuple[str, str]]:
    """Removes containers, then networks, of tasks that ended 10+ minutes ago. Returns (kind, name) per removal."""
    containers = job_names(run, LIST_CONTAINERS)
    ended = ended_tasks(db, {task_id(n) for n in containers + networks} - {None}, now)
    removed: list[tuple[str, str]] = []
    for kind, name in [("container", n) for n in containers] + [("network", n) for n in networks]:
        if len(removed) >= MAX_REMOVALS:
            break
        if task_id(name) not in ended:
            continue
        try:
            if kind == "network":
                attached = run(["network", "inspect", name, "--format", "{{len .Containers}}"]).strip()
                if attached != "0":
                    log(f"DOCKER GUARD left network {name}: {attached or 'unknown'} container(s) attached")
                    continue
                run(["network", "rm", name])
            else:
                run(["rm", "-f", name])
        except DockerError as e:
            log(f"DOCKER GUARD could not remove {kind} {name}: {e}")
            if e.slow:
                break  # a slow Docker gets no more calls this round
            continue
        removed.append((kind, name))
        log(f"DOCKER GUARD removed leftover {kind} {name} (its task ended)")
    return removed


def watch_networks(dg, push, log, now: float, db_path: str, run) -> None:
    """#1337: clears leftovers of ended tasks and pushes when job networks run low."""
    try:
        networks = dg.job_names(run, dg.LIST_NETWORKS)
    except DockerError as e:
        log(f"DOCKER GUARD could not list networks: {e}")
        return
    removed: list[tuple[str, str]] = []
    try:
        with contextlib.closing(sqlite3.connect(db_path, uri=True, timeout=20)) as db:
            removed = dg.clear_leftovers(db, networks, log, now, run)
    except (DockerError, sqlite3.Error) as e:  # the alarm below still goes out
        log(f"DOCKER GUARD leftover cleanup skipped: {type(e).__name__}: {e}")
    count, st = len(networks), dg.load_net(log)
    gone = sum(kind == "network" for kind, _ in removed)
    if count > dg.NET_LIMIT:
        if st.get("pushed") is None or now - st["pushed"] >= dg.NET_REPEAT:
            cleaned = (f"Removed {len(removed) - gone} leftover container(s) and {gone} network(s) of "
                       f"ended jobs, {count - gone} networks left." if removed
                       else "No leftovers of ended jobs to remove.")
            push("ARVEX office: Docker networks running low",
                 f"{count} Gitea job networks on DILSHAN; Docker runs out at about 31 and jobs then fail with "
                 f"'no address pool left'. {cleaned}")
            st = {"pushed": now}
        state_file.save(dg.NET_STATE, {**st, "high": True}, log)
        log(f"DOCKER GUARD {count} job networks (over {dg.NET_LIMIT}), removed {len(removed)}")
    elif st.get("high"):
        state_file.save(dg.NET_STATE, {}, log)
        log(f"DOCKER GUARD job networks back to normal: {count}")
