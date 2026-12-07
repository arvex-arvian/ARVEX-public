"""The one place for PRIVATE's pause thresholds and paths (#1665). activity_probe.py and private_pause.py read them."""
from __future__ import annotations

import pathlib

IN_USE = 5 * 60  # keyboard or mouse input this recently: Dilshan is using PRIVATE, take no new jobs
LOW_MEM_GB = 2.0  # free memory under this: take no new jobs
QUIET = 15 * 60  # resume only after this long in a row with no input and enough free memory
FULL = 3  # jobs at once when PRIVATE is free
FALLBACK = 2  # jobs at once when the activity reading can't be had (never FULL)
STALE = 3 * 60  # a probe reading older than this is unknown

RUNNER = "PRIVATE"
RUNNERS = {RUNNER: ("ARVEX runner", pathlib.Path(r"C:\gitea-runner"), "gitea-runner")}  # runner_windows.Windows form
# Written by the probe as the signed-in user, read by the SYSTEM controller. Not in C:\gitea-runner: that folder holds
# the runner's token and the scripts SYSTEM runs, so the user's account gets no write access there.
ACTIVITY = pathlib.Path(r"C:\ProgramData\ARVEX-office\activity.json")
