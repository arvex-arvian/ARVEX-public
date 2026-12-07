"""Read the office's state from our Gitea for the office alerts (#1022). GET only, five calls in parallel.

Each part is read on its own: a part whose call fails, or whose answer isn't the shape we expect, is None in the
snapshot, so its checks say "unknown" instead of "all fine". Only numbers, flags and times are kept: titles,
label text other than the approval flag, and runner names (used here only to pick out the test runners) are
dropped here. A merged PR's title and body are only searched for the ticket numbers it names (#1060).

This module is only a re-export shim (#1634): the code lives in the `office_read_*` modules next to it, and new
code goes there, not here. Every name that moved is imported back so `from arvex.watch.office_read import X` works.
"""

from __future__ import annotations

from .office_read_alarm import (  # noqa: F401
    AUTOPILOT_VARIABLE,
    FAST_RUNNER_VARIABLE,
    HEALTHZ_RETRY_AFTER,
    HEALTHZ_TIMEOUT,
    IN_REVIEW_LABEL,
    PAUSED_LABEL,
    QUEUE_LABEL,
    _fast_label,
    healthz_with_retry,
    parse_autopilot,
    parse_busy,
    parse_fast_label,
    parse_paused,
    parse_queued,
    probe_healthz,
    read_alarm,
)
from .office_read_base import (  # noqa: F401
    _LABEL,
    APPROVED_LABEL,
    GITEA_DB_TIMEOUT,
    PAGE,
    GiteaLike,
    ReadOnlyGitea,
    _dicts,
    _labels,
    _labels_of,
    _number,
    _quiet,
    _seen,
    _time,
    file_mtime,
)
from .office_read_ci import (  # noqa: F401
    _SHA,
    _TAG,
    CLASH_LABEL,
    HELPER_SKIPS,
    MERGE_BASE,
    _merge_ready_at,
    parse_compare_paths,
    parse_copy_compare,
    parse_green_at,
    parse_has_ci,
    parse_labelled_at,
    parse_newest_run,
    parse_release,
    parse_workflows,
)
from .office_read_files import (  # noqa: F401
    FAILED_ROWS,
    GITEA_DB,
    JOB_CANCELLED,
    JOB_FAILED,
    SETTINGS_MAX_BYTES,
    WINDOW_MAX_BYTES,
    _agent_labels,
    read_backup_lock,
    read_backup_night,
    read_local,
    read_runner_labels,
    read_runners,
    read_settings,
)
from .office_read_jobs import (  # noqa: F401
    _JOB_NAME,
    QUEUED,
    _job_lists,
    _job_name,
    _never_started,
    parse_job_lists,
    parse_jobs,
    parse_queued_jobs,
    parse_runners,
)
from .office_read_office import PARTS, fetch_office, office_from, read_office  # noqa: F401
from .office_read_prs import (  # noqa: F401
    _CLOSES_REF,
    _PART_OF,
    _TITLE_REF,
    BODY_CHARS,
    linked_tickets,
    parse_merged,
    parse_merged_links,
    parse_open,
)
from .office_read_self import (  # noqa: F401
    MAX_PR_PAGES,
    PR_READS_AT_ONCE,
    TIMELINE_PAGES,
    TIMER_RUNS,
    _labelled_at,
    _open_prs,
    _pr_ci,
    _read_copy,
    _read_prs,
    _read_release,
    _read_timers,
    read_self,
)
