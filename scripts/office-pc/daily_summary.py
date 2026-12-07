"""Daily summary (#1594): the 10am and 5pm self-check, so Dilshan reads the office's state instead of asking for it.

Seven lines, one each for usage against the week plan, slots, the queue, merges, red guards, tickets without a
milestone and last night's full test run (daily_summary_nightly.py), from files the office already writes on this PC
(PATHS; which key of each is in the runbook, docs/office-runbook.d/036-office-daily-summary.md). Nothing calls Gitea or
Claude. Each line is OK, or says what the office did about it or which ticket covers it, or says "needs Dilshan". A
missing, unreadable or old file makes its line "unknown", and the block still prints. Only numbers, guard names and
ticket numbers go out. A red guard counts as covered only when its own ticket is open (daily_summary_guards.py).

    python daily_summary.py          # prints the block
    python daily_summary.py --push   # sends it by notify.py; high priority only when a line says "needs Dilshan"
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import time
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import daily_summary_guards  # noqa: E402 - sits next to this file
import daily_summary_nightly  # noqa: E402 - sits next to this file
import queue_empty  # noqa: E402 - sits next to this file

WWW = pathlib.Path(r"C:\gitea\www\office")
PATHS = {"usage": WWW / "hq-extra.json", "lead": HERE / "delivery_lead_state.json",
         "starve": HERE / "starve_guard_state.json", "history": WWW / "history.json", "guards": WWW / "guards.json",
         "milestones": HERE / "milestone_guard_state.json", "nightly": HERE / "nightly_result.json"}
USAGE_FRESH = 24 * 3600  # usage_scope.py's rule: an older check means the plan is off
ROUND_FRESH = 25 * 60  # the Delivery Lead runs every 10 minutes; the guard page calls 25 minutes stale
HISTORY_FRESH = 3600  # HQ's refresh rewrites history.json every 10 minutes
LOW = 5  # starve_guard.LOW: fewer tickets than this can start
OK, DONE, DILSHAN, UNKNOWN = "ok", "done", "dilshan", "unknown"
MARK = {OK: "✅", DONE: "🔧", DILSHAN: "❗", UNKNOWN: "❔"}
NEEDS = "needs Dilshan"
PLAN = {"normal": (OK, "on plan."),
        "boost": (DONE, "under the line, so the manager starts extra developer slots (#1169)."),
        "no-ideas": (DONE, "over the line, so ideas and research wait (#1169)."),
        "essential": (DONE, "well over the line, so only essential work runs (#1169).")}


def _read(path: pathlib.Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _fresh(at, now: float, most: float) -> bool:
    return (t := _num(at)) is not None and 0 <= now - t <= most


def usage_line(hq: dict | None, now: float) -> tuple[str, str]:
    rules = ((hq or {}).get("usage") or {}).get("rules") or {}
    actual, line, mode = _num(rules.get("actual")), _num(rules.get("line")), rules.get("mode")
    try:
        at = datetime.fromisoformat(str(rules.get("checked_at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        at = None
    if mode == "off" and _fresh(at, now, USAGE_FRESH):  # usage_plan.OFF: no usable figure, so the plan rules rest
        return UNKNOWN, "Usage against the week plan: plan check off, no usable usage figure."
    if mode not in PLAN or actual is None or line is None or not _fresh(at, now, USAGE_FRESH):
        return UNKNOWN, "Usage against the week plan: unknown."
    state, says = PLAN[mode]
    return state, f"Usage {actual:g}% against the line {line:g}%: {says}"


def ready_count(starve: dict | None, now: float) -> int | None:
    ready = (starve or {}).get("ready")
    if not isinstance(ready, dict):
        return None
    n = _num(ready.get("n"))
    return int(n) if n is not None and _fresh(ready.get("at"), now, ROUND_FRESH) else None


def slots_line(lead: dict | None, ready: int | None, now: float) -> tuple[str, str]:
    seen = ((lead or {}).get("fresh_rounds") or {}).get("now") or {}
    slots, free, waiting = _num(seen.get("slots")), _num(seen.get("free")), _num(seen.get("waiting"))
    if slots is None or free is None or not _fresh(seen.get("at"), now, ROUND_FRESH):
        return UNKNOWN, "Slots: unknown."
    text = f"Slots: {max(int(slots - free), 0)} busy of {int(slots)}"
    if seen.get("paused") and seen["paused"] != "round budget":
        return OK, f"{text}, the office is paused on purpose."
    if free > 0 and waiting == 0 and ready:
        return DONE, f"{text}, {int(free)} idle with {ready} tickets ready: the starve guard watches it (#2277)."
    return OK, f"{text}."


def queue_line(ready: int | None, topup: dict | None, now: float) -> tuple[str, str]:
    if ready is None:
        return UNKNOWN, "Queue: unknown."
    if ready >= LOW:
        return OK, f"Queue: {ready} tickets ready."
    if queue_empty.topup_says_empty(topup, now):
        return DILSHAN, f"Queue: {ready} tickets ready and the top-up has nothing safe to add: {NEEDS} to pick work."
    return DONE, f"Queue: {ready} tickets ready: the hourly top-up adds more (#1725)."


def merges_line(history: dict | None, mtime: float | None, now: float) -> tuple[str, str]:
    merged = ((history or {}).get("events") or {}).get("pr_merged")
    if not isinstance(merged, dict) or not _fresh(mtime, now, HISTORY_FRESH):
        return UNKNOWN, "Merges: unknown."
    n = 0
    for at in merged.values():
        try:
            n += 0 <= now - datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp() <= 86400
        except ValueError:
            continue
    if n:
        return OK, f"Merges: {n} in the last 24 h."
    return DONE, "Merges: 0 in the last 24 h: stuck merges are #1562."


def guards_line(page: dict | None, lead: dict | None, now: float) -> tuple[str, str]:
    """Each red row needs its own ticket, read from red_tickets' state in the Delivery Lead's file (#1594 review)."""
    if not _fresh((page or {}).get("epoch"), now, ROUND_FRESH):
        return UNKNOWN, "Guards: unknown."
    return daily_summary_guards.guards_line(page, lead, now)


def milestone_line(st: dict | None, now: float) -> tuple[str, str]:
    try:
        import milestone_guard  # sits next to this file, with its milestone_rules.py
    except ImportError:
        return UNKNOWN, "Tickets without milestone: unknown."
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    line = milestone_guard.summary_line(st, today)
    line = line[0].upper() + line[1:]
    if (st or {}).get("date") != today:
        return UNKNOWN, f"{line}."
    if (st or {}).get("unclassified"):
        return DILSHAN, f"{line}: {NEEDS}."
    return OK, f"{line}."


def build(now: float | None = None, paths: dict | None = None, topup: dict | None = None) -> list[tuple[str, str]]:
    """(state, text) for each line. A line that fails in any way is "unknown": the summary always has seven lines."""
    now = time.time() if now is None else now
    p = {**PATHS, **(paths or {})}
    def ready() -> int | None:  # read inside each line's try, so an odd starve file can't stop the block
        return ready_count(_read(p["starve"]), now)

    parts = [("Usage against the week plan", lambda: usage_line(_read(p["usage"]), now)),
             ("Slots", lambda: slots_line(_read(p["lead"]), ready(), now)),
             ("Queue", lambda: queue_line(ready(), queue_empty.topup_state() if topup is None else topup, now)),
             ("Merges", lambda: merges_line(_read(p["history"]), p["history"].stat().st_mtime, now)),
             ("Guards", lambda: guards_line(_read(p["guards"]), _read(p["lead"]), now)),
             ("Tickets without milestone", lambda: milestone_line(_read(p["milestones"]), now)),
             (daily_summary_nightly.LABEL, lambda: daily_summary_nightly.nightly_line(_read(p["nightly"]), now))]
    out = []
    for label, part in parts:
        try:
            out.append(part())
        except Exception:  # noqa: BLE001 - one odd file must not stop the summary
            out.append((UNKNOWN, f"{label}: unknown."))
    return out


def render(lines: list[tuple[str, str]]) -> str:
    return "\n".join(f"{MARK[state]} {text}" for state, text in lines)


def push(lines: list[tuple[str, str]], run=subprocess.run) -> None:
    """Sends the block by notify.py. High priority only when a line needs Dilshan."""
    high = any(state == DILSHAN for state, _ in lines)
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "summary.txt"
        body.write_text(render(lines), encoding="utf-8")
        title = "ARVEX office: needs you" if high else "ARVEX office summary"
        run([sys.executable, str(HERE / "notify.py"), "--title", title, *(["--high"] if high else []),
             "--file", str(body)], check=True, timeout=60)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    lines = build()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # the marks print on a Windows console too
    print(render(lines))
    if "--push" in argv:
        try:
            push(lines)
        except (OSError, subprocess.SubprocessError) as err:
            print(f"push failed: {type(err).__name__}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
