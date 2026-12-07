"""The short report's two Gitea lines (#2374): PRs sent back or parked now, and main-red breaks in the window.

No state file keeps either, so each is one GET (paged) through the shared Gitea `call` (import_bundles.call, given a
short timeout by the caller). Sent back and parked are counted now, with stuck_alert.pr_counts(), because there is
no history for them. A main-red break is a ticket main_red_watch filed (title main_red_watch_rules.TITLE plus the
check) created inside the window; it is fixed when that ticket is closed. Only counts, the check's workflow name
(CI, Security) and ticket numbers go out. A failed read is "unknown" for that line only.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timezone

TITLE = "Bug: main is red: "  # main_red_watch_rules.TITLE (not copied to the office PC); a test keeps them equal
CHECK = re.compile(r"[A-Za-z][\w .-]{0,30}")  # a workflow name such as "CI" or "Security"; anything else is "a check"
PAGES = 8
SHOWN = 4  # breaks named on the line; the push stays short


def _paged(call, path: str) -> list[dict]:
    out: list[dict] = []
    for page in range(1, PAGES + 1):
        batch = call("GET", f"{path}&limit=50&page={page}")
        if not isinstance(batch, list):
            raise ValueError("not a list")
        out += [x for x in batch if isinstance(x, dict)]
        if len(batch) < 50:
            break
    return out


def sent_back_line(call) -> str:
    try:
        from stuck_alert import pr_counts  # here, so a helper missing on the office PC blanks only this line

        back, parked, _ = pr_counts(_paged(call, "/pulls?state=open"))
    except Exception:  # noqa: BLE001 - Gitea down, slow or odd, or stuck_alert missing: this line only is unknown
        return "PRs sent back or parked now: unknown."
    return f"PRs now: {back} sent back, {parked} of them parked waiting on you."


def _epoch(at) -> float | None:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _check(title: str) -> str:
    name = title[len(TITLE):].split(" / ")[0].strip()
    return name if CHECK.fullmatch(name) else "a check"


def breaks(call, start: float, end: float) -> list[tuple[str, int, bool]]:
    """(check, ticket number, fixed) for each main-red ticket created in [start, end), oldest first."""
    since = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = urllib.parse.quote(TITLE.strip())
    found = []
    for t in _paged(call, f"/issues?state=all&type=issues&q={query}&since={since}"):
        title, n, at = t.get("title"), t.get("number"), _epoch(t.get("created_at"))
        if not isinstance(title, str) or not title.startswith(TITLE) or not isinstance(n, int) or isinstance(n, bool):
            continue
        if at is not None and start <= at < end:
            found.append((at, _check(title), n, t.get("state") == "closed"))
    return [(check, n, fixed) for _, check, n, fixed in sorted(found)]


def main_red_lines(call, start: float, end: float) -> tuple[str, list[str]]:
    """The main-red line, and an Issues line for each break still red."""
    try:
        found = breaks(call, start, end)
    except Exception:  # noqa: BLE001 - this line only is unknown
        return "Main red: unknown.", []
    if not found:
        return "Main red: no breaks.", []
    parts = [f"{check} #{n} {'fixed' if fixed else 'still red'}" for check, n, fixed in found[:SHOWN]]
    if len(found) > SHOWN:
        parts.append(f"{len(found) - SHOWN} more")
    word = "break" if len(found) == 1 else "breaks"
    still = [f"Main still red: {check} #{n}." for check, n, fixed in found if not fixed]
    return f"Main red: {len(found)} {word}: {', '.join(parts)}.", still
