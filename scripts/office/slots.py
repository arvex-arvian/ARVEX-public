"""Developer slots and names."""

from __future__ import annotations

import usage_plan

from .model import DEV_PREFIX, DEVELOPERS, NO_FIXED_SLOTS, SMALL, SMALL_SLOTS, USAGE_BOOST_SLOTS, Ticket


def allowed_milestones(raw: str | None) -> frozenset[str]:
    """The one list (#1593), OFFICE_MILESTONES: the milestones the office may build, and where the bot's
    office-queue label counts. Only Dilshan changes it. The top-up reads it through here too. Empty means the
    manager looks at every milestone, but the bot may queue nothing."""
    return frozenset(m.strip() for m in (raw or "").split(",") if m.strip())


def dev_slots(raw: str | None) -> int:
    """Developer slots from OFFICE_SLOTS: empty is the default 8, 0 (or less) is no fixed number."""
    slots = int(raw or 8)
    return slots if slots > 0 else NO_FIXED_SLOTS


def slots_text(slots: int) -> str:
    return "no fixed number" if slots >= NO_FIXED_SLOTS else str(slots)


def idle_line(free_slots: int, started: int, ready: int, slots: int) -> str:
    """The digest line for slots sitting idle while tickets wait; empty when either is none (#1578)."""
    idle, queued = free_slots - started, ready - started
    if slots >= NO_FIXED_SLOTS or idle <= 0 or queued <= 0:
        return ""
    return f"{idle} {'slot' if idle == 1 else 'slots'} idle, {queued} {'ticket' if queued == 1 else 'tickets'} queued"


def small_mode(issues: list[Ticket], slots: int, bug_slots: int) -> tuple[int, int, str]:
    """Slots and bug slots with the office-small label's limit, and a note when it applies."""
    if not any(SMALL in t.labels for t in issues) or slots <= SMALL_SLOTS:
        return slots, bug_slots, ""
    note = (f"Running small: an issue has the {SMALL} label, so {SMALL_SLOTS} developer slots "
            f"instead of {slots_text(slots)}. Remove it for full speed.")
    return SMALL_SLOTS, min(bug_slots, 1), note


def usage_slots(slots: int, mode: str) -> tuple[int, str]:
    """Developer slots for the week usage plan's mode (#1169), and a note. Under the line by more than 3% (boost) the
    manager pulls USAGE_BOOST_SLOTS more from the queue; the PR, budget and daily caps still apply."""
    if mode == usage_plan.ESSENTIAL:
        return slots, "More than 6% over the week line: only HQ, stall alert, security and earning tickets start."
    if mode == usage_plan.NO_IDEAS:
        return slots, "More than 3% over the week line: no new ideas or research."
    if mode == usage_plan.BOOST and slots < NO_FIXED_SLOTS:
        return slots + USAGE_BOOST_SLOTS, (f"More than 3% under the week line: {USAGE_BOOST_SLOTS} extra developer "
                                           "slots, and Fable overflow may run extra developer jobs.")
    return slots, ""


def overflow_starts(start: list[Ticket], building: int, base_slots: int, mode: str) -> set[int]:
    """The tickets starting in the boost slots (#1169): past the developer slots the office has without boost, at
    most USAGE_BOOST_SLOTS, the last ones started. Fable overflow may build only these. building counts the slots
    held as make_plan does (Plan.building): a ticket whose PR is open holds none, even while its run is live."""
    if mode != usage_plan.BOOST or base_slots >= NO_FIXED_SLOTS:
        return set()
    extra = min(max(0, building + len(start) - base_slots), USAGE_BOOST_SLOTS, len(start))
    return {t.number for t in start[len(start) - extra:]} if extra else set()


def developer_of(labels: set[str]) -> str:
    """The developer named on a ticket's "dev: <name>" label, or "" when it has none."""
    return next((label[len(DEV_PREFIX):] for label in sorted(labels) if label.startswith(DEV_PREFIX)), "")


def assign_developers(start: list[Ticket], busy: list[Ticket], names: tuple[str, ...] = DEVELOPERS) -> dict[int, str]:
    """Give each ticket being started a developer name nobody busy is using. Names come
    back once their ticket leaves in-progress; past the list, slots are numbered."""
    taken = {developer_of(t.labels) for t in busy}
    spare = [n for n in names if n not in taken]
    extra = (f"Dev {i}" for i in range(len(names) + 1, 1000) if f"Dev {i}" not in taken)
    return {t.number: spare.pop(0) if spare else next(extra) for t in start}
