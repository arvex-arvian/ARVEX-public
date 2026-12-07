"""Platform-safety limits: keep the office at a calm, human pace so the code host never sees it as abuse.

Dilshan approved these on 28 Oct 2026, after GitHub suspended the account (probably for too much
automation). On a code host we don't own (github.com, gitlab.com, ...) they stay on even when every other
office cap is off ("no limits"): the other caps can be 0 (off), these can only be lowered, never turned off.

On our own server (Gitea on Dilshan's PC) nobody can suspend us, so Dilshan chose full speed there (28 Oct):
with OFFICE_HOST_SELF_HOSTED=1 every pace cap and the speed alarm are off. It must be set on purpose; when it
is missing or unclear the office stays calm. Usage is still watched (scripts/usage_watch.py warns at 70% and
90% of the Claude plan), and a mirror push from our server to an outside host goes at the calm pace.

    python scripts/platform_safety.py limit merged_per_day   # print one limit, for a workflow
    python scripts/platform_safety.py alarm                  # the speed alarm (hourly, no AI)
    python scripts/platform_safety.py alarm --dry-run

The limits and the alarm's decision are plain functions with no code-host calls, so the same numbers
work on GitLab; only read_counts() and the label/comment calls in main() speak GitHub (gh).

The speed alarm counts what the office itself did in the last hour and day. When a count is over its
threshold it adds `office-paused` and `speed-alarm` to the Office ops issue and posts ONE alert (plus an
ntfy push when NTFY_TOPIC is set). The manager never lifts a pause while `speed-alarm` is on: Dilshan
looks first and removes both labels.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "office-pc"))
import office_push  # noqa: E402  (the shared office push: Click header and sent log, #2306)
from speed_alarm import (  # noqa: E402, F401  (the speed alarm's pure part, re-exported)
    ALARM,
    ALARM_GAP,
    BOTS,
    MARKER,
    alarm_reasons,
    alert_text,
    alerted_lately,
    parse_time,
    within,
)

# The ceilings. Each can be lowered with a repo variable of the same name in capitals, never raised.
LIMITS = {
    "merged_per_day": 45,  # merged PRs in any rolling 24 hours; the manager starts no new builds above it
    "open_prs": 12,  # open PRs at once (the merge-first total cap can't be 0 or above this)
    "new_tickets_per_day": 30,  # tickets the ideas run files in any rolling 24 hours
}
OPS_LABEL = "office-ops"
PAUSED = "office-paused"
SPEED_ALARM = "speed-alarm"


def self_hosted(env: dict | None = None) -> bool:
    """True only when OFFICE_HOST_SELF_HOSTED says so plainly: our own server, so no pace caps.
    Never on github.com (GITHUB_SERVER_URL), so a wrongly set variable there can't lift the caps."""
    env = env if env is not None else os.environ
    if env.get("GITHUB_SERVER_URL", "").strip().rstrip("/").lower() == "https://github.com":
        return False
    return env.get("OFFICE_HOST_SELF_HOSTED", "").strip().lower() in {"1", "true", "yes", "on"}


def limit(name: str, env: dict | None = None) -> int:
    """One ceiling, lowered by the matching variable (for example MERGED_PER_DAY=30) but never above LIMITS.
    0 means no cap, which happens only on our own server (OFFICE_HOST_SELF_HOSTED=1)."""
    if self_hosted(env):
        return 0
    ceiling = LIMITS[name]
    raw = (env if env is not None else os.environ).get(name.upper(), "")
    try:
        wanted = int(raw)
    except ValueError:
        return ceiling
    return ceiling if wanted <= 0 else min(wanted, ceiling)


def capped(setting: int, ceiling: int) -> int:
    """An office cap with the safety ceiling applied: 0 (off) or anything higher becomes the ceiling.
    A ceiling of 0 (our own server) leaves the office's own setting as it is."""
    if ceiling <= 0:
        return setting
    return ceiling if setting <= 0 else min(setting, ceiling)


def mirror_batches(branches: list[str], per_batch: int = 10) -> list[list[str]]:
    """A mirror push from our server to an outside host, split into calm batches (one batch an hour)."""
    return [branches[i:i + per_batch] for i in range(0, len(branches), max(per_batch, 1))]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, timeout=120).stdout


def read_counts(repo: str, now: datetime) -> dict[str, int]:
    """The office's own activity, from GitHub. Only bot-made items count, not Dilshan's or strangers'."""
    day = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    prs = json.loads(gh("pr", "list", "-R", repo, "--state", "all", "--author", "app/github-actions",
                        "--search", f"created:>={day}", "--limit", "1000", "--json", "createdAt") or "[]")
    issues = json.loads(gh("issue", "list", "-R", repo, "--state", "all", "--author", "app/github-actions",
                           "--search", f"created:>={day}", "--limit", "1000", "--json", "createdAt") or "[]")
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/issues/comments?since={day}&per_page=100")
                       or "[]")
    since = now - timedelta(days=1)
    comments = [c for page in pages for c in page
                if (c.get("user") or {}).get("login") in BOTS and parse_time(c["created_at"]) >= since]
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/actions/artifacts?per_page=100") or "[]")
    role_runs = [a for page in pages for a in page.get("artifacts", [])
                 if a.get("name", "").startswith("office-cost-") and parse_time(a["created_at"]) >= since]
    return {
        "prs_per_hour": within([parse_time(p["createdAt"]) for p in prs], now, 1),
        "issues_per_day": len(issues),
        "comments_per_day": len(comments),
        "role_runs_per_day": len(role_runs),
    }


def ntfy(topic: str, text: str) -> None:
    if not topic:
        return
    try:  # opens the office thread when tapped, and is logged (#2306)
        office_push.send(topic, "ARVEX speed alarm", text, "platform_safety", timeout=10)
    except OSError as err:
        print(f"ntfy push failed: {type(err).__name__}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("limit").add_argument("name", choices=sorted(LIMITS))
    sub.add_parser("alarm").add_argument("--dry-run", action="store_true", help="print, change nothing")
    args = parser.parse_args(argv)
    if args.mode == "limit":
        print(limit(args.name))
        return 0

    if self_hosted():
        print("Our own server (OFFICE_HOST_SELF_HOSTED=1): no speed alarm, the office runs at full speed.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = office_bots.owner(repo)
    try:
        counts = read_counts(repo, datetime.now(timezone.utc))
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        # Only the error type: gh's message or a response body doesn't belong in a phone push.
        text = f"ARVEX speed alarm could not count the office's activity ({type(err).__name__}); the pace is unchecked."
        print(f"Warning: {text}")
        if not args.dry_run:
            ntfy(os.environ.get("NTFY_TOPIC", ""), text)
        return 1
    reasons = alarm_reasons(counts)
    print(", ".join(f"{k}={v}" for k, v in counts.items()))
    if not reasons:
        print("Pace is within the platform-safety limits.")
        return 0
    print("Over the limits: " + "; ".join(reasons))
    found = json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--label", OPS_LABEL, "--limit", "1",
                          "--json", "number,labels") or "[]")
    if not found:
        print("No open Office ops issue to pause on.")
        return 1
    number, labels = found[0]["number"], {lb["name"] for lb in found[0].get("labels") or []}
    if SPEED_ALARM in labels:
        print("The speed alarm is already on; no second alert.")
        return 0
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/issues/{number}/comments?per_page=100")
                       or "[]")
    if alerted_lately([c for page in pages for c in page], datetime.now(timezone.utc)):
        print("A speed alarm went out in the last 24 hours; not pausing again yet.")
        return 0
    if args.dry_run:
        print(alert_text(reasons, owner))
        return 0
    gh("label", "create", SPEED_ALARM, "-R", repo, "--color", "b60205", "--force",
       "--description", "The speed alarm paused the office; Dilshan removes it after a look")
    gh("issue", "edit", str(number), "-R", repo, "--add-label", PAUSED, "--add-label", SPEED_ALARM)
    gh("issue", "comment", str(number), "-R", repo, "--body", alert_text(reasons, owner))
    ntfy(os.environ.get("NTFY_TOPIC", ""), "ARVEX office paused by the speed alarm: " + "; ".join(reasons))
    return 0


if __name__ == "__main__":
    sys.exit(main())
