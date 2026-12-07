"""The office self-check's reads (#1246): open PRs and their CI, the timers, the release, the copy (#1634)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .. import update
from .office_read_base import PAGE, GiteaLike, ReadOnlyGitea, _dicts, _labels, _number, _quiet, _time, file_mtime
from .office_read_ci import (
    _SHA,
    CLASH_LABEL,
    _merge_ready_at,
    parse_copy_compare,
    parse_has_ci,
    parse_labelled_at,
    parse_newest_run,
    parse_release,
    parse_workflows,
)
from .office_read_files import read_backup_night
from .self_checks import NO_RELEASE_AFTER, TIMERS, PrCi, SelfSnapshot
from .self_checks_uploads import Uploads, parse_cost_cache, parse_saved_runs

MAX_PR_PAGES = 4  # 200 open PRs: far more than the office ever holds
ARTIFACT_PAGES = 30  # 1500 artifacts: 8 days of every role run's cost records, with room to spare
PR_READS_AT_ONCE = 6
TIMER_RUNS = 20  # a burst of cancelled runs (the concurrency queue) shouldn't hide the last real one
TIMELINE_PAGES = 6  # a clashing PR's timeline, newest label last: 300 entries is far past any PR's
NIGHTLY_WORKFLOW = "ci.yml"  # scripts/release_due.py's nightly (#2290); a test keeps the two the same
# scripts/release_due.py's due_at(now, tag, released, commits since it, nightly runs): when the weekly release
# became due, or None. A scheduled run tests main, which is never rewritten, so its commit is in main's line.
Due = Callable[[datetime, str, datetime, int, list[dict]], datetime | None]


async def _open_prs(reader: ReadOnlyGitea) -> list[dict] | None:
    found: list[dict] = []
    for page in range(1, MAX_PR_PAGES + 1):
        batch = _dicts(await _quiet(reader.get("/pulls", {"state": "open", "limit": PAGE, "page": page})))
        if batch is None:
            return None
        found += batch
        if len(batch) < PAGE:
            break
    return found


async def _labelled_at(reader: ReadOnlyGitea, number: int, label: str) -> datetime | None:
    """None when the timeline can't be read whole: a newer add could be on a page that failed."""
    entries: list[dict] = []
    for page in range(1, TIMELINE_PAGES + 1):
        batch = _dicts(await _quiet(reader.get(f"/issues/{number}/timeline", {"limit": PAGE, "page": page})))
        if batch is None:
            return None
        entries += batch
        if len(batch) < PAGE:
            return parse_labelled_at(entries, label)
    return None


async def _pr_ci(reader: ReadOnlyGitea, pr: dict, limit: asyncio.Semaphore) -> PrCi | None:
    head = pr.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    if not _number(pr.get("number")) or not isinstance(sha, str) or not _SHA.fullmatch(sha):
        return None
    clash = CLASH_LABEL in _labels(pr)
    async with limit:
        since = await _labelled_at(reader, pr["number"], CLASH_LABEL) if clash else None
        runs = await _quiet(reader.get("/actions/workflows/ci.yml/runs", {"head_sha": sha, "limit": PAGE}))
        has_ci = parse_has_ci(runs)
        if has_ci is not False:
            return PrCi(pr["number"], has_ci, merge_ready_at=_merge_ready_at(pr, runs), clash=clash,
                        clash_since=since)
        commit = await _quiet(reader.get(f"/git/commits/{sha}", {"stat": "false", "files": "false",
                                                                 "verification": "false"}))
    info = commit.get("commit") if isinstance(commit, dict) else None
    committer = info.get("committer") if isinstance(info, dict) else None
    when = _time(committer.get("date")) if isinstance(committer, dict) else None
    opened = _time(pr.get("created_at"))
    return PrCi(pr["number"], False, max(when, opened) if when and opened else when, clash=clash, clash_since=since)


async def _read_prs(reader: ReadOnlyGitea) -> tuple[PrCi, ...] | None:
    prs = await _open_prs(reader)
    if prs is None:
        return None
    limit = asyncio.Semaphore(PR_READS_AT_ONCE)
    found = await asyncio.gather(*(_pr_ci(reader, pr, limit) for pr in prs))
    return tuple(pr for pr in found if pr is not None)


async def _read_timers(reader: ReadOnlyGitea) -> dict[str, datetime | None]:
    answers = await asyncio.gather(*(_quiet(reader.get(f"/actions/workflows/{name}/runs", {"limit": TIMER_RUNS}))
                                     for name in TIMERS))
    return {name: parse_newest_run(answer) for name, answer in zip(TIMERS, answers, strict=True)
            if answer is not None}


async def _read_release(reader: ReadOnlyGitea, now: datetime, due: Due) -> tuple[datetime | None, bool | None,
                                                                                 datetime | None]:
    release = parse_release(await _quiet(reader.get("/releases", {"limit": 5})))
    if release is None:
        return None, None, None
    tag, when = release
    if now - when < NO_RELEASE_AFTER:
        return when, None, None  # these reads wouldn't change the answer
    compare, runs = await asyncio.gather(
        _quiet(reader.get(f"/compare/{tag}...main")),
        _quiet(reader.get(f"/actions/workflows/{NIGHTLY_WORKFLOW}/runs", {"event": "schedule", "limit": PAGE})))
    ahead, nightly = parse_copy_compare(compare), _dicts(runs, "workflow_runs")
    if ahead is None or nightly is None:
        return when, None, None
    became = due(now, tag, when, ahead[0], nightly)
    return when, became is not None, became


async def _read_copy(reader: ReadOnlyGitea, copy: Path | None) -> tuple[int | None, datetime | None]:
    """How far the copy of ARVEX at `copy` is behind main (#1304): its HEAD read locally, the count from Gitea."""
    if copy is None:
        return None, None
    head = await asyncio.to_thread(update.head_sha, copy)
    if head is None or not _SHA.fullmatch(head):
        return None, None
    found = parse_copy_compare(await _quiet(reader.get(f"/compare/{head}...main")))
    return (None, None) if found is None else found


def _cost_cache(path: Path | None) -> tuple[tuple[tuple[str, str, datetime], ...], datetime | None] | None:
    try:
        return parse_cost_cache(path.read_text(encoding="utf-8")) if path is not None else None
    except (OSError, UnicodeDecodeError):
        return None


async def _read_uploads(reader: ReadOnlyGitea, cost_cache: Path | None) -> Uploads | None:
    """The cost cache, then every page of artifacts (none are asked for without a cache). None if any part fails."""
    cache = await asyncio.to_thread(_cost_cache, cost_cache)
    if cache is None:
        return None
    logged, scanned = cache
    saved: set[tuple[str, str]] = set()
    for page in range(1, ARTIFACT_PAGES + 1):
        answer = await _quiet(reader.get("/actions/artifacts", {"limit": PAGE, "page": page}))
        runs, batch = parse_saved_runs(answer), _dicts(answer, "artifacts")
        if runs is None or batch is None:
            return None
        saved |= runs
        if len(batch) < PAGE:
            return Uploads(logged, frozenset(saved), scanned)
    return None  # more than the pages read: an artifact past them could be the one that looks missing


async def read_self(gitea: GiteaLike, now: datetime, due: Due,
                    copy: Path | None = None, helper_log: Path | None = None,
                    helper_beat: Path | None = None, backup_window: Path | None = None,
                    gitea_db: Path | None = None, cost_cache: Path | None = None) -> SelfSnapshot:
    """What the self-check needs, all GET. A part that can't be read is None. Never raises GiteaError. `due` is
    scripts/release_due.py's weekly release rule (due_at, #2298), passed in because arvex/ doesn't
    import scripts/. `copy` is the folder of the running copy of ARVEX, for the `copy_behind` check.
    `helper_log` and `helper_beat` are the files on this PC (#1301), `backup_window` and `gitea_db` too (#1455),
    and `cost_cache`, the dashboard's record of each role job's logged cost (#1303)."""
    reader = ReadOnlyGitea(gitea)
    (workflows, prs, last_run, (release_at, release_due, release_due_at), (behind, oldest), helper_log_at,
     helper_beat_at, backup, uploads) = await asyncio.gather(
        _quiet(reader.get("/actions/workflows")), _read_prs(reader), _read_timers(reader),
        _read_release(reader, now, due), _read_copy(reader, copy), asyncio.to_thread(file_mtime, helper_log),
        asyncio.to_thread(file_mtime, helper_beat), asyncio.to_thread(read_backup_night, backup_window, gitea_db),
        _read_uploads(reader, cost_cache))
    return SelfSnapshot(parse_workflows(workflows), prs, last_run, release_at, release_due, release_due_at,
                        copy_behind=behind, copy_oldest_at=oldest, helper_log_at=helper_log_at,
                        helper_beat_at=helper_beat_at, backup=backup, uploads=uploads)
