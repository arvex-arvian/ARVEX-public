"""The office manager's run: read the tickets, PRs and runs, make the plan and report it. Moved out of
scripts/office_manager.py (#1772). `om` is the office_manager module, so tests that patch its `gh`, its
`datetime` or its issue readers still reach this code."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import timedelta, timezone
from types import ModuleType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)
import office_manager_report  # noqa: E402  (the run's report, and what it changes on the tickets)
import usage_plan  # noqa: E402  (the week usage plan's modes)
import usage_scope  # noqa: E402  (what the recorded mode allows)
from office.clash_wait import waits_with_files  # noqa: E402
from office.eligibility import CLOSED_PR_LIMIT, finished, linked_issues, open_pr_links  # noqa: E402
from office.model import (  # noqa: E402
    BOT_AUTHORS,
    DEV_PR_LABELS,
    EARNING,
    GROWTH_RECENT,
    IN_REVIEW,
    OFFICE_KINDS,
    PAUSED,
    QUEUE,
    QUIET_OFF,
    Ticket,
    ticket_from_gh,
)
from office.plan import make_plan  # noqa: E402
from office.queue import pause_expired, queue_counts, queued_by, usage_pause  # noqa: E402
from office.quiet import quiet_hours  # noqa: E402
from office.release import Release, stale_reviews  # noqa: E402
from office.runs import (  # noqa: E402
    breaker_tripped,
    breaker_window,
    last_failure,
    read_runs,
    runner_labels,
    runs_after,
    stranded_runs,
    waiting_limit,
    waiting_runs,
)
from office.slots import allowed_milestones, overflow_starts, small_mode, usage_slots  # noqa: E402


def run(om: ModuleType, repo: str, owner: str, dry_run: bool, slots: int, max_open: int, max_open_prs: int,
        max_total_prs: int, max_merged_24h: int) -> int:
    """The main run of `python scripts/office_manager.py`, after the slots and platform-safety ceilings are read."""
    env = os.environ.get
    max_waiting_runs = waiting_limit(env("OFFICE_MAX_WAITING_RUNS"))
    daily_cap = int(env("OFFICE_DAILY_CAP") or 40)
    cooldown = timedelta(hours=float(env("OFFICE_PAUSE_HOURS") or 5))
    budget_5h = float(env("OFFICE_BUDGET_5H_USD") or 0)
    budget_week = float(env("OFFICE_BUDGET_WEEK_USD") or 0)
    stop_at = float(env("OFFICE_BUDGET_STOP") or 0.85)
    quiet = env("OFFICE_QUIET_HOURS") or ""
    build_ideas = (env("OFFICE_BUILD_IDEAS") or "true").lower() == "true"
    build_role_tickets = (env("OFFICE_BUILD_ROLE_TICKETS") or "false").lower() == "true"
    # Role-filed "Bug: " tickets are built by the bug-fix engineer without office-queue (same checks as ideas).
    build_role_bugs = (env("OFFICE_BUILD_ROLE_BUGS") or "true").lower() == "true"
    try:
        bug_slots = max(int(env("OFFICE_BUG_SLOTS") or 2), 0)
    except ValueError:  # a typo in the repo variable must not stop every ticket start
        bug_slots = 2
    # One list (#1593): the bot's office-queue label counts in the milestones the office may build. Empty: the
    # manager looks at every milestone, and the bot may queue nothing.
    bot_milestones = set(allowed_milestones(env("OFFICE_MILESTONES")))
    milestones = bot_milestones or None
    queue_bot = (env("OFFICE_QUEUE_BOT") or "arvex-bot").strip()
    now = om.datetime.now(timezone.utc)
    # The week usage plan (#1169): the mode the usage watch recorded at its last 10am or 9pm check.
    usage_mode = usage_scope.mode_of(usage_scope.read_state(repo), now)
    build_ideas = build_ideas and usage_scope.scope_allows("ideas", usage_mode)

    fields = "number,title,body,author,labels,milestone,updatedAt,createdAt"
    issues = [ticket_from_gh(i) for i in om.gh_json("issue", "list", "-R", repo, "--state", "open",
                                                    "--limit", "1000", "--json", fields)]
    for t in issues:
        if QUEUE in t.labels and t.author != owner:
            t.queued_by_owner = queue_counts(queued_by(om.issue_events(repo, t.number)), owner, t.milestone,
                                             bot=queue_bot, bot_milestones=bot_milestones)
        elif ((build_ideas or build_role_tickets or build_role_bugs) and t.labels & OFFICE_KINDS.keys()
              and t.author in BOT_AUTHORS):
            t.commenters = om.issue_commenters(repo, t.number)
            t.touched = om.issue_touched(repo, t.number)
    prs = om.gh_json("pr", "list", "-R", repo, "--state", "open", "--limit", "200", "--json",
                     "number,body,labels,headRefName")
    # PRs an office developer has to work on before they can merge; the rest wait only for reviewers or
    # the merge. A PR on another branch (a Claude session's, Dilshan's) is fixed by its owner, not the office.
    dev_prs = {p["number"] for p in prs if (p.get("headRefName") or "").startswith("office/")
               and {lb["name"] for lb in p.get("labels") or []} & DEV_PR_LABELS}
    merged = om.gh_json("pr", "list", "-R", repo, "--state", "merged", "--limit", "100", "--json", "body")
    # Searched by merge time, so an old PR merged today still counts toward the platform-safety limit.
    # No cap (our own server): no search, the count stays 0.
    merged_24h = 0
    if max_merged_24h:
        day_ago = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        merged_24h = len(om.gh_json("pr", "list", "-R", repo, "--state", "merged", "--search", f"merged:>={day_ago}",
                                    "--limit", "1000", "--json", "number") or [])
    merged_closes = linked_issues([p["body"] for p in merged])
    done = finished(issues, [p["body"] for p in merged])
    built = list(issues)  # every open ticket, the done ones too, for the growth hand-over
    if bot_milestones:
        # Earning tickets a merged PR closed in the last 14 days get their hand-over too (labelled, not reopened).
        # A failed read only skips them this run.
        try:
            since = (now - GROWTH_RECENT).strftime("%Y-%m-%dT%H:%M:%SZ")
            recent_prs = om.gh_json("pr", "list", "-R", repo, "--state", "merged", "--search", f"merged:>={since}",
                                    "--limit", "1000", "--json", "body") or []
            merged_closes |= linked_issues([p["body"] for p in recent_prs])
            built += [ticket_from_gh(i) for i in om.gh_json(
                "issue", "list", "-R", repo, "--state", "closed", "--label", EARNING, "--limit", "300",
                "--json", "number,title,body,author,labels,milestone,closedAt") or []]
        except (subprocess.CalledProcessError, ValueError) as err:
            print(f"Could not read the recently closed Earning tickets: {err}", file=sys.stderr)
    issues = [t for t in issues if t not in done]
    # A ticket in review with no open PR for over an hour goes back to ready (#1578, #2274). A failed read skips it.
    orphans: list[Release] = []
    looping: list[Ticket] = []
    closed_cap_hit = False
    try:
        closed_prs = om.gh_json("pr", "list", "-R", repo, "--state", "closed", "--limit", str(CLOSED_PR_LIMIT),
                                "--json", "number,body,headRefName,createdAt,closedAt,mergedAt") or []
        closed_cap_hit = len(closed_prs) >= CLOSED_PR_LIMIT
        orphans, looping = stale_reviews(issues, open_prs=prs, closed_prs=closed_prs, now=now,
                                         events_of=lambda number: om.issue_events(repo, number))
    except (subprocess.CalledProcessError, ValueError) as err:
        print(f"Could not read the closed PRs: {err}", file=sys.stderr)
    for r in orphans:
        r.ticket.labels.discard(IN_REVIEW)  # ready now, so this run can start it
    runs = om.gh_json("run", "list", "-R", repo, "--workflow", "office.yml", "--limit", "200",
                      "--json", "databaseId,displayTitle,status,conclusion,createdAt,updatedAt")
    running, runs_today, recent_results = read_runs(runs, now.strftime("%Y-%m-%d"))
    stranded = stranded_runs(runs, runner_labels(env("OFFICE_RUNNER_LABELS"), office_bots.self_hosted()),
                             lambda run_id: om.run_jobs(repo, run_id))

    # The COO pauses the office when it sees usage or rate limits. Usage resets on its own,
    # so lift the COO's pause after the cooldown. Any other pause stays until a person lifts it.
    lifted: list[Ticket] = []
    for t in issues:
        if usage_pause(t):
            if pause_expired(om.issue_events(repo, t.number), owner=owner, now=now, cooldown=cooldown):
                lifted.append(t)
                t.labels.discard(PAUSED)

    # Runs that failed before a person lifted a pause say nothing about Claude usage (#1383: runs stopped during
    # #1366 kept the one-ticket check going long after it), so the circuit breaker only looks at the runs after it.
    failed_at = last_failure(runs)
    person_lifted = None
    if breaker_tripped(recent_results):
        person_lifted = om.last_person_lift(repo, issues, owner, breaker_window(runs))
    if person_lifted:
        after_lift = runs_after(runs, person_lifted)
        recent_results = read_runs(after_lift, now.strftime("%Y-%m-%d"))[2]
        failed_at = last_failure(after_lift)

    slots, bug_slots, small_note = small_mode(issues, slots, bug_slots)
    base_slots = slots
    slots, usage_note = usage_slots(slots, usage_mode)
    over_budget, spent_5h, spent_week = om.read_budget(repo, now, budget_5h, budget_week, stop_at)
    # Dilshan's work hours: his Claude plan is for his job then. Checked here on every
    # run, not by a cron, so the office stops and picks up again on time by itself.
    overrides = [t.created_at for t in issues if QUIET_OFF in t.labels and t.author == owner and t.created_at]
    over_budget = quiet_hours(quiet, now, overrides) or over_budget
    # No two jobs on the same files at once (#1934): the open PRs' files, read alone so a failure only skips them.
    try:
        pr_files = om.gh_json("pr", "list", "-R", repo, "--state", "open", "--limit", "200", "--json", "number,files")
    except (subprocess.CalledProcessError, ValueError) as err:
        pr_files = None
        print(f"Could not read the open PRs' files, so no file check this round: {err}", file=sys.stderr)
    waits = waits_with_files(pr_files, issues, prs)

    plan = make_plan(
        issues, owner=owner, open_prs={p["number"] for p in prs}, pr_linked=open_pr_links(prs),
        running=running, slots=slots, max_open=max_open, runs_today=runs_today, daily_cap=daily_cap,
        milestones=milestones, now=now, recent_results=recent_results,
        last_failure_at=failed_at, probe=bool(lifted), cooldown=cooldown,
        over_budget=over_budget, build_ideas=build_ideas, build_role_tickets=build_role_tickets,
        max_open_prs=max_open_prs, build_role_bugs=build_role_bugs, bug_slots=bug_slots,
        dev_prs=dev_prs, max_total_prs=max_total_prs, merged_24h=merged_24h, max_merged_24h=max_merged_24h,
        waiting_for_runner=waiting_runs(runs, stranded), max_waiting_runs=max_waiting_runs,
        essential_only=usage_mode == usage_plan.ESSENTIAL, waits=waits, looping={t.number for t in looping},
    )
    plan.overflow = overflow_starts(plan.start, plan.building, base_slots, usage_mode)
    plan.looping = looping
    return office_manager_report.report(
        om, plan, repo=repo, owner=owner, dry_run=dry_run, issues=issues, prs=prs, dev_prs=dev_prs, done=done,
        orphans=orphans, lifted=lifted, built=built, merged_closes=merged_closes, bot_milestones=bot_milestones,
        now=now, slots=slots, runs_today=runs_today, daily_cap=daily_cap, merged_24h=merged_24h,
        max_merged_24h=max_merged_24h, spent_5h=spent_5h, spent_week=spent_week, budget_5h=budget_5h,
        budget_week=budget_week, closed_cap_hit=closed_cap_hit, cooldown=cooldown, usage_note=usage_note,
        stranded=stranded, person_lifted=person_lifted, small_note=small_note, build_ideas=build_ideas,
        build_role_tickets=build_role_tickets, build_role_bugs=build_role_bugs)
