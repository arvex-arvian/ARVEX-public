"""The Flow clip chain's settings, errors, file names and ledger (#1109), split out of `flow.py` (#1767). The
ledger rules are described in `flow.py`. `from arvex.youtube.flow import X` still works for every name here."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .plan import ShortFolder
from .review import folder_lock

LOG = "flow_log.json"
REPORT = "flow_report.md"
CLIPS = "clips"
MAX_DAILY = 50  # the free credits a day; the setting can only lower it
DEFAULT_COST = 10  # Veo 3.1 Lite, 8 s, one output
CLIP_SECONDS = 8
CLIP_TIMEOUT = 360.0  # six minutes for one generation, then it counts as failed (and is never retried)
FRAME_TIMEOUT = 20.0

STARTED, OK, FAILED = "started", "ok", "failed"


class FlowError(Exception):
    """Something in Flow stopped the run. `code` picks the spoken line; the text is for the log only."""

    code = "page_changed"


class FlowSignedOut(FlowError):
    code = "signed_out"


class FlowPageChanged(FlowError):
    code = "page_changed"


class FlowCostUnread(FlowError):
    code = "cost_unread"


class FlowPaidDialog(FlowError):
    code = "paid_dialog"


class FlowHumanCheck(FlowError):
    code = "human_check"


class FlowClipFailed(FlowError):
    code = "failed"


class FlowClipTimeout(FlowError):
    code = "timeout"


class FlowUnreachable(FlowError):
    code = "unreachable"


def clips_dir(folder: ShortFolder) -> Path:
    return folder.path / CLIPS


def clip_path(folder: ShortFolder, n: int) -> Path:
    return clips_dir(folder) / f"shot-{n:02d}.mp4"


def last_frame_path(folder: ShortFolder, n: int) -> Path:
    return clips_dir(folder) / f"shot-{n:02d}-last.png"


def daily_cap(configured: int) -> int:
    """The daily credit setting, kept between 0 and MAX_DAILY."""
    return max(0, min(int(configured), MAX_DAILY))


# --- the ledger ---

def read_log(folder: ShortFolder) -> list[dict]:
    """The ledger rows, or [] when there is none. Raises OSError or ValueError for a file that can't be read."""
    path = folder.path / LOG
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("not a list")
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("shot"), int)]


class LogUnreadable(FlowError):
    code = "log_unreadable"


def safe_rows(folder: ShortFolder) -> list[dict]:
    """The ledger, or LogUnreadable: with a damaged ledger the credits already spent are unknown, so nothing runs."""
    try:
        return read_log(folder)
    except (OSError, ValueError) as exc:
        raise LogUnreadable("flow_log.json can't be read") from exc


def _write_log(folder: ShortFolder, rows: list[dict]) -> None:
    path = folder.path / LOG
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def put_row(folder: ShortFolder, row: dict) -> None:
    """Save `row` as shot `row["shot"]`'s row (replacing the same shot's earlier one). Raises OSError."""
    with folder_lock(folder.path):
        rows = [r for r in safe_rows(folder) if r["shot"] != row["shot"]]
        rows.append(row)
        _write_log(folder, sorted(rows, key=lambda r: r["shot"]))


def spent_on(rows: list[dict], day: str) -> int:
    """Credits the rows from `day` (YYYY-MM-DD) spent: every row counts, `started` and `failed` too."""
    return sum(int(r.get("cost") or 0) for r in rows if str(r.get("at", ""))[:10] == day)
