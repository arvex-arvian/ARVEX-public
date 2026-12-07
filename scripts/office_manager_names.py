"""Every name scripts/office_manager.py re-exports from scripts/office/ (#1633), kept here so the entry script stays
under 200 lines (#1772). office_manager.py star-imports this, so `from scripts.office_manager import X` keeps working.
Add a new office/ name here, not in office_manager.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from office.budget import _COST, budget_note, spend  # noqa: E402, F401
from office.clash_wait import (  # noqa: E402, F401
    clash_waits,
    first_parts,
    named_hotspots,
    named_paths,
    waits_with_files,
)
from office.eligibility import (  # noqa: E402, F401
    CLOSED_PR_LIMIT,
    ORPHAN_AFTER,
    ORPHAN_HOLDS,
    _replaces,
    eligible,
    finished,
    is_bug,
    linked_issues,
    office_ticket_ok,
    open_pr_links,
    orphans_to_release,
    risky,
    wants_opus,
)
from office.growth import growth_handover, growth_role, growth_slots  # noqa: E402, F401
from office.model import (  # noqa: E402, F401
    _AREA,
    _BUG_TITLE,
    _CLOSES,
    _DEPENDS,
    _GROWTH_RULES,
    _ISSUE_REF,
    _OPUS_TITLE,
    _RISKY,
    BOT_AUTHORS,
    DEFAULT_MAX_WAITING_RUNS,
    DEV_PR_LABELS,
    DEV_PREFIX,
    DEVELOPERS,
    EARNING,
    FAILED,
    FAILED_RESULTS,
    GROWTH_LABELS,
    GROWTH_RECENT,
    GROWTH_ROLES,
    HOLD_LABELS,
    IDEA,
    IN_PROGRESS,
    IN_REVIEW,
    KIT_BUILT,
    NEEDS_INFO,
    NO_FIXED_SLOTS,
    OFFICE_KINDS,
    OFFICE_OPS,
    OPUS,
    OPUS_SWEEP,
    PAUSED,
    PRIORITY,
    QUEUE,
    QUIET_OFF,
    RETRIED,
    ROLE_KINDS,
    SELF_HOSTED_RUNNER_LABELS,
    SMALL,
    SMALL_SLOTS,
    USAGE_BOOST_SLOTS,
    Plan,
    Ticket,
    ticket_from_gh,
)
from office.plan import make_plan  # noqa: E402, F401
from office.queue import pause_expired, person_lift, queue_counts, queued_by, usage_pause  # noqa: E402, F401
from office.quiet import _DAYS, _QUIET, quiet_hours  # noqa: E402, F401
from office.release import RELEASE_HOLDS, Release, stale_reviews  # noqa: E402, F401
from office.runs import (  # noqa: E402, F401
    breaker_tripped,
    breaker_window,
    last_failure,
    missing_labels,
    read_runs,
    run_ended,
    runner_labels,
    runs_after,
    stranded_note,
    stranded_runs,
    waiting_limit,
    waiting_runs,
)
from office.slots import (  # noqa: E402, F401
    allowed_milestones,
    assign_developers,
    dev_slots,
    developer_of,
    idle_line,
    slots_text,
    small_mode,
    usage_slots,
)

# The star import in office_manager.py takes these, underscore names too, but not os and sys.
__all__ = [name for name in dir() if not name.startswith("__") and name not in ("os", "sys")]
