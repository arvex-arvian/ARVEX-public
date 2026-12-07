"""The office alarm's extra reads (#1152): Gitea's health, the pause, the queue, the autopilot, the fast lane."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from .alarm_checks import AlarmSnapshot
from .gitea import GiteaError
from .office_checks import WATCHED_RUNNERS
from .office_read_alarm_ci import parse_prs_waiting, read_alarm_ci
from .office_read_base import _LABEL, PAGE, GiteaLike, ReadOnlyGitea, _dicts, _labels, _number, _quiet, file_mtime
from .office_read_files import read_backup_lock, read_runner_labels
from .office_read_office import PARTS, fetch_office, office_from

HEALTHZ_TIMEOUT = 3.0  # seconds
HEALTHZ_RETRY_AFTER = 20.0  # seconds: a failed /api/healthz is tried once more after this
PAUSED_LABEL = "office-paused"
QUEUE_LABEL = "office-queue"
IN_REVIEW_LABEL = "in-review"
AUTOPILOT_VARIABLE = "OFFICE_AUTOPILOT"
FAST_RUNNER_VARIABLE = "OFFICE_FAST_RUNNER"  # the fast lane's runner label (#1328); not set, there is none


async def probe_healthz(base_url: str, session_factory: Callable[[], Any] | None = None,
                        timeout: float = HEALTHZ_TIMEOUT) -> bool:
    """One GET of `<base_url>/api/healthz`, no token, no redirects. True only for HTTP 200. Never raises."""
    session = (session_factory or aiohttp.ClientSession)()
    try:
        async with session.get(base_url.rstrip("/") + "/api/healthz", allow_redirects=False,
                               timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            return resp.status == 200
    except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError, OSError, ValueError):  # two classes on 3.10
        return False
    finally:
        await session.close()


async def healthz_with_retry(probe: Callable[[], Awaitable[bool]],
                             sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                             retry_after: float = HEALTHZ_RETRY_AFTER) -> bool:
    """True if Gitea answers now or at the one retry. False means it didn't answer twice, `retry_after` apart."""
    if await probe():
        return True
    await sleep(retry_after)
    return await probe()


def parse_paused(answer: Any) -> bool | None:
    issues = _dicts(answer)
    return None if issues is None else bool(issues)


def parse_queued(answer: Any) -> int | None:
    """Open office-queue tickets that are not waiting in review."""
    issues = _dicts(answer)
    return None if issues is None else sum(1 for i in issues if IN_REVIEW_LABEL not in _labels(i))


def parse_autopilot(answer: Any) -> bool | None:
    value = answer.get("data") if isinstance(answer, dict) else None
    return value.strip().lower().startswith("true") if isinstance(value, str) else None


def parse_busy(answer: Any) -> dict[int, bool] | None:
    """Watched runners by id: busy or not. None unless Gitea says for every one of them."""
    runners = _dicts(answer, "runners")
    if runners is None:
        return None
    watched = [r for r in runners if _number(r.get("id")) and r.get("name") in WATCHED_RUNNERS]
    if not watched or not all(isinstance(r.get("busy"), bool) for r in watched):
        return None
    return {r["id"]: r["busy"] for r in watched}


def parse_fast_label(answer: Any) -> str | None:
    """OFFICE_FAST_RUNNER's label, "" when it is empty, None when it isn't a plain label (it is told by name)."""
    value = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if not value or _LABEL.fullmatch(value) else None


async def _fast_label(reader: ReadOnlyGitea) -> str | None:
    """The fast lane's label. Empty when the variable isn't set: Gitea's 404 is the one error that means "no fast
    lane" rather than "unknown"."""
    try:
        return parse_fast_label(await reader.get(f"/actions/variables/{FAST_RUNNER_VARIABLE}"))
    except GiteaError as err:
        return "" if err.status == 404 else None


async def read_alarm(gitea: GiteaLike, healthz: Callable[[], Awaitable[bool]],
                     sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                     merge_log: Path | None = None, runner_db: Path | None = None,
                     backup_lock: Path | None = None, now: datetime | None = None) -> AlarmSnapshot:
    """What the alarm needs: /api/healthz first, and only if Gitea answers, the office and the extra parts, all
    GET (nine calls; the runners' answer serves both the office and `runner_busy`, the open PRs' `prs_waiting`), CI
    on main and the review desk (`read_alarm_ci`, a few more), and the runners' labels from Gitea's database at
    `runner_db` (#1334). With Gitea down, only the nightly backup's lock at `backup_lock` (#1692). A part that can't
    be read is None. Never raises GiteaError. `now` dates the review desk's runs (default: the clock)."""
    if not await healthz_with_retry(healthz, sleep):
        return AlarmSnapshot(healthz_ok=False, backup_since=await asyncio.to_thread(read_backup_lock, backup_lock))
    reader = ReadOnlyGitea(gitea)
    issues = {"state": "open", "type": "issues"}
    found, paused, queued, autopilot, fast, labels, ci = await asyncio.gather(
        fetch_office(gitea),
        _quiet(reader.get("/issues", {**issues, "labels": PAUSED_LABEL, "limit": 1})),
        _quiet(reader.get("/issues", {**issues, "labels": QUEUE_LABEL, "limit": PAGE})),
        _quiet(reader.get(f"/actions/variables/{AUTOPILOT_VARIABLE}")),
        _fast_label(reader), asyncio.to_thread(read_runner_labels, runner_db),
        read_alarm_ci(reader, now or datetime.now(timezone.utc)))
    runners = found[PARTS.index("runners")]
    busy = parse_busy(runners) if not isinstance(runners, Exception) else None
    open_prs = found[PARTS.index("open")]
    waiting = parse_prs_waiting(open_prs) if not isinstance(open_prs, Exception) else None
    office = replace(office_from(found)[0], runner_labels=labels)
    return AlarmSnapshot(True, office, parse_paused(paused), parse_autopilot(autopilot),
                         parse_queued(queued), busy, file_mtime(merge_log), fast, prs_waiting=waiting, **ci)
