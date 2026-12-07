"""The insights file and the dated channel report of the YouTube analytics (#848), split out of `analytics.py`
(#1767). The `insights.json` shape is described in `analytics.py`. `from arvex.youtube.analytics import X` still
works for every name here."""

from __future__ import annotations

import html
import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .analytics_numbers import rank_shorts, week_range
from .analytics_types import Bar, DayStats, ShortStats, Snapshot

# ---- files ----

def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_insights(shorts: list[ShortStats], path: Path, today: date, channel_id: str = "") -> None:
    start, end = week_range(today)
    best, worst = rank_shorts(shorts)

    def rows(items: list[ShortStats]) -> list[dict]:
        return [{"video_id": s.video_id, "title": s.title, "views": s.views,
                 "avg_view_seconds": round(s.avg_view_seconds, 1),
                 "avg_view_percent": round(s.avg_view_percent, 1)} for s in items]

    data = {"version": 1, "generated": today.isoformat(), "channel_id": channel_id,
            "period": {"start": start.isoformat(), "end": end.isoformat()},
            "best": rows(best), "worst": rows(worst)}
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))


@dataclass(frozen=True)
class Insights:
    generated: date
    channel_id: str  # "" in files written before #1118
    best: list[ShortStats]
    worst: list[ShortStats]


def _short_from_row(row: object) -> ShortStats:
    if not isinstance(row, dict):
        raise TypeError("row")
    return ShortStats(str(row.get("video_id") or ""), str(row.get("title") or ""), int(row.get("views") or 0),
                      float(row.get("avg_view_seconds") or 0.0), float(row.get("avg_view_percent") or 0.0))


def read_insights(path: Path) -> Insights | None:
    """The insights file, or None when it is missing, unreadable or not in the expected shape. Local only."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Insights(date.fromisoformat(str(data["generated"])), str(data.get("channel_id") or ""),
                        [_short_from_row(r) for r in data.get("best") or []],
                        [_short_from_row(r) for r in data.get("worst") or []])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _pct(bar: Bar) -> str:
    return f"{bar.pct:.1f}%"


def _shorts_rows(items: list[ShortStats]) -> str:
    if not items:
        return "<p>No Shorts yet.</p>"
    body = "".join(f"<tr><td>{html.escape(s.title)}</td><td>{s.views:,}</td><td>{s.avg_view_seconds:.0f} s</td></tr>"
                   for s in items)
    return f"<table><tr><th>Short</th><th>Views</th><th>Average view</th></tr>{body}</table>"


def _chart(days: list[DayStats]) -> str:
    """Views per day as inline SVG bars: no script, no CDN."""
    top = max((d.views for d in days), default=0) or 1
    parts = []
    for i, d in enumerate(days):
        h = round(120 * d.views / top)
        x = 10 + i * 50
        parts.append(f'<rect x="{x}" y="{130 - h}" width="36" height="{h}" fill="#2a7de1"/>'
                     f'<text x="{x + 18}" y="{125 - h}" font-size="10" text-anchor="middle">{d.views:,}</text>'
                     f'<text x="{x + 18}" y="146" font-size="10" text-anchor="middle">{d.day:%d %b}</text>')
    return f'<svg width="370" height="155" role="img" aria-label="Views per day">{"".join(parts)}</svg>'


def _progress_bar(label: str, bar: Bar) -> str:
    return (f"<p>{html.escape(label)}: {bar.value:,} of {bar.target:,} ({_pct(bar)})</p>"
            f'<div style="background:#ddd;width:370px"><div style="background:#2a7de1;height:14px;'
            f'width:{bar.pct:.1f}%"></div></div>')


def write_report(snap: Snapshot, folder: Path) -> Path:
    """Write the dated HTML and Markdown report into `folder`; returns the HTML path."""
    s, p = snap.summary, snap.progress
    best, worst = rank_shorts(snap.shorts)
    stem = f"{snap.today.isoformat()}-channel-report"
    page = (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>YouTube report {snap.today.isoformat()}</title>\n"
        "<style>body{font-family:sans-serif;max-width:640px;margin:2em auto}td,th{padding:2px 10px;text-align:left}"
        "</style></head><body>\n"
        f"<h1>YouTube channel report, {snap.today.isoformat()}</h1>\n"
        f"<p>{s.start.isoformat()} to {s.end.isoformat()}. The last two days may still be filling in.</p>\n"
        f"<h2>Last 7 days</h2>\n<p>{s.views:,} views, {s.minutes_watched:,.0f} minutes watched, "
        f"average view {s.avg_view_seconds:.0f} seconds, {s.subs_net:+d} subscribers.</p>\n"
        f"{_chart(snap.days)}\n<h2>Partner Program progress</h2>\n"
        f"{_progress_bar('Subscribers', p.subscribers)}\n"
        f"{_progress_bar('Shorts views in 90 days (the YouTube count may differ)', p.shorts_views)}\n"
        f"<h2>Best Shorts this week</h2>\n{_shorts_rows(best)}\n"
        f"<h2>Weakest Shorts this week</h2>\n{_shorts_rows(worst)}\n</body></html>\n")
    lines = [f"# YouTube channel report, {snap.today.isoformat()}", "",
             f"Period: {s.start.isoformat()} to {s.end.isoformat()} (the last two days may still be filling in).", "",
             f"- Views: {s.views:,}", f"- Minutes watched: {s.minutes_watched:,.0f}",
             f"- Average view: {s.avg_view_seconds:.0f} seconds", f"- Net subscribers: {s.subs_net:+d}", "",
             "## Partner Program progress", "",
             f"- Subscribers: {p.subscribers.value:,} of {p.subscribers.target:,} ({_pct(p.subscribers)})",
             f"- Shorts views in 90 days: {p.shorts_views.value:,} of {p.shorts_views.target:,} "
             f"({_pct(p.shorts_views)}; the YouTube count may differ)", "", "## Views per day", ""]
    lines += [f"- {d.day.isoformat()}: {d.views:,}" for d in snap.days]
    for title, items in (("Best Shorts this week", best), ("Weakest Shorts this week", worst)):
        lines += ["", f"## {title}", ""]
        lines += [f"- `{_md_title(t.title)}`: {t.views:,} views, {t.avg_view_seconds:.0f} s average" for t in items] \
            or ["No Shorts yet."]
    _atomic_write(folder / f"{stem}.md", "\n".join(lines) + "\n")
    _atomic_write(folder / f"{stem}.html", page)
    return folder / f"{stem}.html"


def _md_title(title: str) -> str:
    """Keep a video title inert in Markdown: it sits in backticks and cannot contain one or a line break."""
    return " ".join(title.replace("`", "'").split())
