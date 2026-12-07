"""Read the office's four parts from Gitea and turn the answers into a snapshot (#1634)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from .gitea import GiteaError
from .office_checks import OfficeSnapshot
from .office_read_base import PAGE, GiteaLike, ReadOnlyGitea
from .office_read_files import read_runner_labels
from .office_read_jobs import _job_lists, parse_job_lists, parse_runners
from .office_read_prs import parse_merged, parse_merged_links, parse_open
from .runner_report import planned_pauses, without_runners

log = logging.getLogger(__name__)

PARTS = ("merged", "open", "jobs", "runners")


async def read_office(gitea: GiteaLike,
                      runner_db: Path | None = None) -> tuple[OfficeSnapshot, dict[str, int | None]]:
    """The office now, from five GETs in parallel, and the parts that failed with their HTTP status (None for a
    network error or an answer we can't read). Never raises GiteaError: a failed part is None in the snapshot.
    `runner_db` is Gitea's database, read for the runners' labels only (#1334); None, they aren't known."""
    found, labels = await asyncio.gather(fetch_office(gitea), asyncio.to_thread(read_runner_labels, runner_db))
    snapshot, failed = office_from(found)
    return replace(snapshot, runner_labels=labels), failed


async def fetch_office(gitea: GiteaLike) -> list[Any]:
    """The four answers (PARTS order), a GiteaError or other Exception in place of a part that failed. The jobs part
    is two calls (`_job_lists`). A runner on a fresh reported pause (`runner_report`, #1665) is left out of the
    runners answer, so it is neither offline nor idle."""
    reader = ReadOnlyGitea(gitea)
    calls = (
        reader.get("/pulls", {"state": "closed", "sort": "recentupdate", "limit": PAGE}),
        reader.get("/pulls", {"state": "open", "limit": PAGE}),
        _job_lists(reader),
        reader.get("/actions/runners"),
    )
    found = await asyncio.gather(*calls, return_exceptions=True)
    for answer in found:
        if isinstance(answer, BaseException) and not isinstance(answer, Exception):
            raise answer  # a cancel is never swallowed
    paused = await asyncio.to_thread(planned_pauses)  # #1665: a reported pause on PRIVATE is not "offline"
    return [*found[:3], without_runners(found[3], paused)]


def office_from(found: list[Any]) -> tuple[OfficeSnapshot, dict[str, int | None]]:
    """The snapshot and the failed parts, from what `fetch_office` returned."""
    parsers = (parse_merged, parse_open, parse_job_lists, parse_runners)
    parts: list[Any] = []
    failed: dict[str, int | None] = {}
    for name, answer, parse in zip(PARTS, found, parsers, strict=True):
        if isinstance(answer, GiteaError):
            failed[name] = answer.status
            parts.append(None)
            continue
        if isinstance(answer, Exception):
            log.warning("Reading the office's %s failed (%s)", name, type(answer).__name__)
            failed[name] = None
            parts.append(None)
            continue
        parts.append(parse(answer))
        if parts[-1] is None:
            failed[name] = None  # an answer of the wrong shape
    merged = parse_merged_links(found[0]) if parts[0] is not None else None
    jobs, queued_more = parts[2] if parts[2] is not None else (None, 0)
    if jobs is not None and queued_more is None:
        queued = found[2][1]
        failed["jobs"] = queued.status if isinstance(queued, GiteaError) else None  # the queue alone is unknown
        if isinstance(queued, Exception) and not isinstance(queued, GiteaError):
            log.warning("Reading the office's queued jobs failed (%s)", type(queued).__name__)
    return OfficeSnapshot(parts[0], parts[1], jobs, parts[3], merged=merged, queued_more=queued_more), failed
