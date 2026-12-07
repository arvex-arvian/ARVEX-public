"""The usage watch's plan week, Melbourne times, plan read, forecast and warnings (moved out of usage_watch.py, #1773).

scripts/usage_watch.py re-exports the names here, so `usage_watch.<name>` keeps working.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MELBOURNE = ZoneInfo("Australia/Melbourne")
THRESHOLDS = (70, 90)
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
_COST = re.compile(r"^office-cost-(\d+)c-")
FORECAST_HOURS = 6


def week_start(now: datetime) -> datetime:
    """When the Claude plan's week began: the last Monday 10:00 in Melbourne."""
    local = now.astimezone(MELBOURNE)
    start = (local - timedelta(days=local.weekday())).replace(hour=10, minute=0, second=0, microsecond=0)
    if start > local:
        start -= timedelta(days=7)
    return start.astimezone(timezone.utc)


def mel(t: datetime) -> str:
    """Melbourne time a beginner reads at a glance: "Thu 30 Oct, 4:15 pm"."""
    local = t.astimezone(MELBOURNE)
    # No %-d / %-I: Windows strftime doesn't have them.
    hour = local.hour % 12 or 12
    return f"{local:%a} {local.day} {local:%b}, {hour}:{local:%M} {'am' if local.hour < 12 else 'pm'}"


def spend_since(artifacts: list[dict], since: datetime) -> float:
    """USD the office's role runs estimated since `since`, from the office-cost-<cents>c-... names."""
    cents = 0
    for a in artifacts:
        match, created = _COST.match(a.get("name", "")), a.get("created_at")
        if match and created and datetime.fromisoformat(created.replace("Z", "+00:00")) >= since:
            cents += int(match.group(1))
    return cents / 100


def parse_usage(data: dict) -> tuple[float | None, datetime | None]:
    """Weekly usage in percent and when the plan week resets, from the plan's usage reply.
    None for either one that isn't there."""
    week = data.get("seven_day") if isinstance(data, dict) else None
    value = week.get("utilization") if isinstance(week, dict) else None
    percent = float(value) if isinstance(value, (int, float)) else None
    resets = None
    if isinstance(week, dict) and isinstance(week.get("resets_at"), str):
        try:
            resets = datetime.fromisoformat(week["resets_at"].replace("Z", "+00:00"))
        except ValueError:
            resets = None
        if resets and resets.tzinfo is None:
            resets = None
    return percent, resets


def read_plan_usage(token: str) -> tuple[float | None, datetime | None, str]:
    """The plan's weekly percent, its reset time and a reason: "ok", or why it couldn't be read
    ("no token", "HTTP <code>", "unexpected reply", "network error"). The reason never holds the
    token, a header or the reply body."""
    if not token:
        return None, None, "no token"
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20", "User-Agent": "arvex-office"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            percent, resets = parse_usage(json.load(resp))
    except urllib.error.HTTPError as err:  # before OSError: it is a subclass
        return None, None, f"HTTP {err.code}"
    except OSError:
        return None, None, "network error"
    except ValueError:
        return None, None, "unexpected reply"
    if percent is None:
        return None, None, "unexpected reply"
    return percent, resets, "ok"


def week_end(now: datetime, plan_resets: datetime | None) -> datetime:
    """When this plan week resets: the plan's own time when known (to the hour, so jitter in the
    reply doesn't look like a new week), else Monday 10:00 Melbourne."""
    if plan_resets and plan_resets > now:
        return (plan_resets.astimezone(timezone.utc) + timedelta(minutes=30)).replace(minute=0, second=0,
                                                                                      microsecond=0)
    return week_start(now) + timedelta(days=7)


def forecast(readings: list[list], now: datetime, percent: float) -> datetime | None:
    """When 100% hits at the pace of the last few hours, or None if usage isn't rising.
    `readings` are [iso time, percent] pairs from one source this plan week, oldest first."""
    window = now - timedelta(hours=FORECAST_HOURS)
    past = [(datetime.fromisoformat(r[0]), r[1]) for r in readings if datetime.fromisoformat(r[0]) >= window]
    if not past:
        return None
    t0, p0 = past[0]
    hours = (now - t0).total_seconds() / 3600
    if hours < 0.5 or percent <= p0:
        return None
    per_hour = (percent - p0) / hours
    return now + timedelta(hours=(100 - percent) / per_hour)


def due_warnings(percent: float, sent: list[int]) -> list[int]:
    """Thresholds crossed this week that haven't been sent yet; only the highest is worth a message."""
    crossed = [t for t in THRESHOLDS if percent >= t and t not in sent]
    return crossed[-1:]


def warning_text(threshold: int, percent: float, source: str, eta: datetime | None, reset: datetime) -> str:
    if eta:
        when = (f"At this pace it reaches 100% around **{mel(eta)}** "
                f"({'before the week resets' if eta < reset else 'after the week resets, so it should last'}).")
    else:
        when = "Usage isn't rising right now."
    return (f"@arvex-arvian Claude Max weekly usage is at **{percent:.0f}%** (passed {threshold}%, {source}). "
            f"{when} The week resets **{mel(reset)}** Melbourne time.\n\n"
            "When it hits 100%, the office pauses and checks every 15 minutes until usage is back. "
            "To slow it down now, add the `office-small` label to any open issue.")
