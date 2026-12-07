"""Weekly clash report (#1641): on Mondays the Delivery Lead logs the clash hotspots and the files near 200 lines.

Run from lead_guards.after_merge each round; it does real work once per ISO week, on the first Monday round that
can read git. scripts/clash_hotspots.py does the counting: it is loaded from next to this file (copy it into
C:\\gitea\\office-tools too) or from the repo's scripts/ folder. Never from the Delivery Lead's clone: that clone
only fetches, so its working tree stays at the commit it was cloned at.

It only reports: two lines in the Delivery Lead log ("Top clash files this week: ..." and the 170+ list), kept in
state["clash_report"] for the digest and the health page. No tickets, no pushes. Paths and counts only.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def load_hotspots():
    """scripts/clash_hotspots.py, from the first place that has it."""
    for folder in (HERE, HERE.parent):
        path = folder / "clash_hotspots.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("clash_hotspots", path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    raise ImportError("clash_hotspots.py is not next to clash_week.py: copy it into office-tools")


def week_of(today: dt.date) -> str:
    year, week, _ = today.isocalendar()
    return f"{year}-W{week:02d}"


def today() -> dt.date:
    return dt.date.today()


def check(git, files_of, log, state: dict, prs: list[dict], day: dt.date | None = None, out_of_time=lambda: False,
          hotspots=None) -> list[str] | None:
    """The report lines when it ran this round, else None. A failed read raises, and the next round tries again.
    A round past its budget (#1653), also part way through the open PRs, leaves the work to the next Monday round."""
    day = day or today()
    week = week_of(day)
    if day.weekday() != 0 or state.get("clash_week") == week:
        return None
    files = {}
    for p in [None] + prs:
        if out_of_time():
            log("clash report waits for the next round: this one is over its time")
            return None
        if p is not None:
            files[p["number"]] = files_of(p["number"])
    hotspots = hotspots or load_hotspots()
    found = hotspots.read(git, files)
    lines = hotspots.report_lines(found)
    for line in lines:
        log(line)
    state["clash_week"], state["clash_report"] = week, lines
    return lines
