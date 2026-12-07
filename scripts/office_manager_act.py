"""What the office manager's run changes on the tickets: hand-overs, closes, releases, lifted pauses, stuck tickets,
the Opus mark and the starts. Moved out of scripts/office_manager.py (#1772). `om` is the office_manager module, so
tests that patch its `gh` or `lock_office_ticket` still reach this code."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import timedelta
from types import ModuleType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office.eligibility import wants_opus  # noqa: E402
from office.model import (  # noqa: E402
    DEV_PREFIX,
    FABLE_OVERFLOW,
    FAILED,
    IN_PROGRESS,
    IN_REVIEW,
    KIT_BUILT,
    OPUS,
    OPUS_SWEEP,
    PAUSED,
    RETRIED,
    Plan,
    Ticket,
)
from office.release import Release  # noqa: E402


def act(om: ModuleType, plan: Plan, *, repo: str, owner: str, issues: list[Ticket],
        handover: list[tuple[Ticket, str]], held_open: set[int], done: list[Ticket], orphans: list[Release],
        lifted: list[Ticket], cooldown: timedelta, names: dict[int, str], want_ideas: bool, build_ideas: bool,
        build_role_tickets: bool, build_role_bugs: bool) -> int:
    """Carry out the plan; 1 when a ticket could not be started, else 0."""
    gh = om.gh
    for t, role in handover:
        label = f"role: {role}"
        try:
            gh("label", "create", label, "-R", repo, "--color", "0e8a16", "--force",
               "--description", "Give this ticket to one office role")
            gh("issue", "edit", str(t.number), "-R", repo, "--add-label", label)
        except subprocess.CalledProcessError as err:
            held_open.add(t.number)  # stays open, so the next run hands it over
            print(f"Could not hand #{t.number} to {role}: {err.stderr.strip()}", file=sys.stderr)
    for t in done:
        if IN_PROGRESS in t.labels:
            gh("issue", "edit", str(t.number), "-R", repo, "--remove-label", IN_PROGRESS)
        if t.number in held_open:
            # Its growth hand-over is still to come. kit-built keeps it found, and never rebuilt, even once its
            # PR is no longer among the latest merged ones.
            if KIT_BUILT not in t.labels:
                gh("label", "create", KIT_BUILT, "-R", repo, "--color", "0e8a16", "--force",
                   "--description", "Built; waits for its growth hand-over")
                gh("issue", "edit", str(t.number), "-R", repo, "--add-label", KIT_BUILT)
            continue
        gh("issue", "close", str(t.number), "-R", repo, "--reason", "completed",
           "--comment", "### engineering-manager\nClosing: the PR for this ticket is merged.")
    unreleased: set[int] = set()  # still labelled in-review, so they don't start this run
    for r in orphans:
        t = r.ticket
        # Label first: a failed comment then can't repeat on the next run, as the ticket is no longer in review.
        try:
            # Only in-review comes off: adding office-queue would skip the outside-text check on office tickets.
            gh("issue", "edit", str(t.number), "-R", repo, "--remove-label", IN_REVIEW)
        except subprocess.CalledProcessError as err:
            unreleased.add(t.number)
            print(f"Could not remove {IN_REVIEW} from #{t.number}, not releasing it: {err.stderr.strip()}",
                  file=sys.stderr)
            continue
        try:
            gh("issue", "comment", str(t.number), "-R", repo, "--body",
               f"### engineering-manager\nReleased from review: {r.reason}, and `in-review` was on for over an hour. "
               "I removed `in-review`, so the ticket (or what is left of it) is ready to build again.")
        except subprocess.CalledProcessError as err:
            print(f"Released #{t.number} but could not comment on it: {err.stderr.strip()}", file=sys.stderr)
    for t in lifted:
        gh("issue", "edit", str(t.number), "-R", repo, "--remove-label", PAUSED)
        gh("issue", "comment", str(t.number), "-R", repo, "--body",
           f"### engineering-manager\nThe usage pause is {cooldown.total_seconds() / 3600:g} hours old, so Claude "
           "usage should have reset. I lifted `office-paused` and am starting one ticket to check.")
    for t in plan.stuck:
        gh("issue", "edit", str(t.number), "-R", repo, "--remove-label", IN_PROGRESS, "--add-label", FAILED)
        gh("issue", "comment", str(t.number), "-R", repo, "--body",
           "### engineering-manager\nThis ticket was marked in progress but no office run is working on it, "
           "so I freed its slot and marked it `office-failed`. It will be retried once.")
    # Tickets about to start go first, so their label is on before the office reads it.
    starting = {t.number for t in plan.start}
    marked = sorted((t for t in issues if wants_opus(t)), key=lambda t: (t.number not in starting, t.number))
    for t in marked[:OPUS_SWEEP]:
        try:
            gh("issue", "edit", str(t.number), "-R", repo, "--add-label", OPUS)
        except subprocess.CalledProcessError as err:
            print(f"Could not mark #{t.number} {OPUS}: {err.stderr.strip()}", file=sys.stderr)
    failed = 0
    for t in plan.start:
        if t.number in unreleased:
            print(f"Not starting #{t.number}: it is still {IN_REVIEW}.", file=sys.stderr)
            continue
        dev = DEV_PREFIX + names[t.number]
        edit = ["issue", "edit", str(t.number), "-R", repo, "--add-label", IN_PROGRESS, "--add-label", dev]
        for old in sorted(label for label in t.labels if label.startswith(DEV_PREFIX) and label != dev):
            edit += ["--remove-label", old]  # a retry gets whichever developer is free now
        if t.number in plan.retry:
            edit += ["--remove-label", FAILED, "--add-label", RETRIED]
        if t.number in plan.overflow:  # a boost slot: the developer job may run on Fable (#1169)
            edit += ["--add-label", FABLE_OVERFLOW]
        elif FABLE_OVERFLOW in t.labels:
            edit += ["--remove-label", FABLE_OVERFLOW]
        try:
            if not om.lock_office_ticket(repo, t, owner, build_ideas=build_ideas,
                                         build_role_tickets=build_role_tickets, build_role_bugs=build_role_bugs):
                print(f"Not starting #{t.number}: it changed before it was locked.", file=sys.stderr)
                continue
            gh("label", "create", dev, "-R", repo, "--color", "5319e7", "--force",
               "--description", "The office developer working on this ticket")
            if t.number in plan.overflow:
                gh("label", "create", FABLE_OVERFLOW, "-R", repo, "--color", "c5def5", "--force",
                   "--description", "Started in a boost slot: Fable overflow may build it (#1169)")
            gh(*edit)
            gh("workflow", "run", "office.yml", "-R", repo, "-f", f"issue_number={t.number}")
        except subprocess.CalledProcessError as err:
            # Put the ticket back as it was, so it doesn't spend its retry without ever running.
            failed += 1
            print(f"Could not start #{t.number}: {err.stderr.strip()}", file=sys.stderr)
            undo = ["issue", "edit", str(t.number), "-R", repo, "--remove-label", IN_PROGRESS, "--remove-label", dev]
            for old in sorted(label for label in t.labels if label.startswith(DEV_PREFIX) and label != dev):
                undo += ["--add-label", old]
            if t.number in plan.retry:
                undo += ["--add-label", FAILED, "--remove-label", RETRIED]
            subprocess.run(["gh", *undo], capture_output=True)
    if want_ideas:
        try:
            gh("workflow", "run", "office-ideas.yml", "-R", repo)
        except subprocess.CalledProcessError as err:
            print(f"Could not start the ideas run: {err.stderr.strip()}", file=sys.stderr)
    return 1 if failed else 0
