"""The work brain's Max side (#964): the daily caps, the lock and one `claude -p` run. Moved from workbrain.py (#1729).

`WorkBrain` (workbrain.py) inherits these methods; its `__init__` sets every attribute they use.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from datetime import datetime

from .jobs import KILL_GRACE_SECONDS, _signal
from .skills.claude_code_jobs import _LOGIN, parse_result
from .usage import MAX, WORK, period_start
from .vault.redact import REDACTOR
from .workbrain_base import (
    _RATE,
    LOCK_WAIT,
    MAX_STDOUT,
    RATE_LIMIT_BACKOFF,
    SIGNED_OUT_BACKOFF,
    STDERR_TAIL,
    WebLimits,
    _Done,
    _MaxFailed,
    build_argv,
    build_web_argv,
    child_env,
)


class _MaxRuns:
    # --- caps ----------------------------------------------------------------------------------------------

    def _used(self) -> tuple[int, float]:
        """(runs, seconds) of Max work today: the larger of the ledger and the in-memory count."""
        since = period_start("today", self.clock())
        runs, seconds = 0, 0.0
        for entry in self.ledger.read():
            if entry.get("source") != MAX or entry.get("kind") != WORK:
                continue
            try:
                when = datetime.fromisoformat(entry["time"])
                when = when if when.tzinfo else when.astimezone()
                if when < since:
                    continue
                runs += 1
                seconds += max(0.0, float(entry.get("seconds") or 0.0))
            except (KeyError, TypeError, ValueError):
                continue
        day, mem_runs, mem_seconds = self._today
        if day == since.date():
            runs, seconds = max(runs, mem_runs), max(seconds, mem_seconds)
        return runs, seconds

    def _count(self, seconds: float) -> None:
        day = period_start("today", self.clock()).date()
        old_day, runs, total = self._today
        self._today = (day, runs + 1, total + seconds) if old_day == day else (day, 1, seconds)

    async def _cap_reason(self) -> tuple[str | None, float]:
        """(reason, seconds left today). The reason is None when Max may run."""
        runs, seconds = await asyncio.to_thread(self._used)
        left = self.minutes_per_day * 60.0 - seconds
        if runs >= self.jobs_per_day:
            return "jobs cap", left
        if left <= 0:
            return "minutes cap", left
        return None, left

    async def left_today(self) -> tuple[int, int] | None:
        """(jobs, minutes) left on Max today, or None when Max is off."""
        if not self.switches.is_on(MAX):
            return None
        runs, seconds = await asyncio.to_thread(self._used)
        return max(0, self.jobs_per_day - runs), max(0, int((self.minutes_per_day * 60 - seconds) // 60))

    # --- one Max run ---------------------------------------------------------------------------------------

    async def _try_max(self, prompt: str, system: str, web: WebLimits | None = None) -> _Done | str:
        if not self.switches.is_on(MAX):
            return "off"
        if not self.claude_argv0:
            return "missing"
        if self.claude_argv0[0].lower().endswith((".cmd", ".bat")):
            return "shim"
        if self._mono() < self._backoff_until:
            return "backoff"
        reason, _ = await self._cap_reason()
        if reason:
            return reason
        try:
            await asyncio.wait_for(self._lock.acquire(), LOCK_WAIT)
        except asyncio.TimeoutError:
            return "busy"
        try:
            reason, left = await self._cap_reason()  # again: another caller may have used the last run
            if reason:
                return reason
            try:
                timeout = min(self.timeout if web is None else web.max_timeout, left)
                return _Done(await self._run_max(prompt, system, timeout, web))
            except _MaxFailed as exc:
                if exc.reason == "signed out":
                    self._backoff_until = self._mono() + SIGNED_OUT_BACKOFF
                elif exc.reason == "rate limited":
                    self._backoff_until = self._mono() + RATE_LIMIT_BACKOFF
                return exc.reason
        finally:
            self._lock.release()

    async def _run_max(self, prompt: str, system: str, timeout: float, web: WebLimits | None = None) -> str:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        argv = (build_argv(self.claude_argv0, system) if web is None
                else build_web_argv(self.claude_argv0, system, web))
        started = self._mono()
        cost, model = 0.0, "claude-code"
        try:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *argv, cwd=str(self.work_dir), env=child_env(self.environ),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    **({"start_new_session": True} if os.name != "nt" else {}))
            except OSError:
                raise _MaxFailed("missing") from None
            self._proc = proc
            try:
                out, err = await asyncio.wait_for(proc.communicate(REDACTOR.scrub(prompt).encode("utf-8")), timeout)
            except asyncio.TimeoutError:
                await self._stop(proc)
                raise _MaxFailed("timeout") from None
            except asyncio.CancelledError:  # "cancel the niche scan" or the kill switch: `claude` stops too
                await self._stop(proc)
                raise
            finally:
                self._proc = None
            stdout = out[:MAX_STDOUT].decode("utf-8", errors="replace")
            tail = err[-STDERR_TAIL:].decode("utf-8", errors="replace")
            data = parse_result(stdout)
            if data is not None:
                with contextlib.suppress(TypeError, ValueError):
                    cost = float(data.get("total_cost_usd") or 0.0)
                usage = data.get("modelUsage")
                if isinstance(usage, dict) and usage:
                    model = str(next(iter(usage)))
                if data.get("is_error") is False and isinstance(data.get("result"), str):
                    return data["result"]
            text = f"{tail}\n{data.get('result') if data else ''}"
            if _LOGIN.search(text):
                raise _MaxFailed("signed out")
            if _RATE.search(text):
                raise _MaxFailed("rate limited")
            raise _MaxFailed("bad json" if data is None else "failed")
        finally:
            seconds = self._mono() - started
            self._count(seconds)  # every started run used Max time, a failure too
            await self.ledger.record(source=MAX, kind=WORK, model=model, cost_usd=cost, seconds=seconds,
                                     now=self.clock())

    @staticmethod
    async def _stop(proc: asyncio.subprocess.Process) -> None:
        _signal(proc, kill=True)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), KILL_GRACE_SECONDS)

    async def close(self) -> None:
        """At shutdown: stop a running `claude`."""
        if self._proc is not None and self._proc.returncode is None:
            await self._stop(self._proc)
