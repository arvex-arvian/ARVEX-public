"""Docker guard (#1533): while Docker is down on this laptop, the office stops taking jobs instead of failing them.

On 11 Nov, Docker was down from about 4:00 to 4:40pm for the disk cleanup (#1528). DILSHAN-2 and DILSHAN-3 kept
taking jobs and failed 46 of them in 0 to 3 seconds each, so PRs got red checks and red tickets (#1531, #1532).

The bot can't turn Gitea's global runners on and off (that needs a site admin), so a pause stops the runners' own
scheduled tasks. Jobs then wait in Gitea's queue rather than fail, and start when the runners come back.

Planned downtime (a cleanup, a Docker compact or update). Run before and after:
    python docker_guard.py pause    # waits up to 20 minutes for running jobs to finish, then stops the runners
    python docker_guard.py resume   # checks Docker works, starts the runners, re-runs the check jobs that failed
    python docker_guard.py status

Unplanned downtime: once the Delivery Lead round calls check() (wired in #1523), it runs every round. When Docker
refuses `docker info` (the engine is not there) in two rounds at least 5 minutes apart, it stops the runners and
pushes once. A slow answer is not a dead Docker: right after the runners start, Docker can take over 30 s to answer
while it starts many containers, and on 11 Nov at 7:57pm that alone paused the office (#1541). When Docker works
again it starts the runners and re-runs the failed check jobs.

A planned pause ends by itself (#1650). On 14 Nov a shrink hung after `pause`, and the office stood still for 4 hours
with no push, because the one reminder came after 3 hours and only while Docker worked. Now, whether Docker works or
not, a planned pause pushes once at 60 minutes. At 2 hours it ends: with Docker working it starts the runners, clears
the pause and pushes; with Docker down it starts Docker Desktop and hands over to the unplanned path above, which
starts the runners once Docker answers. While the disk is low (under digest_guard's 15 GB) it pushes once instead and
keeps the pause, because new jobs would fill the disk.

After a pause, only check jobs are re-run, and only where the PR head hasn't moved and no later run passed.
Release and merge workflows are never re-run by hand.

Docker job networks (#1337). On 6 Nov at 00:30 a force-killed runner left its job containers and networks behind.
With 13 slots that reached Docker's limit of about 31 networks, and 125 jobs failed with "no address pool left".
So every round where Docker works and no pause is on, the guard counts the `GITEA-ACTIONS-TASK-` networks and
clears leftovers: a container or network named for a task is removed only when Gitea's DB says that task ended 10+
minutes ago (a running or unknown task, or a name it can't read, is left alone), containers first, then networks no
container is attached to, at most 20 a round. Above 25 networks it pushes, at most once every 2 hours while it stays
high, and logs once when it is back to 25 or fewer. Runner restarts must stop runners gracefully (`pause` waits for
idle), never force-kill them.

`resume` uses `import_bundles.call` for the Gitea API. That module lives only in C:\\gitea\\office-tools, not in the
repo.

The round, pause and resume sit in docker_pause.py, the docker calls and network cleanup in docker_networks.py, and
the runners and re-runs in docker_rerun.py, all next to this file (#1778). Every name stays reachable from here.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import digest_guard  # noqa: E402 - sits next to this file; its disk line decides if a planned pause may end
import docker_networks  # noqa: E402 - sits next to this file (#1778)
import docker_pause  # noqa: E402 - sits next to this file (#1778)
import state_file  # noqa: E402 - sits next to this file
from docker_networks import (  # noqa: E402,F401 - re-exported
    ENDED,
    ENDED_FOR,
    JOB_PREFIX,
    LIST_CONTAINERS,
    LIST_NETWORKS,
    MAX_REMOVALS,
    NO_WINDOW,
    TASK_ID,
    DockerError,
    clear_leftovers,
    docker,
    ended_tasks,
    job_names,
    task_id,
)
from docker_rerun import (  # noqa: E402,F401 - re-exported
    EARLY,
    HOLD,
    NEVER_RERUN,
    TASKS,
    busy,
    hold,
    open_heads,
    rerun,
    rerun_from,
    rerun_report,
    runner_ids,
    to_rerun,
)
from docker_restart import RESTART_GAP, restart_docker  # noqa: E402,F401 - re-exported (#2137)
from module_view import ModuleView  # noqa: E402
from office_resume import drain_marks, runners_up, tasks_off  # noqa: E402,F401 - re-exported for the "still paused" push (#2387)

STATE = HERE / "docker_guard_state.json"  # its own file: the Delivery Lead rewrites its state at the end of a round
DB = r"file:C:\gitea\data\gitea.db?mode=ro"
WAIT_IDLE = 20 * 60
CONFIRM = 5 * 60  # a refused `docker info` must still be refused this much later before the office pauses
REMIND = 60 * 60  # a planned pause still on this long: push once, whether or not Docker works (#1650)
EXPIRE = 2 * 60 * 60  # a planned pause still on this long ends by itself, unless the disk is low
DOCKER_DESKTOP = r"C:\Program Files\Docker\Docker\Docker Desktop.exe"
NET_STATE = HERE / "docker_networks_state.json"  # its own file: check() clears STATE when Docker answers again
NET_LIMIT = 25  # Docker's default address pools give about 31 networks (#1337)
NET_REPEAT = 2 * 60 * 60
LIVE = ModuleView(globals())  # #1778: the split-out code reads STATE, NET_STATE and WAIT_IDLE through it


def probe() -> str:
    """"ok", "slow" (no answer in 30 s: busy, not dead) or "dead" (the engine refused or isn't there)."""
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True,
                           timeout=30, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return "slow"
    except OSError:
        return "dead"  # no docker command at all
    return "ok" if r.returncode == 0 and r.stdout.strip() else "dead"


def start_docker() -> bool:
    """Starts Docker Desktop through explorer.exe, so it runs as Dilshan, not elevated, and outlives the caller.

    explorer.exe often exits 1 even when it started the program, so only failing to run it at all counts."""
    try:
        subprocess.run(["explorer.exe", DOCKER_DESKTOP], capture_output=True, timeout=30, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return True


def schtask(action: str, task: str) -> bool:
    cmd = ["schtasks", "/Change", "/TN", task, action] if action in HOLD else ["schtasks", action, "/TN", task]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL)  # #2387: no inherited handle, so a background shell works
    except (subprocess.TimeoutExpired, OSError):
        return False  # a hung or missing schtasks must not hang the Delivery Lead round
    return r.returncode == 0


def load(log=None, push=None, read_only: bool = False) -> dict:
    return state_file.load(STATE, log, push, read_only)


def save(st: dict, log=None) -> bool:
    return state_file.save(STATE, st, log)  # #1647: never in place, so a full disk can't zero the pause state


def stop_runners(stop=schtask, log=print) -> list[str]:
    stopped = [name for name, task in TASKS.items() if stop("/End", task)]
    hold(list(TASKS), "/DISABLE", stop, log)  # #1687: stopped is not paused until no trigger can start the task; all
    # of them, also one whose /End failed because it was not running
    return stopped


def release_runners(start=schtask, log=print) -> None:
    hold(list(TASKS), "/ENABLE", start, log)  # a stop that failed for every runner must not leave one disabled


def start_runners(names, start=schtask, log=print) -> list[str]:
    release_runners(start, log)  # every task: a stop disabled all of them, also one that was not running
    return [name for name in names if start("/Run", TASKS[name])]


def load_net(log=None) -> dict:
    return state_file.load(NET_STATE, log)


def watch_networks(push, log, now: float, db_path: str = DB, run=docker) -> None:
    return docker_networks.watch_networks(LIVE, push, log, now, db_path, run)


def end_plan(st: dict, push, log, now: float, look, run_task, free_disk, launch_docker) -> str:
    return docker_pause.end_plan(LIVE, st, push, log, now, look, run_task, free_disk, launch_docker)


def check(call, push, log, now: float | None = None, look=probe, db_path: str = DB, run_task=schtask,
          run_docker=docker, free_disk=digest_guard.free_gb, launch_docker=start_docker) -> str:
    return docker_pause.check(LIVE, call, push, log, now, look, db_path, run_task, run_docker, free_disk, launch_docker)


def pause(db_path: str = DB, run_task=schtask) -> None:
    return docker_pause.pause(LIVE, db_path, run_task)


def resume(call, db_path: str = DB, look=probe, run_task=schtask) -> None:
    return docker_pause.resume(LIVE, call, db_path, look, run_task)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "status"
    if what == "pause":
        pause()
    elif what == "resume":
        sys.path.insert(0, str(HERE))
        from import_bundles import call as gitea_call

        resume(gitea_call)
    else:
        print(json.dumps(load(read_only=True) or {"paused_by": None}), "docker", probe())
