"""Start Claude Code jobs by voice (#72): "ask Claude Code to fix the failing test in ARVEX".

One tool, `claude_code_task(task, project)`. It is CONFIRM (STRONG once outside text was read this turn, from
the policy): ARVEX reads back the project and the task and starts nothing without a spoken yes.

Sessions (#273): jobs run with `--output-format json`, and the `session_id` of the result is kept per project,
in memory only, so the next task there carries on with `--resume <id>` ("Carry on with Claude Code in
arvex: ..."). `claude_code_fresh(project)` drops it. A resumed run that fails drops it too, and is not retried.

The safety rules, the command line and the summary live in `_claude_code_jobs_argv`; the tools in
`_claude_code_jobs_tools`. Their names are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from ..jobs import FAILED, FINISHED, RUNNING, Job, JobManager
from ..tools import Tool
from . import Skill, SkillContext, env_float, env_str
from ._claude_code_jobs_argv import (  # noqa: F401  (re-exported: callers import them from here)
    _LOGIN,
    _SENTENCES,
    _UUID,
    ALLOWED_TOOLS,
    BAD_TASK,
    BUSY,
    DEFAULT_TIMEOUT,
    DISALLOWED_TOOLS,
    JOB_ENV,
    MAX_SUMMARY_SENTENCES,
    MAX_SUMMARY_WORDS,
    MAX_TASK_CHARS,
    MAX_TASK_WORDS,
    MAX_TURNS,
    MIN_TIMEOUT,
    NO_CLAUDE,
    NO_JOBS,
    NOT_SET_UP,
    NOT_SIGNED_IN,
    RESUME_FAILED,
    SHIM,
    STARTED,
    ProjectChecks,
    build_argv,
    parse_projects,
    parse_result,
    plain_uuid,
    summary_of,
)
from ._claude_code_jobs_tools import ClaudeCodeFreshTool, ClaudeCodeTaskTool

log = logging.getLogger(__name__)

MAX_RESULT_CHARS = 200_000  # output kept per job to read the JSON result; past this the summary uses the tail
POLL_START = 0.5  # seconds between checks on a running job, growing by half each time
POLL_MAX = 5.0


class Output:
    """A job's output, kept whole up to MAX_RESULT_CHARS so its JSON result can be read when it ends."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        self.overflow = False

    def add(self, text: str) -> None:
        if self.overflow:
            return
        self.size += len(text)
        if self.size > MAX_RESULT_CHARS:
            self.overflow = True
            self.parts.clear()
            return
        self.parts.append(text)

    def result(self) -> dict | None:
        return None if self.overflow else parse_result("".join(self.parts))


class ClaudeCodeJobsSkill(ProjectChecks, Skill):
    name = "claude_code_jobs"

    def __init__(self) -> None:
        self.ctx: SkillContext | None = None
        self.projects: dict[str, Path] = {}
        self.timeout = DEFAULT_TIMEOUT
        self.claude_argv0: list[str] | None = None  # a test swaps in [python, fake_claude.py]
        self._started: dict[str, str] = {}  # project -> id of its latest job
        self._sessions: dict[str, str] = {}  # project -> Claude Code session id to carry on, in memory only
        self._forget: set[str] = set()  # running jobs whose session isn't kept (a fresh start came after)
        self._unsettled: dict[str, tuple[str, Output, bool]] = {}  # job id -> (project, output, resumed)
        self._said: dict[str, str | None] = {}  # job id -> sentence, for a job settled before its watcher woke
        self._tasks: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        self.ctx = ctx
        self.projects = parse_projects(env_str("ARVEX_PROJECTS", ""))
        self.timeout = max(MIN_TIMEOUT, env_float("ARVEX_CLAUDE_CODE_TIMEOUT", DEFAULT_TIMEOUT))
        found = shutil.which("claude")
        self.claude_argv0 = [found] if found else None
        return True

    def tools(self) -> list[Tool]:
        return [ClaudeCodeTaskTool(self), ClaudeCodeFreshTool(self)]

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._forget.clear()
        self._unsettled.clear()
        self._said.clear()

    def jobs(self) -> JobManager | None:
        return getattr(self.ctx.assistant, "jobs", None) if self.ctx is not None else None

    def kept_session(self, project: str) -> str | None:
        """The Claude Code session kept for `project` (not `Skill.session`, the guided-session hook)."""
        self._catch_up(project)
        return plain_uuid(self._sessions.get(project))

    def forget(self, project: str) -> None:
        """Start fresh: drop the kept session, and don't keep the one a job still running there ends with."""
        last = self._catch_up(project)
        self._sessions.pop(project, None)
        if last is not None and last.status == RUNNING:
            self._forget.add(last.id)

    def _catch_up(self, project: str) -> Job | None:
        """Settle the project's latest job now if it has ended but its watcher hasn't woken yet, so the
        read-back, the run and a fresh start all see the same session. Returns that job, or None."""
        jobs = self.jobs()
        last = jobs.get(self._started[project]) if jobs is not None and project in self._started else None
        if last is not None and last.status != RUNNING and last.id in self._unsettled:
            self._said[last.id] = self._settle(last, *self._unsettled.pop(last.id))
        return last

    def watch(self, project: str, job_id: str, output: Output | None = None, resumed: bool = False) -> None:
        self._started[project] = job_id
        self._unsettled[job_id] = (project, output or Output(), resumed)
        task = asyncio.create_task(self._announce(job_id),
                                   name="arvex-claude-code-watch")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _announce(self, job_id: str) -> None:
        """Wait gently for the job, then say the summary once."""
        jobs = self.jobs()
        delay = POLL_START
        while jobs is not None:
            job = jobs.get(job_id)
            if job is None:
                break
            if job.status != RUNNING:
                if job_id in self._unsettled:
                    self._said[job_id] = self._settle(job, *self._unsettled.pop(job_id))
                break
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, POLL_MAX)
        self._unsettled.pop(job_id, None)
        said = self._said.pop(job_id, None)
        notifier = self.ctx.notifier if self.ctx is not None else None
        if notifier is None or said is None:
            return
        try:
            await notifier.notify(said)
        except Exception:
            log.warning("Could not announce a finished Claude Code job", exc_info=True)

    def _settle(self, job: Job, project: str, output: Output, resumed: bool) -> str | None:
        """Keep or drop the project's session now the job has ended, and return what to say."""
        forget = job.id in self._forget
        self._forget.discard(job.id)
        if resumed and job.status == FAILED:
            self._sessions.pop(project, None)  # unknown or expired: the next task starts fresh, never retried here
            if any(_LOGIN.search(line) for line in job.output_tail):
                return RESUME_FAILED + " " + NOT_SIGNED_IN
            return RESUME_FAILED
        if job.status == FINISHED and output.overflow:  # the tail would be the start of the JSON line
            return summary_of(job, project, "")
        data = output.result() if job.status == FINISHED else None
        if data is None:  # cancelled, timed out, failed or no JSON: the kept session, if any, stays as it was
            return summary_of(job, project)
        session = plain_uuid(data.get("session_id"))
        if session and not forget:
            self._sessions[project] = session
        else:
            self._sessions.pop(project, None)
        result = data.get("result")  # missing after an error such as hitting --max-turns: say the fixed line
        return summary_of(job, project, result if isinstance(result, str) else "")
