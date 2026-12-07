"""The office's local check (#1378): this PC's own files, read every five minutes by the office alarm.

On 6 Nov the office settings file was invalid and nobody noticed, and both PC runners stopped for 67 minutes with no
push (#1376). The hourly self-check was too slow for that, so these run on every alarm run, before it asks
Gitea anything: the office Claude settings file is valid JSON with the keys it should have, the bug watch feed is
fresh, HQ's data.json was rebuilt in the last 20 minutes (#1441), and each runner has checked in. Pure functions,
like `self_checks`: a part that couldn't be read is UNKNOWN, never "all fine". HQ's data.json is the one exception: a
missing one is stale, since the refresh that should write it is what is being watched.

When the feed or a runner is down, the alarm starts its existing scheduled task once (`RESTARTABLE`, a fixed list in
code; no other name is ever started), and again at most every 30 minutes while it stays down. A start that fails, or
a thing still down on the next run after a start, is `restart_failed:<key>`. So is a runner that comes up after a
start and goes quiet again within 30 minutes of it (#1704).

Ids name a runner or a key of `RESTARTABLE` only; the settings file's text and values never reach here, only
whether it parsed and which of `SETTINGS_KEYS` are missing.

Split (#1765): the names, ids and snapshot types are in `local_checks_base.py`, the push in `local_checks_text.py`.
Both are re-exported here, so `local_checks.<name>` keeps working.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from .local_checks_base import (
    FEED,
    FEED_STALE,
    FEED_STALE_AFTER,
    HQ_STALE,
    HQ_STALE_AFTER,
    LOCAL_IDS,
    MAX_NAMES,
    RESTARTABLE,
    RETIRED_RUNNERS,
    RETRY_RESTART_AFTER,
    RUNNER_UNSEEN_AFTER,
    SETTINGS_INVALID,
    SETTINGS_KEYS,
    SETTINGS_KEYS_MISSING,
    LocalSnapshot,
    SettingsFacts,
    _mask,
    _minutes,
    missing_keys,
)
from .local_checks_text import local_text
from .office_checks import UNKNOWN, Problem, Result

__all__ = ["FEED", "FEED_STALE", "FEED_STALE_AFTER", "HQ_STALE", "HQ_STALE_AFTER", "LOCAL_IDS", "MAX_NAMES",
           "RESTARTABLE", "RETIRED_RUNNERS", "RETRY_RESTART_AFTER", "RUNNER_UNSEEN_AFTER", "SETTINGS_INVALID",
           "SETTINGS_KEYS", "SETTINGS_KEYS_MISSING", "LocalSnapshot", "SettingsFacts", "hold_paused_runners",
           "local_text", "missing_keys", "restart_results", "restarts_due", "run_local_checks", "tries_left",
           "watched_id"]


def _settings(s: LocalSnapshot, results: dict[str, Result]) -> None:
    if s.settings is None:
        results[SETTINGS_INVALID] = results[SETTINGS_KEYS_MISSING] = UNKNOWN  # missing is not "fine"
    elif not s.settings.valid:
        results[SETTINGS_INVALID] = Problem(SETTINGS_INVALID, True, 0)
        results[SETTINGS_KEYS_MISSING] = UNKNOWN  # its keys can't be told
    else:
        results[SETTINGS_INVALID] = None
        mask = _mask(s.settings.missing)
        results[SETTINGS_KEYS_MISSING] = Problem(SETTINGS_KEYS_MISSING, True, mask) if mask else None


def _feed(s: LocalSnapshot, now: datetime) -> Result:
    if s.feed_at is None:
        return UNKNOWN
    age = now - s.feed_at
    return Problem(FEED_STALE, False, _minutes(age)) if age >= FEED_STALE_AFTER else None


def _hq(s: LocalSnapshot, now: datetime) -> Result:
    """HQ's data.json not rebuilt for HQ_STALE_AFTER. Count 0 means the file is missing."""
    if s.hq_missing:
        return Problem(HQ_STALE, False, 0)
    if s.hq_at is None:
        return None
    age = now - s.hq_at
    return Problem(HQ_STALE, False, _minutes(age)) if age >= HQ_STALE_AFTER else None


def _runners(s: LocalSnapshot, now: datetime, results: dict[str, Result]) -> None:
    if s.runners is None or not s.gitea_up:
        for cid in results:
            if cid.startswith("runner_unseen:"):
                results[cid] = UNKNOWN  # what was open stays open, and nothing clears
        return
    newest: dict[str, datetime | None] = {}
    for runner in s.runners:  # an old row with the same name must not hide the live one (#1376)
        seen = newest.get(runner.name)
        if runner.name not in newest or (runner.last_seen is not None and (seen is None or runner.last_seen > seen)):
            newest[runner.name] = runner.last_seen
    for name, last_seen in newest.items():
        if name in RETIRED_RUNNERS:
            continue
        cid = f"runner_unseen:{name}"
        if last_seen is None:
            results[cid] = UNKNOWN
        elif now - last_seen >= RUNNER_UNSEEN_AFTER:
            results[cid] = Problem(cid, True, _minutes(now - last_seen))
        else:
            results[cid] = None


def run_local_checks(s: LocalSnapshot, now: datetime, known: Iterable[str] = ()) -> dict[str, Result]:
    """Every result but `restart_failed` (see `restart_results`). `known` is what the saved state has open: a runner
    no longer in the table clears."""
    results: dict[str, Result] = {cid: None for cid in known if not cid.startswith("restart_failed:")}
    _settings(s, results)
    results[FEED_STALE] = _feed(s, now)
    results[HQ_STALE] = _hq(s, now)
    _runners(s, now, results)
    return results


# -- restarts

def watched_id(key: str) -> str:
    """The check that says whether `key` of RESTARTABLE is down."""
    return FEED_STALE if key == FEED else f"runner_unseen:{key}"


def hold_paused_runners(results: dict[str, Result]) -> list[str]:
    """#1648: the Docker guard has stopped this PC's runners on purpose (low disk, a planned pause, Docker down). Their
    checks become UNKNOWN, so none is started or pushed as down, and what was open stays open with no false "back to
    normal". Returns the runners that were down, for the log line."""
    down = []
    for key in RESTARTABLE:
        cid = watched_id(key)
        if key == FEED or cid not in results:
            continue
        if isinstance(results[cid], Problem):
            down.append(key)
        results[cid] = UNKNOWN
    return down


def restarts_due(results: Mapping[str, Result], tried: Mapping[str, datetime], now: datetime) -> list[str]:
    """The keys of RESTARTABLE to start now: down, and not tried in the last RETRY_RESTART_AFTER. One try each."""
    return [key for key in RESTARTABLE if isinstance(results.get(watched_id(key)), Problem)
            and (key not in tried or not timedelta(0) <= now - tried[key] < RETRY_RESTART_AFTER)]


def restart_results(results: Mapping[str, Result], tried_before: Mapping[str, datetime],
                    started: Mapping[str, bool]) -> dict[str, Result]:
    """`restart_failed:<key>` for each key: a start this run that failed, or a start on an earlier run (`tried_before`)
    with the thing still down. It clears when the thing is up, and stays as it was while that can't be read."""
    out: dict[str, Result] = {}
    for key in RESTARTABLE:
        cid = f"restart_failed:{key}"
        watched = results.get(watched_id(key))
        if watched is UNKNOWN:
            out[cid] = UNKNOWN
        elif not isinstance(watched, Problem):
            out[cid] = None
        elif started.get(key) is False or key in tried_before:
            out[cid] = Problem(cid, True, 0)
        else:
            out[cid] = None  # just started: the next run tells whether it came back
    return out


def tries_left(results: Mapping[str, Result], tried: Mapping[str, datetime], now: datetime) -> dict[str, datetime]:
    """The start times worth keeping: a thing that is up again forgets its tries. A runner keeps its start for
    RETRY_RESTART_AFTER + RUNNER_UNSEEN_AFTER even when up (#1704): one that goes quiet within RETRY_RESTART_AFTER of
    the start only reads as down RUNNER_UNSEEN_AFTER later, and that run must still see the try to push
    `restart_failed` instead of quietly restarting it in a loop."""
    return {key: when for key, when in tried.items()
            if key in RESTARTABLE and watched_id(key) in results
            and (results[watched_id(key)] is not None
                 or (key != FEED and timedelta(0) <= now - when < RETRY_RESTART_AFTER + RUNNER_UNSEEN_AFTER))}
