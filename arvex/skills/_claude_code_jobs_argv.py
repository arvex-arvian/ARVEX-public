"""The command line, the checks before it and the spoken summary for `claude_code_jobs` (#72, #273).

Safety, in order of importance:

* `project` is only a lookup key into `ARVEX_PROJECTS` (set in `.env`, never by voice). The folder comes from
  that table, never from the model.
* The argument list is built here from constants plus the task. The task goes right after `-p`, and a task
  that starts with `-` is refused, so it can't be read as a flag. No shell string, no
  `--dangerously-skip-permissions` or `bypassPermissions`: `acceptEdits` plus an allow list, and a deny list
  that wins over any project settings file (no push, no commit, no web).
* A `claude.cmd`/`claude.bat` shim runs through `cmd.exe`, which Python doesn't escape for, so it is refused.
* The child gets `clean_env()`: none of ARVEX's keys. Claude Code signs in with Dilshan's own login.
* The kept session id is used only when it is a plain UUID, so the output can never add a flag or a path.
* Output is untrusted data. Only two cleaned sentences of at most 40 words are spoken when it ends, and
  nothing from the output goes to the action log.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..jobs import CANCELLED, FINISHED, RUNNING, Job
from ..memory import looks_secret
from ..text import clean_for_speech
from .claude_code import clean_project

log = logging.getLogger("arvex.skills.claude_code_jobs")  # the skill's own logger, as before the split

DEFAULT_TIMEOUT = 1800.0  # seconds
MIN_TIMEOUT = 60.0
MAX_TASK_CHARS = 300
MAX_TASK_WORDS = 50
MAX_SUMMARY_WORDS = 40
MAX_SUMMARY_SENTENCES = 2
MAX_TURNS = "40"
JOB_ENV = "ARVEX_CLAUDE_JOB"  # lets scripts/claude_hook.py know this run is ours and is announced here

ALLOWED_TOOLS = ("Read,Glob,Grep,Edit,Write,Bash(git status),Bash(git diff:*),Bash(git log:*),"
                 "Bash(python -m pytest:*),Bash(ruff check:*),Bash(npm test:*)")
DISALLOWED_TOOLS = "WebFetch,WebSearch,Bash(git push:*),Bash(git commit:*)"

STARTED = "Started. I'll tell you when it's done."
NOT_SET_UP = "Claude Code jobs aren't set up. Add your projects to ARVEX_PROJECTS first."
NO_CLAUDE = "I can't find Claude Code on this PC."
SHIM = "Please install the native Claude Code build (claude.exe)."
NO_JOBS = "I can't start jobs right now."
BUSY = "I'm too busy with other jobs to start that."
BAD_TASK = "That task is too long or odd to hand over by voice. Please type it in Claude Code."
NOT_SIGNED_IN = "Claude Code isn't signed in. Run claude once and log in."
RESUME_FAILED = "I couldn't carry that on. Say it again for a fresh start."
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_LOGIN = re.compile(r"/login|api key", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


def parse_projects(raw: str) -> dict[str, Path]:
    """`name=C:\\path;C:\\other\\folder` -> {spoken name: absolute path}. Bad entries are skipped with a warning."""
    projects: dict[str, Path] = {}
    for entry in raw.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        name, sep, path_text = entry.partition("=")
        path = Path((path_text if sep else entry).strip().strip("\"'")).expanduser()
        if not path.is_absolute():
            log.warning("ARVEX_PROJECTS: skipping an entry whose path isn't absolute")
            continue
        try:
            path = path.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            log.warning("ARVEX_PROJECTS: skipping an entry whose folder doesn't exist")
            continue
        if not path.is_dir():
            log.warning("ARVEX_PROJECTS: skipping an entry that isn't a folder")
            continue
        key = clean_project(name if sep else path.name).lower()
        if key:
            projects.setdefault(key, path)
    return projects


def plain_uuid(value: object) -> str | None:
    """`value` if it is a plain UUID, else None: nothing else may reach the command line."""
    return value if isinstance(value, str) and _UUID.fullmatch(value) else None


def build_argv(claude: list[str], task: str, session: str | None = None) -> list[str]:
    """The whole command. Only `task` comes from the model, and it sits straight after -p.

    `session` is a kept session id to carry on; anything but a plain UUID is ignored and the job starts fresh.
    """
    session = plain_uuid(session)
    resume = ["--resume", session] if session else []
    return [*claude, *resume, "-p", task, "--output-format", "json", "--permission-mode", "acceptEdits",
            "--max-turns", MAX_TURNS, "--allowedTools", ALLOWED_TOOLS, "--disallowedTools", DISALLOWED_TOOLS]


def parse_result(output: str) -> dict | None:
    """The JSON object Claude Code prints as its last line, or None if the last line isn't one."""
    lines = output.strip().splitlines()
    if not lines:
        return None
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def summary_of(job: Job, project: str, result: str | None = None) -> str | None:
    """What to say when a job ends, or None when nothing should be said (cancel already answered).

    `result` is the JSON `result` text ("" says only the fixed sentence); without it the last lines of output
    are used.
    """
    if job.status == CANCELLED:
        return None
    if job.status != FINISHED:
        said = f"Claude Code couldn't finish in {project}."
        if any(_LOGIN.search(line) for line in job.output_tail):
            said += " " + NOT_SIGNED_IN
        return said
    source = result.splitlines() if result is not None else job.output_tail
    lines = [line for line in source if not looks_secret(line)]
    text = clean_for_speech(" ".join(lines))
    sentences = [s for s in _SENTENCES.split(text) if s.strip()]
    words = " ".join(sentences[-MAX_SUMMARY_SENTENCES:]).split()[:MAX_SUMMARY_WORDS]
    said = f"Claude Code finished in {project}"
    if not words:
        return said + "."
    body = " ".join(words)
    return f"{said}: {body}" + ("" if body[-1] in ".!?" else ".")


class ProjectChecks:
    """`ClaudeCodeJobsSkill`'s checks on a call's project and task, before anything is read back or started."""

    def project_of(self, args: dict) -> tuple[str, str | None]:
        """(project name, None) for a known project, else ("", one sentence to say)."""
        if not self.projects:
            return "", NOT_SET_UP
        raw = args.get("project")
        project = clean_project(raw).lower() if isinstance(raw, str) else ""
        if project not in self.projects:
            return "", "I don't know that project. I know " + ", ".join(self.projects) + "."
        return project, None

    def validate(self, args: dict) -> tuple[str, str, str | None]:
        """(task, project name, None) when the call can start, else ("", "", one sentence to say)."""
        if not self.projects:
            return "", "", NOT_SET_UP
        task = args.get("task")
        task = " ".join(task.split()) if isinstance(task, str) else ""
        if not task:
            return "", "", "What should Claude Code do?"
        if len(task) > MAX_TASK_CHARS or len(task.split()) > MAX_TASK_WORDS or task.startswith("-"):
            return "", "", BAD_TASK
        project, problem = self.project_of(args)
        if problem is not None:
            return "", "", problem
        path = self.projects[project]
        if not path.is_dir():
            return "", "", f"I can't find the {project} folder."
        if not self.claude_argv0:
            return "", "", NO_CLAUDE
        if Path(self.claude_argv0[0]).suffix.lower() in (".cmd", ".bat"):
            return "", "", SHIM
        jobs = self.jobs()
        last = jobs.get(self._started[project]) if jobs is not None and project in self._started else None
        if last is not None and last.status == RUNNING:
            return "", "", f"A Claude Code job is already running in {project}."
        return task, project, None
