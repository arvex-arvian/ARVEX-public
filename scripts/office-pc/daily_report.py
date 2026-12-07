"""Short office report (#2374): at 10am and 5pm Melbourne, what the office did and what went wrong, in 10 lines.

Dilshan found the COO's daily report too long to read. This one is MEASURED numbers only, in a fixed window: the 10am
report covers 17:00 yesterday to 10:00, the 5pm report 10:00 to 17:00 (window()). The lines, in order:

1. the window and **tickets ready to build** (the key number; daily_summary.ready_count),
2. PRs merged and 3. tickets created in the window (history.json, daily_report_counts.py),
4. PRs sent back and parked now, and 5. main-red breaks in the window, fixed or not (one Gitea GET each,
   daily_report_gitea.py),
6. usage against the week plan (daily_summary.usage_line),
7-9. up to 3 issues: repeats of an earlier incident with why their guard missed (daily_report_repeats.py), then main
   still red, then red guards that need Dilshan (daily_summary_guards.py); "Issues: none." when there are none,
10. one link to the full reports.

A missing, stale or unreadable source makes its line "unknown" and the report still goes out. Only numbers, ticket
and PR numbers, check names and guard names go out: no titles, paths or log text. Each run saves the lines (without
the link) to daily_report_last.json for the "office report" voice command. No Claude.

    python daily_report.py                    # prints the report and saves it
    python daily_report.py --push             # also sends it by notify.py; a failed push exits 1
    python daily_report.py --incidents DIR    # where the incident files are (default: INCIDENTS)
"""
from __future__ import annotations

import datetime as dt
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import daily_report_counts  # noqa: E402 - sits next to this file
import daily_report_gitea  # noqa: E402
import daily_report_repeats  # noqa: E402
import daily_summary as ds  # noqa: E402
import state_file  # noqa: E402
from clash_days import MELBOURNE  # noqa: E402 - None: the office PC's own clock is Melbourne time

LAST = HERE / "daily_report_last.json"
INCIDENTS = pathlib.Path(r"C:\gitea\work\ARVEX\docs\office-runbook.d\incidents")  # a checkout of main on DILSHAN
LINK = "https://dilshan.example-tailnet.ts.net:8443/arvex/ARVEX/src/branch/main/dilshans-requests/daily-reports"
MAX_ISSUES = 3
GITEA_TIMEOUT = 5  # seconds for each Gitea GET


def window(now: float) -> tuple[float, float, str]:
    """(start, end, label): the last 10:00-17:00 or 17:00-10:00 that ended at or before `now`, Melbourne time."""
    t = dt.datetime.fromtimestamp(now, MELBOURNE)
    ten, five = t.replace(hour=10, minute=0, second=0, microsecond=0), t.replace(hour=17, minute=0, second=0,
                                                                                 microsecond=0)
    day = dt.timedelta(days=1)
    if t >= five:
        start, end = ten, five
    elif t >= ten:
        start, end = five - day, ten
    else:
        start, end = ten - day, five - day  # wall-clock days, so a daylight-saving change keeps 10:00 and 17:00
    return start.timestamp(), end.timestamp(), f"{start:%H:%M} to {end:%H:%M}"


def _days(start: float, end: float) -> tuple[dt.date, dt.date]:
    return dt.datetime.fromtimestamp(start, MELBOURNE).date(), dt.datetime.fromtimestamp(end, MELBOURNE).date()


def _safe(part, fallback):
    try:
        return part()
    except Exception:  # noqa: BLE001 - one odd source must not stop the report
        return fallback


def _count(label: str, n: int | None) -> str:
    return f"{label}: {'unknown' if n is None else n}."


def build(now: float | None = None, paths: dict | None = None, call=None,
          incidents: pathlib.Path = INCIDENTS) -> tuple[str, list[str]]:
    """(window label, report lines without the link). `call` is the Gitea GET; None makes its two lines unknown."""
    now = time.time() if now is None else now
    p = {**ds.PATHS, **(paths or {})}
    start, end, label = window(now)

    def history(key: str) -> int | None:
        return daily_report_counts.in_window(ds._read(p["history"]), p["history"].stat().st_mtime, key, start, end,
                                             now)

    ready = _safe(lambda: ds.ready_count(ds._read(p["starve"]), now), None)
    ready_text = "unknown tickets" if ready is None else f"{ready} ticket{'' if ready == 1 else 's'}"
    sent, (red, still) = "PRs sent back or parked now: unknown.", ("Main red: unknown.", [])
    if call is not None:
        sent = _safe(lambda: daily_report_gitea.sent_back_line(call), sent)
        red, still = _safe(lambda: daily_report_gitea.main_red_lines(call, start, end), (red, still))
    lines = [f"{label}: {ready_text} ready to build.",
             _count("PRs merged", _safe(lambda: history("pr_merged"), None)),
             _count("Tickets created", _safe(lambda: history("ticket_opened"), None)),
             sent,
             red,
             _safe(lambda: ds.usage_line(ds._read(p["usage"]), now)[1], "Usage against the week plan: unknown.")]
    repeats = _safe(lambda: daily_report_repeats.repeats(incidents, *_days(start, end)), None)
    issues = (["Repeats: unknown."] if repeats is None else repeats) + still
    guards = _safe(lambda: ds.guards_line(ds._read(p["guards"]), ds._read(p["lead"]), now), (ds.UNKNOWN, ""))
    if guards[0] == ds.DILSHAN:
        issues.append(guards[1])
    if len(issues) > MAX_ISSUES:
        issues = issues[:MAX_ISSUES - 1] + [f"{len(issues) - MAX_ISSUES + 1} more issues: see the full report."]
    return label, lines + ([f"Issue: {i}" for i in issues] or ["Issues: none."])


def render(lines: list[str]) -> str:
    return "\n".join([*lines, f"Full report: {LINK}"])


def save(label: str, lines: list[str], now: float, path: pathlib.Path = LAST) -> bool:
    return state_file.save(path, {"at": now, "window": label, "lines": lines})


def push(text: str, run=subprocess.run) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "report.txt"
        body.write_text(text, encoding="utf-8")
        run([sys.executable, str(HERE / "notify.py"), "--title", "ARVEX office report", "--file", str(body)],
            check=True, timeout=60)


def gitea_call():
    """The shared Gitea client with a short timeout, or None when it can't load (no token file)."""
    try:
        from import_bundles import call
    except Exception:  # noqa: BLE001 - no token on this PC: the two Gitea lines say unknown
        return None
    return lambda method, path: call(method, path, timeout=GITEA_TIMEOUT)


def main(argv: list[str] | None = None, now: float | None = None, call=None, run=subprocess.run,
         last: pathlib.Path = LAST) -> int:
    argv = sys.argv[1:] if argv is None else argv
    incidents = pathlib.Path(argv[argv.index("--incidents") + 1]) if "--incidents" in argv[:-1] else INCIDENTS
    now = time.time() if now is None else now
    label, lines = build(now, call=call or gitea_call(), incidents=incidents)
    save(label, lines, now, last)
    text = render(lines)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if "--push" in argv:
        try:
            push(text, run)
        except (OSError, subprocess.SubprocessError) as err:
            print(f"push failed: {type(err).__name__}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
