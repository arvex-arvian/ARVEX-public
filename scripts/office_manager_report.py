"""The office manager's report: the growth hand-over, the lines it prints and the files it writes. Moved out of
scripts/office_manager.py (#1772). `om` is the office_manager module, handed on to the actions."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from types import ModuleType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_manager_act  # noqa: E402  (what the run changes on the tickets)
from office.eligibility import CLOSED_PR_LIMIT, is_bug, open_pr_links  # noqa: E402
from office.growth import growth_handover, growth_slots  # noqa: E402
from office.model import IN_PROGRESS, Plan, Ticket  # noqa: E402
from office.release import Release  # noqa: E402
from office.runs import stranded_note  # noqa: E402
from office.slots import assign_developers, idle_line, slots_text  # noqa: E402


def report(om: ModuleType, plan: Plan, *, repo: str, owner: str, dry_run: bool, issues: list[Ticket],
           prs: list[dict], dev_prs: set[int], done: list[Ticket], orphans: list[Release], lifted: list[Ticket],
           built: list[Ticket], merged_closes: set[int], bot_milestones: set[str], now: datetime, slots: int,
           runs_today: int, daily_cap: int, merged_24h: int, max_merged_24h: int, spent_5h: float,
           spent_week: float, budget_5h: float, budget_week: float, closed_cap_hit: bool, cooldown: timedelta,
           usage_note: str, stranded: dict[int, tuple[str, set[str]]], person_lifted: datetime | None, small_note: str,
           build_ideas: bool, build_role_tickets: bool, build_role_bugs: bool) -> int:
    """Print the plan, write the step summary and plan file, then act on it unless this is a dry run."""
    if usage_note:
        plan.notes.append(usage_note)
    if stranded:
        plan.notes.append(stranded_note(stranded))
    if person_lifted:
        plan.notes.append(f"A person lifted a pause at {person_lifted:%Y-%m-%d %H:%M %Z}: "
                          "runs that failed before it don't count as a usage limit.")
    # Out of work: ask the product manager and designers for more (the ideas run
    # skips itself if it ran in the last few hours).
    want_ideas = build_ideas and plan.ready == 0 and plan.free_slots > 0
    if small_note:
        plan.notes.append(small_note)
    if want_ideas:
        plan.notes.append("Out of ready tickets: asking the product manager and designers for new ideas.")
    env = os.environ.get
    # Growth hand-over (#1197). A role run uses Claude, so it waits while the office is paused (quiet hours,
    # budget, office-paused, failures). A done ticket that still waits for its hand-over stays open until it gets it.
    handover, handover_waits = growth_handover(built, merged_closes, bot_milestones,
                                               growth_slots(env("OFFICE_GROWTH_SLOTS")), now)
    if plan.paused:
        handover, handover_waits = [], [t for t, _ in handover] + handover_waits

    pr_linked = open_pr_links(prs)
    busy = sum(1 for t in issues if IN_PROGRESS in t.labels and t.number not in pr_linked
               and t not in plan.stuck)
    lines = [f"Slots: {busy} building of {slots_text(slots)}, {plan.free_slots} free (tickets in review hold none). "
             f"Office runs today: {runs_today}/{daily_cap or 'no cap'}. "
             f"Merged in 24 hours: {merged_24h}/{max_merged_24h or 'no cap, own server'} (platform safety).",
             f"Claude spend (estimate): ${spent_5h:.2f} in 5 hours (budget ${budget_5h:g}), "
             f"${spent_week:.2f} in 7 days (budget ${budget_week:g}). 0 means no budget."]
    lines += [f"Growth hand-over: #{t.number} {t.title}{' (closed)' if t.closed_at else ''} -> role: {role}"
              for t, role in handover]
    lines += [f"Growth hand-over waits{' (paused)' if plan.paused else ''}: #{t.number} {t.title}"
              for t in handover_waits]
    held_open = {t.number for t in handover_waits}
    lines += [f"Done, closing: #{t.number} {t.title} (its PR is merged)" for t in done if t.number not in held_open]
    lines += [f"Released: #{r.ticket.number} {r.ticket.title} ({r.reason})" for r in orphans]
    lines += [f"Looping: #{t.number} {t.title} was released twice with no new PR; it stays in review."
              for t in plan.looping]
    lines += [f"Usage pause over, lifting office-paused on #{t.number}" for t in lifted]
    lines += [f"Stuck, slot freed: #{t.number} {t.title}" for t in plan.stuck]
    stuck_numbers = {t.number for t in plan.stuck}
    working = [t for t in issues if IN_PROGRESS in t.labels and t.number not in stuck_numbers]
    names = assign_developers(plan.start, working)
    lines += [f"Start: #{t.number} {t.title} (area: {t.area}), developer {names[t.number]}"
              f"{' [bug]' if is_bug(t) else ''}"
              f"{' [retry]' if t.number in plan.retry else ''}" for t in plan.start]
    lines += plan.notes
    if closed_cap_hit:
        lines.append(f"Read only the newest {CLOSED_PR_LIMIT} closed PRs: a ticket whose PR closed before those "
                     "is not released.")
    idle = idle_line(plan.free_slots, len(plan.start), plan.ready, slots)
    if idle:
        lines.append(idle)
    print("\n".join(lines))
    summary = env("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Office manager\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
    # The health check (scripts/office_health.py) reads this to tell idle on purpose from idle by mistake.
    plan_file = env("OFFICE_PLAN_FILE")
    if plan_file:
        with open(plan_file, "w", encoding="utf-8") as fh:
            json.dump({"free_slots": plan.free_slots, "ready": plan.ready, "started": len(plan.start),
                       "paused": plan.paused, "merge_first": plan.merge_first,
                       "open_prs": len(prs), "dev_prs": len(dev_prs), "spent_5h": spent_5h, "budget_5h": budget_5h,
                       "looping": [{"number": t.number, "title": t.title} for t in plan.looping]}, fh)
    if dry_run:
        return 0
    return office_manager_act.act(
        om, plan, repo=repo, owner=owner, issues=issues, handover=handover, held_open=held_open, done=done,
        orphans=orphans, lifted=lifted, cooldown=cooldown, names=names, want_ideas=want_ideas,
        build_ideas=build_ideas, build_role_tickets=build_role_tickets, build_role_bugs=build_role_bugs)
