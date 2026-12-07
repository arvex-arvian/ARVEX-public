"""The speed alarm's pure part, for scripts/platform_safety.py: its thresholds, the office's own logins, the rolling
count, the reasons, the alert text and the once-a-day rule. No gh calls here: those stay in platform_safety.py,
where the tests patch them. platform_safety.py re-exports these names.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

# The speed alarm: the office's own activity above any of these pauses the office.
ALARM = {
    "prs_per_hour": 15,
    "issues_per_day": 60,
    "comments_per_day": 150,
    # Claude role runs (one office-cost artifact each), not every workflow run: the free scheduled housekeeping
    # alone is several hundred runs a day and must never trip the alarm.
    "role_runs_per_day": 400,
}
ALARM_GAP = timedelta(hours=24)  # after one alert, no second one for this long, even if the labels came off
BOTS = office_bots.logins() | {"office-bot"}
MARKER = "<!-- speed-alarm -->"


def within(times: list[datetime], now: datetime, hours: float) -> int:
    return sum(1 for t in times if now - t <= timedelta(hours=hours))


def alarm_reasons(counts: dict[str, int], thresholds: dict[str, int] | None = None) -> list[str]:
    """Plain sentences for every count over its threshold; empty means the pace is fine."""
    words = {"prs_per_hour": "pull requests opened in the last hour", "issues_per_day": "issues opened in 24 hours",
             "comments_per_day": "bot comments in 24 hours", "role_runs_per_day": "Claude role runs in 24 hours"}
    limits = thresholds or ALARM
    return [f"{counts[k]} {words[k]} (limit {v})" for k, v in limits.items() if counts.get(k, 0) > v]


def alert_text(reasons: list[str], owner: str) -> str:
    lines = [MARKER, "### Speed alarm", "",
             f"@{owner} the office went faster than the platform-safety limits, so I paused it "
             "(`office-paused` and `speed-alarm` on this issue). Running work finishes; nothing new starts.", ""]
    lines += [f"- {r}" for r in reasons]
    lines += ["", "When you have looked, remove both labels to start the office again. "
              "The limits are in `scripts/platform_safety.py` and `docs/owner-rules.md`."]
    return "\n".join(lines)


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def alerted_lately(comments: list[dict], now: datetime, gap: timedelta = ALARM_GAP) -> bool:
    """A speed-alarm alert went out within `gap`, so a new one waits even if Dilshan lifted the pause."""
    return any((c.get("body") or "").startswith(MARKER) and (c.get("user") or {}).get("login") in BOTS
               and now - parse_time(c["created_at"]) < gap for c in comments)
