"""May anything start the runners now? (#1648) Not while the Docker guard has them paused on purpose.

On 13 and 14 Nov the runners were paused for low disk (`paused_by: disk`), and the office alarm started them again
within minutes, so they kept filling Docker's disk while C: had 5 to 7 GB left. Anything that starts runner tasks
(the office alarm, the nightly backup) asks this first. Only the guard's own `resume` and `check()` start runners
it paused; they don't call this.

The guard's state file: `{"paused_by": "plan" | "guard" | "disk", "runners": [...], ...}`. Any other truthy
`paused_by` is a pause too, so a new kind fails safe; a falsy one (`null`, `""`, `0`, `false`, `[]`, `{}`) is no
pause, as in backup.ps1's `Get-GuardPause`. The file is read the way the guard writes it (`state_file.load`, #1647):
when a full disk left only `docker_guard_state.json.bak`, that still holds the pause. No file and no `.bak`: the
runners may run. A file that can't be read may run as well, with one warning, so a broken file can't stop the office
for good; the guard's next round moves it aside and carries on from its `.bak`, which is then read here too.
"""
from __future__ import annotations

import pathlib
import sys
from collections.abc import Callable

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # loaded by file path (office_alarm.py), not as a package
import state_file  # noqa: E402 - sits next to this file

DOCKER_STATE = HERE / "docker_guard_state.json"  # written by docker_guard.py
KINDS = frozenset({"disk", "plan", "guard"})


def runners_may_run(path: pathlib.Path = DOCKER_STATE, log: Callable[[str], None] = print) -> tuple[bool, str]:
    """(True, "") when nothing holds the runners, else (False, why) for the caller's log line."""
    # read only: the guard owns the file, so a broken one is never moved aside from here
    state = state_file.load(path, lambda msg: log(f"WARNING docker guard state: {msg}"), read_only=True)
    kind = state.get("paused_by")
    if not kind:
        return True, ""
    shown = kind if isinstance(kind, str) and kind in KINDS else f"unknown kind {str(kind)[:30]!r}"
    return False, f"docker guard paused ({shown})"
