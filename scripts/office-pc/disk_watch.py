"""Disk watch (#1619, after #1528 and #1529): warns before the office PC's disk goes red, and prunes what regrows.

#1528 freed the disk once (0.13 to 56 GB) and nothing changed what fills it, and the 20 GB guard of #1529 only
warns. Two days later the health page was red again at 5 GB. So each Delivery Lead round, when C: has under 25 GB
free (10 GB above the red line of digest_guard.py), at most once every 2 hours:

1. It prunes only what Docker can rebuild: build cache not used for 3 days, and dangling images. Never volumes,
   containers or images a container uses, and nothing in Downloads, OneDrive, Videos or WSL.
2. It pushes, naming the biggest of the office's own places (Docker, runner work dirs, logs, backups), with sizes,
   no file names, and the places it could not measure. Under 20 GB the #1529 guard already pushes every hour, so
   there it pushes only once per low spell and after that only prunes.

Docker's disk file does not shrink when it is pruned, so a prune stops the growth but frees host space only once the
file is compacted (see docs/gitea.md). The push says so when Docker is the biggest.

#1691: the red came back, because what the prune freed stayed inside Docker's disk file and nothing compacted it, and
the push named only the places above. So the watch now also measures Docker's disk file on C: and the folders that
grow on their own (temp, pip cache, Claude session logs). When the file holds COMPACT_GB or more that Docker doesn't
use, the push says how much a compact gives back and the one command to run (`shrink.py`, #1650: it waits for
running jobs and always brings the runners back). It never compacts by itself: diskpart needs Dilshan's UAC prompt.

The Delivery Lead calls check() with the real paths; tests pass the sizes and the Docker call in.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
STATE = HERE / "disk_watch_state.json"
WARN_GB = 25  # red is 15 GB (digest_guard.DISK_LOW_GB)
GUARD_GB = 20  # the #1529 disk guard pushes every hour under this
REPEAT = 2 * 60 * 60
BUDGET = 20  # seconds for measuring folders: a slow disk must not hold up the Delivery Lead round
PLACES = {  # name shown -> folder; only measured, never deleted from
    "runner work folders": r"C:\gitea\work",
    "office logs": r"C:\gitea\log",
    "Gitea backups": r"C:\gitea\backups",
    "ARVEX logs": r"C:\Users\dilsh\ARVEX\logs",
    "pip cache": r"C:\Users\dilsh\AppData\Local\pip\Cache",  # #1691: places that grow and were never named
    "Claude session logs": r"C:\Users\dilsh\.claude\projects",
    "temp folder": r"C:\Users\dilsh\AppData\Local\Temp",  # last: many small files, may use up the budget
}
DOCKER_FILE = "Docker's disk file"  # docker_data.vhdx's size on C:; "Docker" is what Docker uses inside it
COMPACT_GB = 10  # this much unused inside the file is worth a compact (a shrink pauses the runners for a while)

sys.path.insert(0, str(HERE))
from disk_docker import (  # noqa: E402,F401 - next to this file (#1856); tests patch them here
    NO_WINDOW,
    PRUNES,
    UNITS,
    docker_bytes,
    docker_file,
    docker_run,
    on_disk,
    parse_size,
    prune,
)

try:  # #1691: the safe prunes once a day, however much room; a missing copy must not stop the watch
    from disk_upkeep import daily as upkeep
except ImportError as err:
    UPKEEP_MISSING = f"{type(err).__name__}: {str(err)[:120]}"

    def upkeep(run, push, log, now):
        log(f"DISK UPKEEP not run ({UPKEEP_MISSING}): copy disk_upkeep.py next to disk_watch.py")


def free_gb(drive: str = "C:\\") -> float | None:
    try:
        return shutil.disk_usage(drive).free / 2**30
    except OSError:
        return None


def folder_bytes(path: str, deadline: float) -> int | None:
    """Size of a folder, or None when it isn't there or the time budget ran out (a partial size would mislead)."""
    root = pathlib.Path(path)
    if not root.is_dir():
        return None
    total = 0
    for base, _dirs, files in os.walk(root):
        if time.monotonic() > deadline:
            return None
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    return total


def measure() -> dict[str, int]:
    """Size per place; a place that can't be read (or ran out of time) is left out and named in the push."""
    deadline = time.monotonic() + BUDGET
    sizes = {name: folder_bytes(path, deadline) for name, path in PLACES.items()}
    sizes["Docker"] = docker_bytes()
    sizes[DOCKER_FILE] = docker_file()
    return {k: v for k, v in sizes.items() if v is not None}


def compact_note(sizes: dict[str, int]) -> str:
    """The compact Dilshan should start, when Docker's disk file holds COMPACT_GB or more Docker doesn't use."""
    file, used = sizes.get(DOCKER_FILE), sizes.get("Docker")
    if file is None or used is None or file - used < COMPACT_GB * 2**30:
        return ""
    return (f" Docker's disk file is {file / 2**30:.0f} GB but Docker uses {used / 2**30:.0f} GB of it: a compact "
            f"gives up to about {(file - used) / 2**30:.0f} GB back to C:. Run python \"{HERE / 'shrink.py'}\" and "
            "accept the UAC prompt; it waits for running jobs and brings the runners back.")


def load() -> dict:
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def message(free: float, sizes: dict[str, int], pruned: int) -> str:
    shown = {k: v for k, v in sizes.items() if not (k == "Docker" and DOCKER_FILE in sizes)}  # one space, one slot
    top = sorted(shown.items(), key=lambda kv: kv[1], reverse=True)[:5]
    if top:
        listed = ", ".join(f"{name} {size / 2**30:.1f} GB" for name, size in top)
        missing = [name for name in [*PLACES, "Docker", DOCKER_FILE] if name not in sizes]
        grower = f"Biggest: {top[0][0]}. Sizes: {listed}."
        if missing:  # out of time or unreadable: the biggest may be among these
            grower += f" Not measured: {', '.join(missing)}."
    else:
        grower = "The office's own folders could not be measured."
    tail = compact_note(sizes) or (" Docker's disk file only shrinks when compacted (docs/gitea.md)."
                                   if top and top[0][0] in ("Docker", DOCKER_FILE) else "")
    return (f"C: has {free:.0f} GB free (red under 15 GB). Cache pruned: {pruned} of {len(PRUNES)} steps. "
            f"{grower}{tail} Downloads, OneDrive, Videos and WSL are never touched.")


def check(push, log, now: float | None = None, free: float | None = None, sizes=measure, run=docker_run) -> str:
    """One Delivery Lead round. Returns "", "ok" (enough room), "warned", "pruned" (under 20 GB and
    already pushed this low spell) or "quiet" (low, pruned under 2 hours ago)."""
    now = time.time() if now is None else now
    try:  # #1691: before reading C:, so it runs even when the free space can't be read
        done = upkeep(run, push, log, now)
    except Exception as e:  # noqa: BLE001 - a broken upkeep must not cost the 25 GB watch and its push
        log(f"DISK UPKEEP failed: {type(e).__name__}")
        done = ""
    free = free_gb() if free is None else free
    if free is None:
        log("DISK WATCH could not read the free space")
        return ""
    st = load()
    if free >= WARN_GB:
        if st.get("low"):
            try:
                STATE.write_text(json.dumps({}), encoding="utf-8")
            except OSError as e:
                log(f"DISK WATCH could not save its state: {type(e).__name__}")
            log(f"DISK WATCH back to normal: {free:.0f} GB free")
        return "ok"
    told = st.get("pushed")
    if isinstance(told, bool) or not isinstance(told, int | float):  # missing, or hand-edited into a non-number
        told = None
    if told is not None and now - told < REPEAT:  # pruned at the push: a hung Docker must not slow every round
        log(f"DISK WATCH {free:.0f} GB free, already pruned and pushed")
        return "quiet"
    try:  # state first: a state file that can't be written must not mean a push every round
        STATE.write_text(json.dumps({"low": True, "pushed": now}), encoding="utf-8")
    except OSError as e:
        log(f"DISK WATCH could not save its state: {type(e).__name__}")
        return "quiet"
    # #1691: at most 2 prunes a round (lead_round.py's worst case): the upkeep just pruned, or Docker didn't answer it
    pruned = len(PRUNES) if done == "pruned" else 0 if done == "failed" else prune(run)
    if free < GUARD_GB and told is not None:  # the #1529 guard pushes hourly here, and the sizes went out already
        log(f"DISK WATCH {free:.0f} GB free, pruned {pruned} step(s), push left to the 20 GB guard")
        return "pruned"
    try:
        found = sizes()
    except Exception as e:  # noqa: BLE001 - the push must go out even when measuring fails
        log(f"DISK WATCH could not measure: {type(e).__name__}")
        found = {}
    push("ARVEX office: disk getting full", message(free, found, pruned))
    log(f"DISK WATCH {free:.0f} GB free, pushed, pruned {pruned} step(s)")
    return "warned"
