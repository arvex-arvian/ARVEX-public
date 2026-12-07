"""Main red watch (#2278): a red check on main or on 3 open PRs sends one ntfy push and files a high-priority ticket.

A plain script, no AI, so it costs nothing. Runs from .github/workflows/office-main-red.yml after every CI or
Security run and every 10 minutes:

    python scripts/main_red_watch.py plan plan.json             # read-only: what to file, comment or close
    python scripts/main_red_watch.py apply plan.json            # file, comment, close and push
    python scripts/main_red_watch.py apply plan.json --dry-run  # only print

A check is red when Security's newest finished push run on main failed, or when its newest finished run failed on 3
or more open PRs within 24 hours. A push to main starts no CI run (#2372): CI on main is its scheduled full run every
12 hours, whose red nightly_guard.py files, so here it only closes a ticket when green. Each red check gets one
"Bug: main is red: <check>" ticket with the failing line and the run link, and one push (the check and the ticket
link only). Later red runs add at most one "still red" comment. When the check passes on main the ticket gets a
closing comment and is closed. The rules are in scripts/main_red_watch_rules.py.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main_red_watch_rules as rules  # noqa: E402
import office_bots  # noqa: E402  (who the office and its owner are, on GitHub and on Gitea)
import usage_watch  # noqa: E402  (the ntfy push)

# The check's name -> its file: gh and Gitea's stand-in both take the file, which needs no workflow lookup.
WORKFLOWS = {"CI": "ci.yml", "Security": "security.yml"}
MAIN_EVENT = {"CI": "schedule", "Security": "push"}  # the run on main that says how main is (#2372)
LABELS = ("bug", "priority: high")
RUN_FIELDS = "databaseId,status,conclusion,event,headBranch,headSha,createdAt,url"
PR_RUN_LIMIT = 300


def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, input=stdin,
                          timeout=120).stdout


def with_jobs(repo: str, run: dict) -> dict:
    jobs = json.loads(gh("run", "view", str(run["databaseId"]), "--repo", repo, "--json", "jobs"))["jobs"]
    return {**run, "jobs": jobs}


def newest_on_main(repo: str, workflow: str) -> dict | None:
    """The workflow's newest finished run on main that says how main itself is, with its jobs. Security: a push run,
    since its weekly and by-hand runs scan every branch with Gitleaks. CI: a scheduled full run, since a push to main
    starts no CI run (#2372); only its greens count (rules.GREENS_ONLY), as nightly_guard.py files its reds."""
    runs = json.loads(gh("run", "list", "--repo", repo, "--workflow", WORKFLOWS[workflow], "--branch", "main",
                         "--limit", "20", "--json", RUN_FIELDS) or "[]")
    runs = [r for r in runs if r.get("event") == MAIN_EVENT[workflow] and rules.finished(r)]
    newest = max(runs, key=lambda r: r.get("createdAt", ""), default=None)
    return with_jobs(repo, newest) if newest else None


def failing_on_prs(repo: str, workflow: str, heads: dict[str, int], now: datetime) -> list[dict]:
    """Each open PR's newest finished run of the workflow in the last 24 hours, when it failed, with its jobs.
    heads: each open PR's branch and head commit -> its number (Gitea may leave a PR run's branch empty)."""
    since = (now - rules.PR_WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = json.loads(gh("run", "list", "--repo", repo, "--workflow", WORKFLOWS[workflow], "--created", f">={since}",
                         "--limit", str(PR_RUN_LIMIT), "--json", RUN_FIELDS) or "[]")
    if len(runs) >= PR_RUN_LIMIT:
        print(f"{workflow}: read only the newest {PR_RUN_LIMIT} runs, so older PR runs in 24 h are not counted.")
    newest: dict[int, dict] = {}
    for run in runs:
        pr = heads.get(run.get("headBranch") or "") or heads.get(run.get("headSha") or "")
        if pr is None or not rules.finished(run) or not rules.in_window(run.get("createdAt", ""), now):
            continue
        if pr not in newest or run.get("createdAt", "") > newest[pr].get("createdAt", ""):
            newest[pr] = run
    print(f"{workflow}: {len(newest)} open PR(s) with a finished run in 24 h, from {len(runs)} run(s) read.")
    return [{**with_jobs(repo, run), "pr": pr} for pr, run in sorted(newest.items())
            if run.get("conclusion") in rules.RED]


def open_tickets(repo: str) -> list[dict]:
    """The watch's open tickets, filed by the office's bot or the owner: on a public repo anyone can open an issue,
    so a look-alike title from someone else is never taken as the watch's own. Only their comments are kept, so
    no one else can post the still-red mark and silence the watch."""
    trusted = office_bots.logins() | {office_bots.owner(repo)}
    found: dict[int, dict] = {}
    for author in ("app/github-actions", office_bots.owner(repo)):
        for issue in json.loads(gh("issue", "list", "--repo", repo, "--state", "open", "--search",
                                   'in:title "main is red"', "--author", author, "--limit", "100",
                                   "--json", "number,title,url,body,comments") or "[]"):
            if issue.get("title", "").startswith(rules.TITLE):
                comments = [c for c in issue.get("comments") or [] if (c.get("author") or {}).get("login") in trusted]
                found.setdefault(issue["number"], {**issue, "comments": comments})
    return [found[n] for n in sorted(found)]


def failed_log(repo: str, run: dict, check: str) -> str:
    """The check's first failing line. A log that can't be read still files the ticket, as 'unknown'."""
    try:
        log = gh("run", "view", str(run["databaseId"]), "--repo", repo, "--log-failed")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as err:
        print(f"Could not read the failed log of run {run.get('databaseId')}: {type(err).__name__}", file=sys.stderr)
        log = None
    return rules.failing_line(log, check)


def make_plan(repo: str, now: datetime) -> list[dict]:
    prs = json.loads(gh("pr", "list", "--repo", repo, "--state", "open", "--limit", "200",
                        "--json", "number,headRefName,headRefOid") or "[]")
    heads = {ref: p["number"] for p in prs if p.get("headRefName") != "main"
             for ref in (p.get("headRefName"), p.get("headRefOid")) if ref}
    main = {w: newest_on_main(repo, w) for w in WORKFLOWS}
    failing = {w: failing_on_prs(repo, w, heads, now) for w in WORKFLOWS}
    return rules.plan(main, failing, open_tickets(repo), lambda run, check: failed_log(repo, run, check))


def apply(repo: str, actions: list[dict], topic: str, dry_run: bool) -> None:
    for act in actions:
        if dry_run:
            print(f"Dry run: would {act['do']} {act.get('title') or '#' + str(act.get('number'))}:\n{act['body']}\n")
            continue
        if act["do"] == "create":
            url = gh("issue", "create", "--repo", repo, "--title", act["title"], "--body-file", "-",
                     *(arg for label in LABELS for arg in ("--label", label)), stdin=act["body"]).strip()
            print(f"Filed {url}")
            # Only the check's name and the ticket link: no log text, so nothing secret can reach the phone.
            sent = usage_watch.ntfy(topic, f"Main is red: {act['check']}\n{url}", title="ARVEX main is red")
            print("Push sent." if sent else "No push sent (no NTFY_TOPIC, or the push failed).")
        elif act["do"] == "comment":
            gh("issue", "comment", str(act["number"]), "--repo", repo, "--body-file", "-", stdin=act["body"])
            print(f"Still red: commented on #{act['number']}")
        elif act["do"] == "close":
            gh("issue", "comment", str(act["number"]), "--repo", repo, "--body-file", "-", stdin=act["body"])
            gh("issue", "close", str(act["number"]), "--repo", repo)
            print(f"Green again: closed #{act['number']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan", help="read the runs and tickets, write what to do").add_argument("out", type=Path)
    act = sub.add_parser("apply", help="file, comment, close and push from a plan")
    act.add_argument("plan", type=Path)
    act.add_argument("--dry-run", action="store_true", help="print, file and push nothing")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if args.command == "plan":
        actions = make_plan(repo, datetime.now(timezone.utc))
        args.out.write_text(json.dumps(actions, indent=1), encoding="utf-8")
        print(f"{len(actions)} action(s): " + (", ".join(a["do"] for a in actions) or "all checks as before"))
        if os.environ.get("GITHUB_OUTPUT"):  # the filing job starts only when there is something to do
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                out.write(f"actions={len(actions)}\n")
        return 0
    apply(repo, json.loads(args.plan.read_text(encoding="utf-8")), os.environ.get("NTFY_TOPIC", ""), args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
