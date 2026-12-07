"""Office state files (#1572, #1647): written whole or not at all, and never fatal to read.

A round can be cut off mid-write (the 15 minute limit ends the process, or the power goes), and a full disk can leave
a file written in place at 0 bytes (14 Nov, 1:45am: every round after that died on `json.loads` until 6:55am). So:

- `save` writes `<name>.tmp`, flushes and fsyncs it, then swaps it in with `os.replace`. A failed write (ENOSPC)
  leaves the old file, removes the temp file and is logged, never raised. The same good state then goes to
  `<name>.bak`, the same way.
- `load` treats an empty, cut-off or non-object file as broken: one log line, the file is moved aside to
  `<name>.corrupt-<time>`, and the round goes on from `<name>.bak`, or from `{}` if that can't be read either. The
  optional `push` tells Dilshan once; the broken file is gone, so the next round doesn't push again. A missing file
  with a `.bak` next to it (no save has worked since the recovery) also starts from the `.bak`.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import threading
import time


def _stderr(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _read(path: pathlib.Path) -> dict:
    """The object in `path`. Raises FileNotFoundError, OSError or ValueError (also for a JSON value that isn't an
    object)."""
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("not a JSON object")
    return state


def _write(path: pathlib.Path, text: str) -> None:
    # one temp file per writer: the round's timer thread and its own save can write the same file at once
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load(path: pathlib.Path, log=None, push=None, read_only: bool = False) -> dict:
    """The state in `path`. `read_only` is for a file another process writes (live_plan.json): a broken one is only
    logged, never moved aside or pushed about, since its writer may break it again every minute."""
    log = log or _stderr
    bak = path.with_name(path.name + ".bak")
    try:
        return _read(path)
    except FileNotFoundError:
        try:  # a broken file was moved aside and no save has worked since (the disk is still full): keep the `.bak`
            state = _read(bak)
        except (OSError, ValueError):
            return {}
        log(f"STATE FILE {path.name} missing: starting this round from {bak.name}")
        return state
    except (OSError, ValueError) as err:
        problem = f"{type(err).__name__}: {str(err)[:80]}"
    if read_only:
        log(f"STATE FILE {path.name} unreadable ({problem}): left for its writer, using an empty one this round")
        return {}
    aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        os.replace(path, aside)
    except OSError as err:
        aside = None
        log(f"STATE FILE {path.name} could not be moved aside ({type(err).__name__})")
    try:
        state, source = _read(bak), bak.name
    except (OSError, ValueError):
        state, source = {}, "an empty state"
    kept = f", kept as {aside.name}" if aside else ""
    log(f"STATE FILE {path.name} unreadable ({problem}){kept}: starting this round from {source}")
    if push and aside:  # not moved aside: it would push again every round
        try:
            push("ARVEX office: state file restored",
                 f"{path.name} was broken (an empty or cut-off file, maybe a full disk). The office carried on from "
                 f"{source}; the broken copy is {aside.name}.")
        except Exception as err:  # noqa: BLE001 - a failed push must not stop the round
            log(f"STATE FILE push failed: {type(err).__name__}")
    return state


def save(path: pathlib.Path, state: dict, log=None) -> bool:
    """True when `path` now holds `state`. A failed write is logged and leaves the old file and `.bak` as they were."""
    log = log or _stderr
    text = json.dumps(state)  # a state that can't be written as JSON is a bug: raised before any file is touched
    try:
        _write(path, text)
    except OSError as err:
        log(f"STATE FILE {path.name} not saved ({type(err).__name__}: {str(err)[:80]}): the last good copy stays")
        return False
    try:
        _write(path.with_name(path.name + ".bak"), text)
    except OSError as err:
        log(f"STATE FILE {path.name}.bak not saved ({type(err).__name__}): the older backup stays")
    return True
