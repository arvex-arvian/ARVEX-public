"""Run a command on the PC by voice: "run the tests in ARVEX", "run git status in ARVEX" (#71).

One tool, `run_command(command, folder)`. What happens depends on the command:

* An exact match in `ALLOW_LIST` (after lower-casing and collapsing whitespace) is SAFE and runs the fixed
  argument list from the table. The model's text is only ever a lookup key, never part of an argument list.
* A match for a blocked pattern is BLOCKED and refused with one sentence. This is checked first.
* Anything else is CONFIRM: ARVEX reads out the command and folder and runs it only after a spoken yes, as
  `powershell.exe -NoProfile -NonInteractive -Command <command>` (an argument list, never a shell string).
  Once outside text was read this turn the policy bumps it to STRONG ("yes, do it"), and an allow-listed
  command to CONFIRM.

The blocked list is NOT a sandbox. It catches what Dilshan or the model plausibly says; string building gets
past it. The real control is the spoken yes for everything not on the allow-list. Do not widen the allow-list
on the strength of the blocked list, and never let anything the model says add to either table.

The allow-list is SAFE (no question) only in a folder under `ARVEX_COMMAND_HOME`; any other folder makes it
CONFIRM. Even there, `python -m pytest`, `npm test` and `git status` run code that lives in the folder
(`conftest.py`, the package.json test script, git config), and `python`, `ruff` and `npm` come from PATH, which
may not be the project's own. That is the accepted design for the home folder. To keep ARVEX's keys away from
that code, commands run with `clean_env()`: ARVEX's environment without anything that looks like a secret.

Every run goes through `JobManager.start_command`, so the tool answers at once and a watcher speaks a short
summary when the job ends. Only numbers and a test file name are taken from the output; raw output is never
read out in full, and it is never written to the action log.

Split into small modules (#1748): the allow-list, limits and spoken lines in `_run_command_text`, the blocked
list, `is_blocked`, `allow_listed` and `clean_env` in `_run_command_blocked`, the read-back and the spoken
summary in `_run_command_speech`, `RunCommandTool` (the gate and starting the job) in `_run_command_tool`, the
folder and argument list in `_run_command_folder`, and the jobs, the watcher and close in `_run_command_watch`.
Every name is re-exported here (`arvex/workbrain.py` and `claude_code_jobs` import `clean_env` from here).
To swap `is_blocked`, `allow_listed` or `clean_env` in a test, patch the name where it is called
(`_run_command_tool` or `_run_command_folder`; `allow_listed` calls `is_blocked` inside `_run_command_blocked`),
not here.
"""

from __future__ import annotations

import asyncio
import logging
import os  # noqa: F401
import re  # noqa: F401
import shutil
from collections.abc import Callable
from pathlib import Path  # noqa: F401

from ..jobs import FAILED, FINISHED, RUNNING, TIMED_OUT, Job, JobManager, TooManyJobs  # noqa: F401
from ..memory import looks_secret  # noqa: F401
from ..text import clean_for_speech  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext, env_float, env_str
from ._run_command_blocked import (  # noqa: F401
    _BLOCKED,
    _DELETE_VERBS,
    _RECURSIVE,
    _REGISTRY,
    _REGISTRY_CMDLET,
    _ROOT_TARGET,
    _SECRET_NAME,
    _deobfuscated,
    allow_listed,
    clean_env,
    is_blocked,
    normalise,
)
from ._run_command_folder import _FolderMixin
from ._run_command_speech import (  # noqa: F401
    _BRANCH,
    _EXIT,
    _PYTEST_FAILED,
    _SPELLED,
    _count,
    _first_words,
    _label,
    _plural,
    _short_folder,
    spell_out,
    summarise,
)
from ._run_command_text import (  # noqa: F401
    ALLOW_LIST,
    BUSY,
    DEFAULT_TIMEOUT,
    FAST_WAIT,
    MAX_COMMAND_CHARS,
    MAX_COMMAND_WORDS,
    MAX_SPOKEN_WORDS,
    MAX_SUMMARY_WORDS,
    NAMES,
    NO_FOLDER,
    NO_JOBS,
    POWERSHELL,
    REFUSED,
    TOO_LONG,
)
from ._run_command_tool import RunCommandTool
from ._run_command_watch import _WatchMixin

log = logging.getLogger(__name__)


class RunCommandSkill(_FolderMixin, _WatchMixin, Skill):
    name = "run_command"

    def __init__(self) -> None:
        self.ctx: SkillContext | None = None
        self.home = ""
        self.timeout = DEFAULT_TIMEOUT
        self.fast_wait = FAST_WAIT
        self.which: Callable[[str], str | None] = shutil.which  # a test swaps in a fake
        self._tasks: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        self.home = env_str("ARVEX_COMMAND_HOME", "")
        self.timeout = max(5.0, env_float("ARVEX_COMMAND_TIMEOUT", DEFAULT_TIMEOUT))
        return True

    def tools(self) -> list[Tool]:
        return [RunCommandTool(self)]
