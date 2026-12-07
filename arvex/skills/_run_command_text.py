"""The run_command skill's tables, limits and spoken lines. Split from run_command.py (#1748)."""

from __future__ import annotations

POWERSHELL = ("powershell.exe", "-NoProfile", "-NonInteractive", "-Command")

# Spoken text -> fixed argv. Only an exact match runs without a question. Edit in code, never by voice.
ALLOW_LIST: dict[str, tuple[str, ...]] = {
    "git status": ("git", "status"),
    "git log --oneline -5": ("git", "log", "--oneline", "-5"),
    "python -m pytest": ("python", "-m", "pytest"),
    "ruff check .": ("ruff", "check", "."),
    "npm test": ("npm", "test"),
    "dir": (*POWERSHELL, "Get-ChildItem"),  # dir is a cmd built-in, not a program
}
# What each allow-listed command is called aloud ("the tests command").
NAMES = {
    "git status": "git status", "git log --oneline -5": "git log", "python -m pytest": "tests",
    "ruff check .": "lint check", "npm test": "tests", "dir": "folder listing",
}

DEFAULT_TIMEOUT = 600.0  # seconds
FAST_WAIT = 3.0  # seconds to wait for a quick command before handing it to the background
MAX_COMMAND_CHARS = 300
MAX_COMMAND_WORDS = 25
MAX_SPOKEN_WORDS = 60  # the read-back with operators spelled out; a longer one is never asked
MAX_SUMMARY_WORDS = 12

REFUSED = "I won't run that one; it could damage your PC or its security."
TOO_LONG = "That's too long to read out; please type it in a terminal."
NO_FOLDER = "I don't know which folder to use. Tell me the folder, or set the command home folder."
NO_JOBS = "I can't run commands right now."
BUSY = "I'm too busy with other jobs to start that."
