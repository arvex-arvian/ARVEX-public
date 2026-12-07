"""Office health check: report lines as problems, their state from run to run, and the Ops health comment.

Moved from scripts/office_health.py (#1772), which re-exports the names other code uses."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office_health_pr import when  # noqa: E402
from office_health_ready import NO_LABEL  # noqa: E402
from office_health_rules import _STATE, MARKER, TICKET_AFTER  # noqa: E402

_FIX_NOTE = re.compile(r" \(fix: [^)]*\)$")


def pr_reasons(line: str) -> str:
    """The reasons part of a "- #N title: reasons (fix: ...)" line. Reasons never contain ": "."""
    return _FIX_NOTE.sub("", line).rsplit(": ", 1)[-1]


def signal_key(line: str) -> str:
    """The problem a report line is about, as a ticket title, or "" for lines that aren't one
    (a conflict or a change request is the fixers' normal work, not an office problem)."""
    if line.startswith("- #"):
        reasons = pr_reasons(line)  # never the title: anyone can set that on a public repo
        if NO_LABEL in reasons:
            return "approved PRs missing the ready-to-merge label"
        if "approved" in reasons:
            return "approved PRs not merging"
        return "PRs waiting for an approver verdict" if "no approver verdict" in reasons else ""
    if line.startswith("Timer late: "):
        return f"{line.split()[2]} timer not firing"
    if line.startswith("Failing: "):
        name = line[len("Failing: "):].split(" failed its last")[0]
        return "office runs failing often" if " of " in name and "office runs" in line else f"{name} keeps failing"
    if line.startswith("Release overdue: "):
        return "release overdue"
    if line.startswith("Idle: "):
        return "developer slots idle while tickets wait"
    if line.startswith("Plan usage unused"):
        return "plan usage unused while work waits"
    return ""


def track(old: dict, lines: list[str], now: datetime) -> tuple[dict, list[str]]:
    """Carry each problem's first-seen time and check count over from the last run. Problems
    that are gone are dropped. Returns the new state and the problems due a ticket. Pure."""
    seen = old.get("signals", {}) if isinstance(old.get("signals"), dict) else {}
    signals: dict[str, dict] = {}
    for key in dict.fromkeys(k for k in map(signal_key, lines) if k):
        prev = seen.get(key) if isinstance(seen.get(key), dict) else {}
        signals[key] = {"since": prev.get("since") or now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "checks": int(prev.get("checks", 0)) + 1}
        if prev.get("ticket"):
            signals[key]["ticket"] = prev["ticket"]
    due = [k for k, v in signals.items() if v["checks"] >= TICKET_AFTER and not v.get("ticket")]
    return {"signals": signals}, due


def ops_comment(lines: list[str], state: dict, fixes: list[str], now: datetime) -> str:
    """The body of the live "Ops health" comment."""
    signals = state.get("signals", {})
    out = [MARKER, "### Ops health", "",
           f"Updated {now:%Y-%m-%d %H:%M} UTC by the health check on every manager run. "
           "What each line means and how to fix it: `docs/office-runbook.md`.", ""]
    for line in lines:
        sig = signals.get(signal_key(line))
        if sig:
            since = when(sig["since"]) or now
            line += f" Since {since:%H:%M} UTC ({sig['checks']} checks)"
            line += f", ticket #{sig['ticket']}." if sig.get("ticket") else "."
        out.append(line if line.startswith("- ") else f"- {line}")
    out += ["", f"Fixes started this run: {', '.join(fixes) if fixes else 'none'}.", "",
            f"<!-- office-health-state {json.dumps(state, sort_keys=True)} -->"]
    return "\n".join(out)


def read_state(body: str) -> dict:
    # The last marker is the real one: report lines above it carry PR titles, which anyone can set.
    found = _STATE.findall(body or "")
    try:
        state = json.loads(found[-1]) if found else {}
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def evidence_line(line: str) -> str:
    """A report line for a ticket body, without the PR title: anyone can open a PR on a public
    repo, and roles read tickets as specs, so only the office's own words go in."""
    line = line.removeprefix("- ")
    if line.startswith("#") and ": " in line:
        return f"{line.split(' ', 1)[0]}: {pr_reasons(line)}"
    return line
