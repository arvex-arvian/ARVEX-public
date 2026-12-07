"""Usage watch: warn Dilshan at 70% and 90% of the Claude Max week, with a forecast of 100%.

Plain script, no AI, so it costs nothing. Runs hourly from .github/workflows/office-usage-watch.yml.

Where the weekly figure comes from, best first:
1. The plan's own usage (the same numbers as /usage in Claude Code), read with the office's
   CLAUDE_CODE_OAUTH_TOKEN. It counts everything on the plan, Dilshan's own sessions too.
2. Otherwise an estimate, labelled "office runs only, not your real usage": the office's cost
   records (office-cost-* artifacts) since the plan week began (Monday 10:00 Melbourne), against
   OFFICE_PLAN_WEEK_USD, a guess of what a full Max week costs at API prices. The estimate never
   warns; the status comment says when the real figure has been unreadable for over a day.

State (readings and which warnings went out this week) lives in one comment on the Office ops
issue, edited in place. Each warning is a new comment that mentions Dilshan, so GitHub notifies
his phone, plus an ntfy push when the NTFY_TOPIC secret is set. Times are Melbourne time.

The week, plan reading and forecast are in scripts/usage_watch_week.py, the state comment in
scripts/usage_watch_state.py and the week-plan check in scripts/usage_watch_rules.py (moved there in #1773); this
file re-exports them.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request  # noqa: F401  (tests stub urlopen through usage_watch.urllib)
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "office-pc"))
import office_push  # noqa: E402  (the shared office push: Click header and sent log, #2306)
from usage_watch_rules import (  # noqa: E402, F401  (re-exported: moved, #1773)
    RULES_FRESH_HOURS,
    WEEK_MISMATCH_HOURS,
    evaluate_rules,
    manual_reading,
    pacer_anchor,
    real_figure,
    rules_due,
    slot_key,
)
from usage_watch_state import (  # noqa: E402, F401
    _STATE,
    MARKER,
    PLAN_FRESH_HOURS,
    current_week_end,
    plan_recent,
    state_of,
    status_body,
    step,
)
from usage_watch_week import (  # noqa: E402, F401
    _COST,
    FORECAST_HOURS,
    MELBOURNE,
    THRESHOLDS,
    USAGE_URL,
    due_warnings,
    forecast,
    mel,
    parse_usage,
    read_plan_usage,
    spend_since,
    warning_text,
    week_end,
    week_start,
)

OPS_LABEL = "office-ops"
BOTS = office_bots.logins()
ESTIMATE_NAME = "office runs only, not your real usage"
# Dilshan's own readings (his /usage screenshots), the second source for the week-plan rules (#1169).
READINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "dilshans-requests", "usage",
                        "readings.json")
PACER = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "dilshans-requests", "usage",
                     "pacer.json")  # the usage pacer's anchor (#2289): the boost follows the pacer's line


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def ntfy(topic: str, text: str, title: str = "ARVEX usage") -> bool:
    """Push `text` to the ntfy topic. False when no topic is set or the push failed."""
    if not topic:
        return False
    try:
        office_push.send(topic, title, text, "usage_watch")  # opens the office thread when tapped (#2306)
    except OSError as err:
        print(f"ntfy failed: {err}", file=sys.stderr)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print, post nothing")
    args = parser.parse_args()
    env = os.environ.get
    repo, now = env("GITHUB_REPOSITORY", ""), datetime.now(timezone.utc)

    percent, plan_resets, reason = read_plan_usage(env("CLAUDE_CODE_OAUTH_TOKEN", ""))
    source, label = "plan", "plan figure"
    if percent is None:
        pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/actions/artifacts?per_page=100") or "[]")
        artifacts = [a for page in pages for a in page.get("artifacts", [])]
        plan_week = float(env("OFFICE_PLAN_WEEK_USD") or 2500)
        spent = spend_since(artifacts, week_start(now))
        percent, source = 100 * spent / plan_week, "estimate"
        label = f"{ESTIMATE_NAME}: ${spent:.0f} of ~${plan_week:g}"
        print(f"Plan usage not readable ({reason}), using the estimate: {ESTIMATE_NAME}")

    number = office_bots.ops_issue_number(gh, repo, OPS_LABEL)
    if not number:
        print("No open Office ops issue, so nothing is posted.")
    comment_id, body = None, ""
    if number:
        pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/issues/{number}/comments?per_page=100")
                           or "[]")
        mine = [c for page in pages for c in page
                if (c.get("user") or {}).get("login") in BOTS and (c.get("body") or "").startswith(MARKER)]
        if mine:
            comment_id, body = mine[-1]["id"], mine[-1]["body"]

    state = state_of(body)
    last_rules = state.get("plan_rules")
    reset = current_week_end(state, now, plan_resets)
    plan_figure = (percent, plan_resets) if source == "plan" else None
    if rules_due(state, now):
        last_rules = evaluate_rules(state, now, plan_figure, manual_reading(READINGS, now),
                                    env("OFFICE_USAGE_RULES", "off").strip().lower() == "on",
                                    pacer_anchor(PACER, now))
        print(f"Week plan check {last_rules['slot']}: actual {last_rules['actual']} vs line {last_rules['line']}, "
              f"mode {last_rules['mode']} ({last_rules['reason']})")
    state, warn, eta = step(state, now, percent, source, reset)
    if last_rules is not None:
        state["plan_rules"] = last_rules
    state["plan_error"] = reason if source == "estimate" else None
    print(f"Max week {percent:.1f}% ({label}); forecast {mel(eta) if eta else 'not rising'}; warn {warn or 'none'}")
    if args.dry_run or not number:
        return 0
    # Save the state before warning: if saving failed after a warning went out, the same
    # @-mention would repeat every hour. A failed warning after a save is lost instead (rare).
    new_body = status_body(state, percent, label, eta, now, reset)
    if comment_id:
        gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{comment_id}", "-f", f"body={new_body}")
    else:
        gh("issue", "comment", str(number), "-R", repo, "--body", new_body)
    for threshold in warn:
        text = warning_text(threshold, percent, label, eta, reset)
        gh("issue", "comment", str(number), "-R", repo, "--body", text)
        ntfy(env("NTFY_TOPIC", ""), text.replace("@arvex-arvian ", "").replace("**", "").split("\n\n")[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
