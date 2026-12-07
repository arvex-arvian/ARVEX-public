"""Office health check: finds what holds up the office and fixes what is safe to fix.

Run by .github/workflows/office-manager.yml on every manager run (every 15 minutes, and
after each office run), so a stuck PR is caught within minutes instead of when Dilshan
asks. A plain script, no AI, so it costs nothing. See docs/automation.md, "Health check".

    python scripts/office_health.py            # print the report and take the safe fixes
    python scripts/office_health.py --dry-run  # print the report only

It checks, each with fixed actions only:
- The PR pile (#448): why each open PR hasn't merged. Starts the approval gate when an
  approved head has no green gate, and the auto-merge when a PR is approved and green but open,
  read the way the mergers read it: gate, CI, ready-to-merge (#1555). Starts CI on one with none.
  Starts the review desk on a PR whose newest commit has had no verdict for 45 minutes (#624).
- Timers (#468): a scheduled office workflow whose newest run is older than 3 times its
  interval (GitHub's cron often skips). Starts it when it accepts a start from the office.
- Failing runs (#468): one workflow failing 3 runs in a row, or over 25% of runs failing.
- Idle capacity (#468): free developer slots while ready tickets wait, or plan usage left
  unused while work waits, from the plan the manager wrote just before (OFFICE_PLAN_FILE).
  Developers held back by the merge-first cap while tickets wait is idle too, not idle on
  purpose (#624): it starts the fix rounds and the conflict fixer, which free the cap.

- Releases (#991): the weekly release has been due for over 9 hours (scripts/release_due.py's rule, #2298:
  from Monday 10am Melbourne, or the first clean nightly run after it), and nothing is moving it: no healthy
  release PR and no Release run going. A red nightly or a week with no merges never makes a release late.
  Says why (a stuck release PR, a failed Release run, or no run at all), so a stalled release
  becomes a ticket instead of waiting for Dilshan to ask.

The report is kept in one "Ops health" comment on the Office ops issue, edited in place
(#469). A problem still there after 3 checks in a row becomes one "Bug: Office health: ..."
ticket, so a problem the fixes above can't clear always reaches someone who can.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# The logic moved to office_health_<part>.py in #1772; the names other code imports are re-exported here.
# report(), read_open_prs() and release_check() stay here, so patches of `gh`, `ops_issue` or `file_ticket` reach them.
# ops_issue, file_ticket, last_run, recent_reviews and claude_successes call office_health_reads.gh: a test of
# main() must patch `gh` there too (`import office_health_reads`), or those readers run the real `gh`.
from office_health_pr import PrState, pile_report, pr_state, verdict_on, when  # noqa: E402, F401
from office_health_reads import claude_successes, file_ticket, gh, last_run, ops_issue, read_plan, recent_reviews  # noqa: E402, F401
from office_health_rules import FIX_WORKFLOWS, MARKER, RELEASE_BRANCH, REVIEW_RETRY_AFTER, REVIEW_WORKFLOW, TIMERS  # noqa: E402, F401
from office_health_runs import TIMER_GROUPS, failing_runs, late_timers, newest_claude_success, off_workflows  # noqa: E402, F401
from office_health_state import evidence_line, ops_comment, read_state, signal_key, track  # noqa: E402, F401
from office_health_work import idle_capacity, looping_tickets, release_overdue, reviews_to_start, unblock_workflows  # noqa: E402, F401
from release_due import NIGHTLY_EVENT, NIGHTLY_RUNS, NIGHTLY_WORKFLOW, due_at  # noqa: E402  (office-release.yml's rule)


def release_check(repo: str, states: list[PrState], prs: list[dict], now: datetime) -> list[str]:
    """Read what release_overdue needs from GitHub. Any read that fails skips the check this run."""
    try:
        latest = json.loads(gh("release", "list", "-R", repo, "--limit", "1", "--exclude-drafts",
                               "--json", "tagName,publishedAt") or "[]")
        if not latest:
            return []
        tag, published = latest[0]["tagName"], when(latest[0].get("publishedAt"))
        if published is None:
            raise ValueError(f"no publish time for {tag}")
        ahead = int(gh("api", f"repos/{repo}/compare/{tag}...main", "--jq", ".total_commits").strip())
        nightly = json.loads(gh("run", "list", "-R", repo, "--workflow", NIGHTLY_WORKFLOW, "--event", NIGHTLY_EVENT,
                                "--limit", str(NIGHTLY_RUNS), "--json", "status,conclusion,event,headSha,updatedAt")
                             or "[]")
        if not isinstance(nightly, list):
            raise ValueError("gh run list did not return a list")
        # A scheduled run tests main, which is never rewritten, so its commit is in main's line.
        due = due_at(now, tag, published, ahead, nightly)
        runs = json.loads(gh("run", "list", "-R", repo, "--workflow", "release.yml", "--limit", "1",
                             "--json", "status,conclusion,url") or "[]")
    except (subprocess.CalledProcessError, ValueError, KeyError) as err:
        print(f"Could not check the releases: {err}", file=sys.stderr)
        return []
    owner = repo.split("/")[0].lower()  # a fork's release/* PR is not the release PR
    numbers = {pr["number"] for pr in prs if str(pr.get("headRefName", "")).startswith(RELEASE_BRANCH)
               and str((pr.get("headRepositoryOwner") or {}).get("login", "")).lower() == owner}
    release_pr = next((s for s in states if s.number in numbers), None)
    return release_overdue(tag, published, due, release_pr, runs[0] if runs else None, now)


# gh fetches each PR's first 100 comments; a longer thread may show "no verdict".
PR_FIELDS = ("number,title,isDraft,labels,headRefName,headRepositoryOwner,headRefOid,mergeable,createdAt,updatedAt,"
             "commits,comments,statusCheckRollup")


def read_open_prs(repo: str) -> list[dict]:
    """Every open PR with the fields above. One big query can time out on GitHub's side once a few
    PRs have long review threads, so on a failure it falls back to a light list and one PR at a time."""
    try:
        return json.loads(gh("pr", "list", "-R", repo, "--state", "open", "--limit", "100", "--json", PR_FIELDS)
                          or "[]")
    except (subprocess.CalledProcessError, ValueError) as err:
        detail = getattr(err, "stderr", "") or ""
        print(f"The PR list query failed ({detail.strip() or err}); reading the PRs one at a time.", file=sys.stderr)
    numbers = json.loads(gh("pr", "list", "-R", repo, "--state", "open", "--limit", "100", "--json", "number")
                         or "[]")
    return [json.loads(gh("pr", "view", str(n["number"]), "-R", repo, "--json", PR_FIELDS)) for n in numbers]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the report, change nothing")
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    now = datetime.now(timezone.utc)
    try:
        prs = read_open_prs(repo)
    except (subprocess.CalledProcessError, ValueError) as err:
        detail = getattr(err, "stderr", "") or ""
        print(f"Could not read the open PRs, so no health check this run: {err} {detail.strip()}", file=sys.stderr)
        return 0
    states = [pr_state(pr, now) for pr in prs]
    lines = pile_report(states)
    wanted = [FIX_WORKFLOWS[fix] for fix in sorted({fix for s in states for fix in s.fixes}) if fix in FIX_WORKFLOWS]
    timers, timer_lines = late_timers({wf: last_run(repo, wf) for wf in TIMERS}, now)
    since = (now - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        runs = json.loads(gh("run", "list", "-R", repo, "--created", f">={since}", "--limit", "300", "--json",
                             "databaseId,workflowName,status,conclusion,url") or "[]")
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the recent runs: {err}", file=sys.stderr)
        runs = []
    lines += timer_lines + failing_runs(runs)
    plan = read_plan(os.environ.get("OFFICE_PLAN_FILE", ""))
    lines += idle_capacity(plan, sum(1 for s in states if s.reasons)) + looping_tickets(plan)
    lines += release_check(repo, states, prs, now)
    wanted += [wf for wf in timers + unblock_workflows(lines) if wf not in wanted]
    reviews = (reviews_to_start(states, recent_reviews(repo, now - REVIEW_RETRY_AFTER), plan,
                                claude_successes(repo, now - REVIEW_RETRY_AFTER))
               if any("review" in s.fixes for s in states) else [])
    for wf in wanted:
        lines.append(f"{'Would start' if args.dry_run else 'Starting'} {wf}.")
    for number in reviews:
        lines.append(f"{'Would start' if args.dry_run else 'Starting'} the review desk on #{number}.")
    print("\n".join(lines))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Office health\n\n" + "\n".join(lines) + "\n")
    if args.dry_run:
        return 0
    failed = 0
    for wf in wanted:  # each workflow covers every open PR, so one start is enough
        try:
            gh("workflow", "run", wf, "-R", repo)
        except subprocess.CalledProcessError as err:
            failed += 1
            print(f"Could not start {wf}: {err.stderr.strip()}", file=sys.stderr)
    for number in reviews:
        try:
            gh("workflow", "run", REVIEW_WORKFLOW, "-R", repo, "-f", f"pr_number={number}")
        except subprocess.CalledProcessError as err:
            failed += 1
            print(f"Could not start the review desk on #{number}: {err.stderr.strip()}", file=sys.stderr)
    try:
        report(repo, lines, wanted + [f"review desk on #{n}" for n in reviews], now)
    except (subprocess.CalledProcessError, ValueError) as err:
        failed += 1
        print(f"Could not update the Ops health comment: {err}", file=sys.stderr)
    return 1 if failed else 0


def report(repo: str, lines: list[str], fixes: list[str], now: datetime) -> None:
    """Update the live Ops health comment, and file a ticket for each problem that won't clear."""
    number, comment_id, body = ops_issue(repo)
    if not number:
        print("No open Office ops issue yet (the COO opens it), so no Ops health comment.")
        return
    state, due = track(read_state(body), [line for line in lines if not line.startswith(("Starting", "Would"))], now)
    for key in due:
        try:
            state["signals"][key]["ticket"] = file_ticket(repo, key, lines)
        except (subprocess.CalledProcessError, ValueError) as err:
            print(f"Could not file a ticket for {key!r}, trying again next run: {err}", file=sys.stderr)
            continue
        print(f"Filed or found ticket #{state['signals'][key]['ticket']} for: {key}")
    # If the comment can't be saved after a ticket was filed, the next run finds that ticket by
    # search before filing; search can lag a little, so a rare duplicate is possible.
    text = ops_comment([line for line in lines if not line.startswith(("Starting", "Would"))], state, fixes, now)
    if comment_id:
        gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{comment_id}", "-f", f"body={text}", "--silent")
    else:
        gh("issue", "comment", str(number), "-R", repo, "--body", text)


if __name__ == "__main__":
    sys.exit(main())
