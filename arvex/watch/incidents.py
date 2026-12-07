"""One local incident log (#1450): every kind of ARVEX failure is one line in `data/incidents.jsonl` with a count.

Slice 1 reads two sources, read only: the glitch list (`arvex/glitches.py`, which owns the privacy rules) and how
the last run ended (`arvex/lifeline.py`). The same source and kind again updates the one open line instead of
adding another. The file holds times, kinds and log templates only, never what Dilshan said, ARVEX's reply,
tokens or user names in paths. Nothing here touches the network, GitHub or Gitea.

Split (#1765): the rows, their id, the merge rule and the source mapping are in `incidents_rows.py`, re-exported
here. `IncidentLog` and `DEFAULT_PATH` stay together here: tests patch `incidents.DEFAULT_PATH`.
"""

from __future__ import annotations

import hashlib  # noqa: F401  (kept reachable as `incidents.hashlib`, as before the split)
import json
import logging
import os
import threading
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .. import glitches, lifeline
from ..config import PROJECT_ROOT
from .incidents_rows import (
    GUARDED,
    MANUAL,
    MAX_INCIDENTS,
    OPEN,
    SUMMARY_KEEP,
    Incident,
    clean,
    from_glitch,
    from_last_run,
    incident_id,
    merge,
)

__all__ = ["DEFAULT_PATH", "GUARDED", "MANUAL", "MAX_INCIDENTS", "OPEN", "SUMMARY_KEEP", "Incident", "IncidentLog",
           "clean", "from_glitch", "from_last_run", "incident_id", "merge", "note_last_run", "sync_glitches"]

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "incidents.jsonl"  # data/ is git-ignored

_lock = threading.RLock()  # re-entrant: sync and note_last_run hold it across record_many
_warned: set[str] = set()  # sources already warned about in this process


def _warn_once(source: str, why: str) -> None:
    if source not in _warned:
        _warned.add(source)
        log.warning("Incident source %s skipped (%s)", source, why)


class IncidentLog:
    """`data/incidents.jsonl`: one incident per line, and a small cursor file so a source is never counted twice."""

    def __init__(self, path: Path | None = None, state_path: Path | None = None) -> None:
        self.path = path if path is not None else DEFAULT_PATH
        self.state_path = state_path if state_path is not None else self.path.with_name("incidents_state.json")

    def all(self) -> list[Incident]:
        """Every incident, bad lines skipped. A missing file is none; other read errors raise."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        rows = []
        for line in text.splitlines():
            try:
                d = json.loads(line)
                if d.get("status") not in (OPEN, GUARDED, MANUAL) or glitches.parse_at(d.get("last_seen")) is None:
                    continue
                rows.append(Incident(**{k: d[k] for k in Incident.__dataclass_fields__ if k in d}))
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
        return rows

    def open(self) -> list[Incident]:
        return [r for r in self.all() if r.status == OPEN]

    def _write(self, rows: list[Incident]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text("".join(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        for _ in range(10):  # an open read can hold the file; Windows then refuses the swap
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:
                time.sleep(0.05)
        os.replace(tmp, self.path)

    def record_many(self, items: list[tuple[str, str, str, datetime]]) -> None:
        with _lock:
            rows = self.all()
            for source, kind, summary, at in items:
                rows = merge(rows, source, kind, summary, at)
            if items:
                self._write(rows)

    def record(self, source: str, kind: str, summary: str, at: datetime | None = None) -> Incident:
        self.record_many([(source, kind, summary, at or glitches._now())])
        return next(r for r in self.all() if r.id == incident_id(source, clean(kind)))

    def state(self) -> dict:
        try:
            d = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        for _ in range(10):  # same swap as `_write`: a kill mid-write never leaves half a cursor
            try:
                os.replace(tmp, self.state_path)
                return
            except PermissionError:
                time.sleep(0.05)
        os.replace(tmp, self.state_path)


def sync_glitches(log_: IncidentLog, glitch_log: glitches.GlitchLog) -> int:
    """Count the glitches written since the last sync and return how many were new. A missing, empty or
    unreadable glitch file is skipped with one warning. The cursor holds the last time and how many rows
    at that second were already taken."""
    try:
        rows = glitches._read_rows(glitch_log.path)
    except OSError as exc:
        _warn_once("glitches", type(exc).__name__)
        return 0
    if not rows:
        _warn_once("glitches", "missing or empty")
        return 0
    rows.sort(key=lambda r: glitches.parse_at(r["at"]))  # stable: file order within one second
    with _lock:  # two syncs at once must not both take the same rows
        return _sync_rows(log_, rows)


def _sync_rows(log_: IncidentLog, rows: list[dict]) -> int:
    state = log_.state()
    cursor = glitches.parse_at(state["glitch_at"]) if state.get("glitch_at") else None
    skip = state["glitch_n"] if isinstance(state.get("glitch_n"), int) else 0
    items, taken, last = [], 0, cursor
    for r in rows:
        at = glitches.parse_at(r["at"])
        if cursor is not None:
            if at < cursor:
                continue
            if at == cursor and taken < skip:
                taken += 1
                continue
        detail = r.get("detail")
        items.append((*from_glitch(glitches.Glitch(str(r["at"]), r["kind"], detail if isinstance(detail, dict)
                                                   else {})), at))
        last = at
    if not items:
        return 0
    log_.record_many(items)
    n = sum(1 for r in rows if glitches.parse_at(r["at"]) == last)
    log_.save_state({**state, "glitch_at": last.isoformat(), "glitch_n": n})
    return len(items)


def note_last_run(crash_file: Path | None = None, log_: IncidentLog | None = None,
                  exit_file: Path | None = None) -> bool:
    """Call at start-up, before `watch_exit` overwrites the record: counts how the last run ended if it crashed.
    True when a new crash was recorded. Never raises."""
    try:
        log_ = log_ or IncidentLog()
        exit_file = exit_file or lifeline.EXIT_FILE
        if crash_file is None:
            from ..console import log_file
            crash_file = log_file().with_name("crash.log")
        record = lifeline._read(exit_file)
        if not record:
            _warn_once("lifeline", "missing, empty or broken")
            return False
        at = record.get("at")
        with _lock:
            if not isinstance(at, (int, float)) or log_.state().get("lifeline_at") == at:
                return False  # nothing usable, or this run's end was already counted
            mapped = from_last_run(record, lifeline.last_exit(exit_file, crash_file, booted=0.0))
            if mapped is None:
                return False
            log_.record_many([(*mapped, datetime.fromtimestamp(at).astimezone())])
            log_.save_state({**log_.state(), "lifeline_at": at})
            return True
    except Exception as exc:  # noqa: BLE001  start-up never waits on the incident log
        log.warning("Couldn't note how the last run ended (%s)", type(exc).__name__)
        return False
