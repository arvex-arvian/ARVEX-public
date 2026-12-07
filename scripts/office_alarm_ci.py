"""The review desk's quiet hours for the office alarm (#1152).

In quiet hours the desk skips every run on purpose (office-review-pr.yml's scope job), so a run that did no review
then ends the streak before `reviews_paused` looks: it isn't a stall. The rule is the office manager's own
(scripts/office/quiet.py), with the workflows' default when OFFICE_QUIET_HOURS isn't set. A setting that can't be
read leaves the runs unjudged, so `reviews_paused` is UNKNOWN. An office-quiet-off issue isn't read: such a day
stays quiet here, which can only make the alarm say less.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from arvex.watch.alarm_checks import AlarmSnapshot
from arvex.watch.alarm_checks_ci import ReviewRun
from scripts.office.quiet import quiet_hours

QUIET_DEFAULT: Final = "Mon-Fri 09:00-17:00 Australia/Melbourne"  # the workflows' default for OFFICE_QUIET_HOURS


def cut_at_quiet_runs(s: AlarmSnapshot) -> AlarmSnapshot:
    """`s` with only the desk's runs newer than its newest no-review run in quiet hours, by when it started or when
    its scope decided: that run ends the streak, so a streak can't reach into quiet hours (a run created at 08:58
    whose scope skipped at 09:01 is quiet). With OFFICE_QUIET_HOURS unreadable no run can be judged, so the runs are
    unknown."""
    if s.review_runs is None:
        return s
    if s.quiet_setting is None:
        return replace(s, review_runs=None)
    setting = s.quiet_setting or QUIET_DEFAULT
    kept: list[ReviewRun] = []
    for run in sorted(s.review_runs, key=lambda r: r.started, reverse=True):  # newest first
        if run.reviewed is False and any(quiet_hours(setting, t) for t in (run.started, run.decided) if t):
            break
        kept.append(run)
    return replace(s, review_runs=tuple(kept))
