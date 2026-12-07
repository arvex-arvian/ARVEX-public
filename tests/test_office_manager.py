from datetime import datetime, timedelta, timezone

from scripts.office_manager import (
    FAILED,
    GROWTH_ROLES,
    IN_PROGRESS,
    IN_REVIEW,
    KIT_BUILT,
    NO_FIXED_SLOTS,
    OFFICE_OPS,
    PAUSED,
    PRIORITY,
    QUEUE,
    RETRIED,
    SELF_HOSTED_RUNNER_LABELS,
    SMALL,
    Ticket,
    assign_developers,
    breaker_tripped,
    breaker_window,
    budget_note,
    dev_slots,
    developer_of,
    finished,
    growth_handover,
    growth_role,
    growth_slots,
    idle_line,
    is_bug,
    last_failure,
    last_person_lift,
    linked_issues,
    lock_office_ticket,
    make_plan,
    missing_labels,
    office_ticket_ok,
    orphans_to_release,
    pause_expired,
    person_lift,
    queue_counts,
    queued_by,
    quiet_hours,
    read_runs,
    run_jobs,
    runner_labels,
    runs_after,
    slots_text,
    small_mode,
    spend,
    stranded_note,
    stranded_runs,
    ticket_from_gh,
    usage_pause,
    waiting_limit,
    waiting_runs,
    wants_opus,
)
from scripts.platform_safety import SPEED_ALARM

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
OWNER = "dilshan"


def ticket(number, depends="", area="Core", labels=(), author=OWNER, milestone="Phase 2", age=timedelta(hours=1)):
    body = f"Part of Phase 2, area: **{area}**.\n"
    if depends:
        body += f"**Depends on:** {depends}\n"
    return Ticket(number, f"Ticket {number}", body, author, set(labels), milestone, NOW - age)


def plan(issues, **kw):
    args = dict(owner=OWNER, open_prs=set(), pr_linked=set(), running=set(), slots=5, max_open=10,
                runs_today=0, daily_cap=10, milestones={"Phase 2"}, now=NOW)
    args.update(kw)
    return make_plan(issues, **args)


def started(p):
    return [t.number for t in p.start]


def test_reads_dependencies_and_area():
    t = Ticket(48, "x", "area: **Foundation: tools**. Starts after Phase 1 (#15 and #16).\n**Depends on:** #47",
               OWNER)
    assert t.depends_on == {15, 16, 47}
    assert t.area == "foundation: tools"


def test_starts_only_ready_tickets_one_per_area():
    issues = [ticket(1, area="A"), ticket(2, area="A"), ticket(3, area="B"), ticket(4, depends="#1", area="C")]
    assert started(plan(issues)) == [1, 3]


def test_tickets_without_an_area_line_dont_queue_behind_each_other():
    # They used to share their milestone as an area, so one building held up all the rest.
    def bare(number, labels=()):
        return Ticket(number, f"t{number}", "Part of Phase 2.\n", OWNER, labels=set(labels), milestone="Phase 2",
                      updated_at=NOW - timedelta(minutes=5), created_at=NOW - timedelta(hours=1))
    issues = [bare(1, labels={IN_PROGRESS}), bare(2), bare(3), ticket(4, area="Phase 2")]
    assert started(plan(issues, running={1})) == [2, 3, 4]


def test_dependency_on_open_pr_is_not_ready():
    assert started(plan([ticket(5, depends="#27")], open_prs={27})) == []


def test_respects_free_slots_busy_areas_and_daily_cap():
    issues = [ticket(1, area="A", labels={IN_PROGRESS}), ticket(2, area="A"), ticket(3, area="B"), ticket(4, area="C")]
    p = plan(issues, running={1}, slots=2)
    assert started(p) == [3] and p.free_slots == 1
    assert started(plan(issues, running={1}, runs_today=10)) == []


def test_review_backlog_pauses_dispatch():
    issues = [ticket(n, area=str(n), labels={IN_REVIEW}) for n in range(1, 11)] + [ticket(20, area="x")]
    p = plan(issues, pr_linked=set(range(1, 11)))
    assert started(p) == [] and p.notes


def test_in_review_without_an_open_pr_holds_no_slot():
    issues = [ticket(n, area=str(n), labels={IN_REVIEW}) for n in range(1, 11)] + [ticket(20, area="x")]
    p = plan(issues)
    assert started(p) == [20]
    assert any("#1 is in-review" in note for note in p.notes)


def test_only_dependency_lines_count():
    body = ("Part of Phase 2 (epic #43), area: **Core**. Starts after Phase 1 (#15 (loop) and #16 (start-up)).\n"
            "**Depends on:** #47\n\nThis depends on the wake word choice (#12).\n")
    assert Ticket(48, "x", body, OWNER).depends_on == {15, 16, 47}


def test_skips_strangers_held_linked_and_unlisted_milestones():
    issues = [ticket(1, author="stranger", area="a"), ticket(2, labels={"needs-info"}, area="b"),
              ticket(3, area="c"), ticket(4, milestone="", area="d"), ticket(5, milestone="", labels={"office-queue"},
                                                                           area="e")]
    assert started(plan(issues, pr_linked={3})) == [5]


def test_failed_ticket_retried_once_and_first():
    issues = [ticket(1, area="a"), ticket(9, area="b", labels={FAILED})]
    p = plan(issues)
    assert started(p) == [9, 1] and p.retry == {9}
    assert started(plan([ticket(9, labels={FAILED, RETRIED})])) == []


def test_in_progress_ticket_without_a_run_is_freed():
    fresh = ticket(1, area="a", labels={IN_PROGRESS}, age=timedelta(minutes=5))
    lost = ticket(2, area="b", labels={IN_PROGRESS}, age=timedelta(hours=2))
    p = plan([fresh, lost, ticket(3, area="b")], slots=2)
    assert [t.number for t in p.stuck] == [2]
    assert started(p) == [3]


def test_linked_issues_from_pr_bodies():
    assert linked_issues(["Closes #12 and fixes #13", "Resolves #14", "mentions #15"]) == {12, 13, 14}


def test_finished_tickets_are_the_ones_a_merged_pr_closes():
    issues = [ticket(44), ticket(45), ticket(46)]
    done = finished(issues, ["Docs.\n\nCloses #44", "Part of #46", None])
    assert [t.number for t in done] == [44]


def test_pause_label_and_repeated_failures_stop_new_work():
    issues = [ticket(1, area="a"), ticket(2, area="ops", milestone="", labels={PAUSED})]
    assert started(plan(issues)) == []
    assert started(plan([ticket(1)], recent_results=["failure", "success", "failure", "failure"])) == []
    assert started(plan([ticket(1)], recent_results=["success", "failure", "failure", "success"])) == [1]


def test_high_priority_first():
    issues = [ticket(1, area="a"), ticket(2, area="b", labels={PRIORITY})]
    assert started(plan(issues, slots=1)) == [2]


def test_read_runs():
    def run(n, status, conclusion, created):
        return {"displayTitle": f"Office #{n}", "status": status, "conclusion": conclusion, "createdAt": created}

    runs = [
        run(7, "in_progress", "", "2026-10-25T09:00:00Z"),
        run(8, "completed", "skipped", "2026-10-25T08:00:00Z"),
        run(9, "completed", "failure", "2026-10-25T07:00:00Z"),
        run(5, "completed", "success", "2026-10-24T23:00:00Z"),
    ]
    assert read_runs(runs, "2026-10-25") == ({7}, 2, ["failure", "success"])


def test_without_a_milestone_list_every_milestone_counts():
    issues = [ticket(1, area="a", milestone="Phase 3"), ticket(2, area="b", milestone="")]
    assert started(plan(issues, milestones=None)) == [1]


def test_others_tickets_need_dilshan_to_queue_them():
    idea = ticket(60, author="github-actions", milestone="", labels={QUEUE})
    assert started(plan([idea])) == []
    idea.queued_by_owner = True
    assert started(plan([idea])) == [60]


def test_queued_by_reads_the_last_office_queue_label():
    def labeled(name, who):
        return {"event": "labeled", "label": {"name": name}, "actor": {"login": who}}

    assert queued_by([]) == ""
    assert queued_by([labeled("idea", OWNER), labeled(QUEUE, "github-actions")]) == "github-actions"
    assert queued_by([labeled(QUEUE, "github-actions"), {"event": "unlabeled"}, labeled(QUEUE, OWNER)]) == OWNER


def test_the_bot_may_queue_only_in_the_milestones_dilshan_listed():
    earning = {"Earning"}
    assert queue_counts(OWNER, OWNER, "", bot="arvex-bot", bot_milestones=set())
    assert queue_counts("arvex-bot", OWNER, "Earning", bot="arvex-bot", bot_milestones=earning)
    assert not queue_counts("arvex-bot", OWNER, "v0.1.0", bot="arvex-bot", bot_milestones=earning)
    assert not queue_counts("arvex-bot", OWNER, "", bot="arvex-bot", bot_milestones=earning)
    assert not queue_counts("arvex-bot", OWNER, "Earning", bot="arvex-bot", bot_milestones=set())  # off by default
    assert not queue_counts("someone", OWNER, "Earning", bot="arvex-bot", bot_milestones=earning)
    assert not queue_counts("", OWNER, "Earning", bot="", bot_milestones=earning)


def test_repeated_failures_resume_with_one_ticket_after_the_cooldown():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    failed = ["failure", "failure", "failure", "success"]
    assert started(plan(issues, recent_results=failed, last_failure_at=NOW - timedelta(hours=1))) == []
    assert started(plan(issues, recent_results=failed, last_failure_at=NOW - timedelta(hours=6))) == [1]


def test_probe_starts_only_one_ticket_and_waits_for_a_running_one():
    assert started(plan([ticket(1, area="a"), ticket(2, area="b")], probe=True)) == [1]
    assert started(plan([ticket(1, area="a"), ticket(2, area="b", labels={IN_PROGRESS})], probe=True,
                        running={2})) == []


def test_last_failure_is_the_newest_failed_run():
    runs = [
        {"status": "completed", "conclusion": "failure", "updatedAt": "2026-10-25T08:00:00Z"},
        {"status": "completed", "conclusion": "failure", "updatedAt": "2026-10-25T10:00:00Z"},
        {"status": "completed", "conclusion": "success", "updatedAt": "2026-10-25T11:00:00Z"},
        {"status": "in_progress", "conclusion": None, "updatedAt": "2026-10-25T11:30:00Z"},
    ]
    assert last_failure(runs) == datetime(2026, 10, 25, 10, 0, tzinfo=timezone.utc)
    assert last_failure([]) is None


def test_only_the_offices_own_pause_lifts_after_the_cooldown():
    def paused(who, hours_ago):
        when = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [{"event": "labeled", "label": {"name": PAUSED}, "actor": {"login": who}, "created_at": when}]

    kw = dict(owner=OWNER, now=NOW, cooldown=timedelta(hours=5))
    assert pause_expired(paused("github-actions[bot]", 6), **kw)
    assert not pause_expired(paused("github-actions[bot]", 2), **kw)
    assert not pause_expired(paused(OWNER, 30), **kw)
    assert not pause_expired([], **kw)


def test_only_a_pause_on_the_ops_issue_can_be_a_usage_pause():
    assert usage_pause(ticket(1, labels={PAUSED, OFFICE_OPS}))
    assert not usage_pause(ticket(1, labels={PAUSED}, author="arvex-bot"))  # #1366: a person's pause, bot's label
    assert not usage_pause(ticket(1, labels={PAUSED, OFFICE_OPS, SPEED_ALARM}))
    assert not usage_pause(ticket(1, labels={OFFICE_OPS}))


def pause_event(kind, who, when):
    return {"event": kind, "label": {"name": PAUSED}, "actor": {"login": who},
            "created_at": when.strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_person_lift_finds_when_a_persons_pause_came_off():
    added, removed = NOW - timedelta(hours=2), NOW - timedelta(hours=1)
    events = [pause_event("labeled", "arvex-bot", added), pause_event("unlabeled", "arvex-bot", removed)]
    assert person_lift(ticket(1), events, OWNER) == removed
    assert person_lift(ticket(1), events[:1], OWNER) is None  # still on
    assert person_lift(ticket(1), [], OWNER) is None
    assert person_lift(ticket(1), [{**events[1], "label": {"name": "bug"}}], OWNER) is None


def test_person_lift_leaves_the_offices_own_pause_alone():
    ops = ticket(1, labels={OFFICE_OPS})
    added, removed = NOW - timedelta(hours=2), NOW - timedelta(hours=1)
    bot = [pause_event("labeled", "arvex-bot", added), pause_event("unlabeled", "arvex-bot", removed)]
    assert person_lift(ops, bot, OWNER) is None  # a usage pause keeps its one-ticket check
    owners = [pause_event("labeled", OWNER, added), pause_event("unlabeled", OWNER, removed)]
    assert person_lift(ops, owners, OWNER) == removed


def office_run(minutes_ago, conclusion="failure", status="completed"):
    when = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"databaseId": minutes_ago, "displayTitle": f"Office #{minutes_ago}", "status": status,
            "conclusion": conclusion, "createdAt": when, "updatedAt": when}


def test_failures_before_a_persons_lift_stop_the_one_ticket_check():
    # The office on 6 Nov: runs stopped during a pause, and a ticket still building when it came off.
    runs = [office_run(5, None, "in_progress"), office_run(50), office_run(55), office_run(60), office_run(65)]
    issues = [ticket(1, area="a"), ticket(2, area="b"), ticket(3, area="c", labels={IN_PROGRESS})]
    assert breaker_tripped(read_runs(runs, "2026-10-25")[2])

    def plan_from(kept):
        return plan(issues, running={3}, recent_results=read_runs(kept, "2026-10-25")[2],
                    last_failure_at=last_failure(kept), cooldown=timedelta(minutes=15))

    stale = plan_from(runs)
    assert started(stale) == []
    assert "A usage pause is over, but a ticket is already running; waiting for it." in stale.notes

    after = runs_after(runs, NOW - timedelta(minutes=30))
    assert [r["databaseId"] for r in after] == [5]  # the run still going stays
    fresh = plan_from(after)
    assert started(fresh) == [1, 2] and not fresh.paused
    assert not any("usage pause" in note.lower() for note in fresh.notes)


def test_new_failures_after_a_lift_still_trip_the_breaker():
    runs = [office_run(1), office_run(2), office_run(3), office_run(50), office_run(55)]
    kept = runs_after(runs, NOW - timedelta(minutes=30))
    assert breaker_tripped(read_runs(kept, "2026-10-25")[2])
    assert last_failure(kept) == NOW - timedelta(minutes=1)


def test_a_usage_limit_keeps_its_one_ticket_check():
    issues = [ticket(1, area="a"), ticket(2, area="b"), ticket(3, area="c", labels={IN_PROGRESS})]
    failed = ["failure", "failure", "failure", "success"]
    waits = plan(issues, running={3}, recent_results=failed, last_failure_at=NOW - timedelta(hours=6))
    assert started(waits) == []
    assert "A usage pause is over, but a ticket is already running; waiting for it." in waits.notes
    assert started(plan(issues[:2], recent_results=failed, last_failure_at=NOW - timedelta(hours=6))) == [1]


def test_a_priority_ticket_starts_while_the_usage_check_waits():
    issues = [ticket(1, area="a"), ticket(2, area="b", labels={PRIORITY}), ticket(3, area="c", labels={IN_PROGRESS})]
    failed = ["failure", "failure", "failure", "success"]
    p = plan(issues, running={3}, recent_results=failed, last_failure_at=NOW - timedelta(hours=6))
    assert started(p) == [2]
    assert "A priority ticket starts anyway: #2." in p.notes


PROBE_WAITS = dict(running={3}, recent_results=["failure", "failure", "failure", "success"],
                   last_failure_at=NOW - timedelta(hours=6))


def test_a_label_pause_still_stops_a_priority_ticket():
    issues = [ticket(1, area="a", labels={PRIORITY}), ticket(3, area="c", labels={IN_PROGRESS}),
              ticket(9, area="z", labels={PAUSED})]
    assert started(plan(issues, **PROBE_WAITS)) == []


def test_a_priority_ticket_waits_while_the_usage_pause_cools_down():
    issues = [ticket(1, area="a", labels={PRIORITY}), ticket(3, area="c", labels={IN_PROGRESS})]
    p = plan(issues, **(PROBE_WAITS | {"last_failure_at": NOW - timedelta(hours=1)}))
    assert started(p) == []
    assert p.paused


def test_only_one_priority_ticket_runs_during_the_usage_check():
    issues = [ticket(1, area="a", labels={PRIORITY}), ticket(2, area="b", labels={PRIORITY}),
              ticket(3, area="c", labels={PRIORITY, IN_PROGRESS})]
    assert started(plan(issues, **PROBE_WAITS)) == []


def test_a_priority_ticket_keeps_the_daily_cap_during_the_usage_check():
    issues = [ticket(1, area="a", labels={PRIORITY}), ticket(3, area="c", labels={IN_PROGRESS})]
    assert started(plan(issues, runs_today=10, daily_cap=10, **PROBE_WAITS)) == []


def test_a_priority_ticket_keeps_the_runner_queue_limit_during_the_usage_check():
    issues = [ticket(1, area="a", labels={PRIORITY}), ticket(3, area="c", labels={IN_PROGRESS})]
    assert started(plan(issues, waiting_for_runner=["x"] * 5, max_waiting_runs=5, **PROBE_WAITS)) == []


def test_the_priority_note_names_the_ticket_that_starts():
    issues = [ticket(1, area="c", labels={PRIORITY}), ticket(2, area="b", labels={PRIORITY}),
              ticket(3, area="c", labels={IN_PROGRESS})]
    p = plan(issues, **PROBE_WAITS)
    assert started(p) == [2]
    assert "A priority ticket starts anyway: #2." in p.notes


def test_breaker_window_is_the_oldest_of_the_latest_four_finished_runs():
    runs = [office_run(1, None, "in_progress"), office_run(2, "skipped"), office_run(3), office_run(4),
            office_run(5, "success"), office_run(6), office_run(7)]
    assert breaker_window(runs) == NOW - timedelta(minutes=6)


def lift_calls(closed, events_of):
    import json

    def fake(*args):
        if args[:2] == ("issue", "list"):
            if isinstance(closed, Exception):
                raise closed
            assert "closed" in args
            return json.dumps(closed)
        return json.dumps([events_of[int(args[3].split("/")[-2])]])
    return fake


def test_last_person_lift_reads_closed_tickets_changed_in_the_window(monkeypatch):
    from scripts import office_manager

    removed = NOW - timedelta(minutes=20)
    stamp = (NOW - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = (NOW - timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%SZ")
    closed = [{"number": 1366, "labels": [], "updatedAt": stamp}, {"number": 5, "labels": [], "updatedAt": old}]
    events = [pause_event("labeled", "arvex-bot", NOW - timedelta(hours=1)),
              pause_event("unlabeled", "arvex-bot", removed)]
    monkeypatch.setattr(office_manager, "gh", lift_calls(closed, {1366: events}))  # #5 is never read
    assert last_person_lift("arvex/ARVEX", [], OWNER, NOW - timedelta(hours=1)) == removed


def test_last_person_lift_finds_nothing_when_the_list_fails(monkeypatch):
    import subprocess

    from scripts import office_manager

    error = subprocess.CalledProcessError(1, "gh", stderr="boom")
    monkeypatch.setattr(office_manager, "gh", lift_calls(error, {}))
    assert last_person_lift("arvex/ARVEX", [], OWNER, NOW - timedelta(hours=1)) is None


def test_spend_adds_up_cost_artifacts_inside_the_window():
    def art(name, hours_ago):
        return {"name": name, "created_at": (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")}

    artifacts = [art("office-cost-21c-1-1-qa-tester-ab12cd", 1), art("office-cost-150c-2-1-approver-ff00aa", 4),
                 art("office-cost-999c-3-1-backend-developer-123456", 30), art("coverage", 1)]
    assert spend(artifacts, NOW, timedelta(hours=5)) == 1.71
    assert spend(artifacts, NOW, timedelta(days=7)) == 11.70


def test_budget_stops_new_work_at_85_percent():
    assert budget_note(8.4, 10, budget_5h=10, budget_week=100) == ""
    assert "5 hours" in budget_note(8.5, 10, budget_5h=10, budget_week=100)
    assert "7 days" in budget_note(1, 90, budget_5h=10, budget_week=100)
    assert budget_note(500, 5000, budget_5h=0, budget_week=0) == ""
    assert started(plan([ticket(1)], over_budget="Paused: spend")) == []


def test_developer_names_come_from_the_dev_label():
    assert developer_of({"feature", "dev: Ava"}) == "Ava"
    assert developer_of({"feature"}) == ""


def test_started_tickets_get_free_developer_names():
    busy = [ticket(1, labels={IN_PROGRESS, "dev: Ava"}), ticket(2, labels={IN_PROGRESS, "dev: Cleo"})]
    assert assign_developers([ticket(3), ticket(4)], busy) == {3: "Ben", 4: "Dan"}


def test_more_slots_than_names_get_numbered_developers():
    names = ("Ava", "Ben")
    assert assign_developers([ticket(3), ticket(4)], [ticket(1, labels={"dev: Ava"})], names) == {3: "Ben", 4: "Dev 3"}


QUIET = "Mon-Fri 09:00-17:00 Australia/Melbourne"


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def test_quiet_hours_cover_melbourne_work_days():
    # Monday 26 Oct 2026, Melbourne is on daylight saving (UTC+11): 09:00 local is 22:00 UTC Sunday.
    assert quiet_hours(QUIET, utc("2026-10-25T21:59")) == ""
    assert "Quiet hours" in quiet_hours(QUIET, utc("2026-10-25T22:00"))
    assert "Quiet hours" in quiet_hours(QUIET, utc("2026-10-26T05:59"))
    assert quiet_hours(QUIET, utc("2026-10-26T06:00")) == ""  # 17:00 local
    # Saturday 31 Oct, 12:00 local: weekends run as normal.
    assert quiet_hours(QUIET, utc("2026-10-31T01:00")) == ""


def test_quiet_hours_follow_daylight_saving():
    # Wednesday 10 June 2026, Melbourne on standard time (UTC+10): 09:30 local is 23:30 UTC Tuesday.
    assert "Quiet hours" in quiet_hours(QUIET, utc("2026-06-09T23:30"))
    assert quiet_hours(QUIET, utc("2026-06-09T22:30")) == ""


def test_quiet_hours_can_be_off_or_skipped_for_a_day():
    monday_noon = utc("2026-10-26T01:00")
    assert quiet_hours("off", monday_noon) == ""
    assert quiet_hours("", monday_noon) == ""
    assert quiet_hours(QUIET, monday_noon, [utc("2026-10-25T21:30")]) == ""  # opened Monday 08:30 local
    assert "Quiet hours" in quiet_hours(QUIET, monday_noon, [utc("2026-10-24T01:00")])  # opened Saturday


def test_unreadable_quiet_hours_pause_the_office():
    assert "can't be read" in quiet_hours("weekdays 9 to 5", utc("2026-10-31T01:00"))
    assert "can't be read" in quiet_hours("Mon-Fri 09:00-17:00 Mars/Base", utc("2026-10-31T01:00"))
    assert "can't be read" in quiet_hours("Mon-Fri 22:00-06:00 Australia/Melbourne", utc("2026-10-31T01:00"))


def idea(number, title="Idea: something", labels=("idea",), commenters=()):
    t = ticket(number, area=f"Area {number}", labels=labels, author="app/github-actions", milestone="")
    t.title, t.commenters = title, set(commenters)
    return t


def test_office_ideas_are_built_without_the_owner_when_enabled():
    issues = [idea(70), idea(71, title="Proposal: Phase 4 and later"), ticket(72, author="stranger", milestone="")]
    assert started(plan(issues, build_ideas=True)) == [70]
    assert started(plan(issues)) == []


def test_only_untouched_ideas_are_built():
    issues = [
        idea(80, commenters={"github-actions[bot]", OWNER}),  # the office's roles and Dilshan may comment
        idea(81, commenters={"stranger"}),  # a stranger's comment would steer the build
        idea(82, title="Office ops: usage report"),  # not filed by the ideas run
        idea(83, labels=("idea", "office-ops")),
        ticket(84, author="stranger", labels={"idea"}, milestone=""),  # only the office's own ideas
        idea(85),  # retitled or edited since it was filed
    ]
    issues[-1].touched = True
    assert started(plan(issues, build_ideas=True, slots=8)) == [80]


def test_role_filed_bugs_and_features_are_built_too():
    issues = [
        idea(90, title="Bug: face freezes", labels=("bug",)),
        idea(91, title="Feature: louder chime", labels=("feature",)),
        idea(92, title="Bug: wrong label", labels=("feature",)),  # title and label must match
        idea(93, title="Feature: x", labels=("feature",), commenters={"stranger"}),
        idea(94, title="Bug: y", labels=("bug", "office-ops")),
        idea(95, title="Bug: z", labels=("bug",)),  # edited since it was filed
        idea(96, title="Idea: w", labels=("idea", "bug")),  # an idea, so it follows the ideas switch
    ]
    issues[5].touched = True
    both = dict(build_ideas=True, build_role_tickets=True, slots=8)
    assert started(plan(issues, **both)) == [90, 91, 96]
    assert started(plan(issues, build_role_tickets=True, slots=8)) == [90, 91]
    assert started(plan(issues, build_ideas=True, slots=8)) == [96]


def test_risky_role_tickets_wait_for_dilshan():
    risky = [
        idea(97, title="Feature: add a tool that runs any shell command", labels=("feature",)),
        idea(98, title="Bug: CI fails", labels=("bug",)),
        idea(99, title="Feature: post logs", labels=("feature",)),
    ]
    risky[1].body += "Fix it in .github/workflows/ci.yml.\n"
    risky[2].body += "Send them to a webhook with the API key.\n"
    assert started(plan(risky, build_ideas=True, build_role_tickets=True, slots=8)) == []
    # Any role can file an "Idea: " ticket, so the word list covers ideas too.
    flags = dict(build_ideas=True, build_role_tickets=False)
    assert not office_ticket_ok(idea(100, title="Idea: let the server bind to 0.0.0.0"), OWNER, **flags)
    assert not office_ticket_ok(idea(101, title="Idea: log every transcript"), OWNER, **flags)
    assert office_ticket_ok(idea(102, title="Idea: a calmer idle glow"), OWNER, **flags)


def test_office_tickets_are_locked_then_checked_again(monkeypatch):
    import subprocess

    import pytest

    import scripts.office_manager as manager

    calls = []
    monkeypatch.setattr(manager, "gh", lambda *args: calls.append(args) or "")
    monkeypatch.setattr(manager, "issue_touched", lambda repo, n: False)
    flags = dict(build_ideas=True, build_role_tickets=True)

    monkeypatch.setattr(manager, "issue_commenters", lambda repo, n: {"github-actions[bot]"})
    assert lock_office_ticket("o/r", idea(110), OWNER, **flags)
    assert calls[-1][:3] == ("api", "-X", "PUT") and calls[-1][3].endswith("/issues/110/lock")

    monkeypatch.setattr(manager, "issue_commenters", lambda repo, n: {"stranger"})  # commented before the lock
    assert not lock_office_ticket("o/r", idea(111), OWNER, **flags)

    calls.clear()
    assert lock_office_ticket("o/r", ticket(112), OWNER, **flags) and calls == []  # Dilshan's own ticket

    def refuse(*args):
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="locking not allowed")
    monkeypatch.setattr(manager, "gh", refuse)
    with pytest.raises(subprocess.CalledProcessError):  # main() undoes the start, like any failed start
        lock_office_ticket("o/r", idea(113), OWNER, **flags)


def test_ready_counts_tickets_that_could_start():
    assert plan([ticket(1), ticket(2, depends="#1")]).ready == 1
    assert plan([]).ready == 0


def test_read_budget(monkeypatch):
    import subprocess

    from scripts import office_manager

    now = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
    fresh = {"name": "office-cost-3500c-1-1-developer-abc", "created_at": "2026-10-25T11:00:00Z"}
    monkeypatch.setattr(office_manager, "gh_json", lambda *a: [{"artifacts": [fresh]}])
    note, spent_5h, _ = office_manager.read_budget("o/r", now, 40, 0, 0.85)
    assert spent_5h == 35 and "Paused" in note
    assert office_manager.read_budget("o/r", now, 100, 0, 0.85)[0] == ""

    def broken(*a):
        raise subprocess.CalledProcessError(1, "gh")
    monkeypatch.setattr(office_manager, "gh_json", broken)
    assert "unknown" in office_manager.read_budget("o/r", now, 40, 0, 0.85)[0]
    assert office_manager.read_budget("o/r", now, 0, 0, 0.85)[0] == ""


def test_merge_first_starts_nothing_while_too_many_prs_are_open():
    issues = [ticket(1, area="A"), ticket(2, area="B")]
    p = plan(issues, open_prs={101, 102, 103, 104, 105, 106})
    assert started(p) == [] and any(n.startswith("Merge first") for n in p.notes)
    assert p.merge_first and not p.paused  # the health check reads these flags


def test_merge_first_counts_tickets_in_progress_as_coming_prs():
    issues = [ticket(1, area="A", labels={IN_PROGRESS}), ticket(2, area="B"), ticket(3, area="C")]
    p = plan(issues, running={1}, open_prs={101, 102, 103, 104}, max_open_prs=6)
    assert started(p) == [2] and p.free_slots == 1


def test_merge_first_does_not_count_a_ticket_twice_once_its_pr_is_open():
    issues = [ticket(1, area="A", labels={IN_PROGRESS}), ticket(2, area="B")]
    p = plan(issues, running={1}, open_prs={101}, pr_linked={1}, max_open_prs=2)
    assert started(p) == [2]


def test_prs_waiting_only_for_reviewers_do_not_hold_developers_back():
    # Six PRs open, but only two wait on a developer: reviews run while new tickets start (#624).
    issues = [ticket(1, area="A"), ticket(2, area="B")]
    p = plan(issues, open_prs=set(range(101, 107)), dev_prs={101, 102}, max_open_prs=6, max_total_prs=12)
    assert started(p) == [1, 2] and not p.merge_first


def test_merge_first_still_holds_when_developers_have_fixes_waiting():
    issues = [ticket(1, area="A"), ticket(2, area="B")]
    p = plan(issues, open_prs=set(range(101, 107)), dev_prs=set(range(101, 107)), max_open_prs=6)
    assert started(p) == [] and p.merge_first


def test_total_pr_cap_stops_the_pile_growing_without_end():
    issues = [ticket(1, area="A"), ticket(2, area="B")]
    p = plan(issues, open_prs=set(range(101, 112)), dev_prs=set(), max_open_prs=6, max_total_prs=12)
    assert started(p) == [1] and p.free_slots == 1
    p = plan(issues, open_prs=set(range(101, 113)), dev_prs=set(), max_open_prs=6, max_total_prs=12)
    assert started(p) == [] and p.merge_first
    assert any("open in all" in n for n in p.notes)


def test_a_ticket_in_review_frees_its_developer_slot():
    # #73 and #78 have open PRs (the review desk has them); their developers take new tickets (#624).
    issues = [ticket(73, area="A", labels={IN_PROGRESS}), ticket(78, area="B", labels={IN_PROGRESS}),
              ticket(1, area="C"), ticket(2, area="D"), ticket(3, area="A")]
    p = plan(issues, slots=2, running={73, 78}, open_prs={635, 634}, pr_linked={73, 78}, dev_prs=set(),
             max_open_prs=6)
    assert started(p) == [1, 2]  # #3 waits: its area is still in review


def test_merge_first_one_below_the_cap_starts_one_and_zero_turns_it_off():
    issues = [ticket(1, area="A"), ticket(2, area="B")]
    assert started(plan(issues, open_prs=set(range(101, 106)), max_open_prs=6)) == [1]
    assert started(plan(issues, open_prs=set(range(101, 120)), max_open_prs=0)) == [1, 2]


def test_plan_says_when_nothing_starts_on_purpose():
    assert plan([ticket(1)], over_budget="Quiet hours: later").paused
    assert plan([ticket(1), ticket(2, labels=["office-paused"])]).paused
    assert not plan([ticket(1)]).paused and not plan([ticket(1)]).merge_first


def bug(number, area=None, labels=(), **kw):
    t = ticket(number, area=area or f"Bug area {number}", labels=("bug", *labels), **kw)
    t.title = f"Bug: thing {number} breaks"
    return t


def feature(number, **kw):
    return ticket(number, area=f"Feature area {number}", **kw)


def test_bugs_are_known_by_label_or_title():
    assert is_bug(bug(1))
    t = ticket(2)
    t.title = "Idea: Fix the caption timing"
    assert is_bug(t)
    assert not is_bug(ticket(3))


def test_bug_slots_are_kept_for_bugs():
    # 8 slots, 2 for bugs. 5 features already run, so 1 feature slot and 2 bug slots are free.
    busy = [feature(n, labels=(IN_PROGRESS,)) for n in range(1, 6)]
    issues = busy + [feature(n) for n in range(10, 15)] + [bug(20), bug(21), bug(22)]
    p = plan(issues, slots=8, max_open=20, daily_cap=40, bug_slots=2, running={1, 2, 3, 4, 5},
             max_open_prs=0)
    assert started(p) == [20, 21, 10]


def test_bug_slots_lend_to_features_when_there_are_no_bugs():
    issues = [feature(n) for n in range(10, 15)]
    assert started(plan(issues, slots=4, bug_slots=2)) == [10, 11, 12, 13]


def test_features_lend_to_bugs_when_there_are_no_features():
    issues = [bug(n) for n in range(20, 25)]
    assert started(plan(issues, slots=4, bug_slots=2)) == [20, 21, 22, 23]


def test_bugs_dilshan_reported_go_first():
    office_bug = bug(30)
    office_bug.author = "app/github-actions"
    office_bug.title = "Bug: the office found this"
    office_bug.milestone = ""
    issues = [office_bug, bug(31)]
    assert started(plan(issues, slots=1, bug_slots=1, build_role_bugs=True)) == [31]


def test_role_filed_bugs_are_built_with_the_bug_switch_only():
    issues = [idea(90, title="Bug: face freezes", labels=("bug",)),
              idea(91, title="Feature: louder chime", labels=("feature",))]
    assert started(plan(issues, build_role_bugs=True, slots=8)) == [90]
    assert started(plan(issues, slots=8)) == []
    risky = idea(92, title="Bug: CI fails", labels=("bug",))
    risky.body += "Fix it in .github/workflows/ci.yml.\n"
    assert not office_ticket_ok(risky, OWNER, build_ideas=False, build_role_tickets=False, build_role_bugs=True)


def test_bug_slots_over_the_slot_count_are_clamped():
    issues = [bug(n) for n in range(20, 23)] + [feature(10)]
    assert started(plan(issues, slots=2, bug_slots=5)) == [20, 21]


def test_a_bug_in_progress_uses_its_reserved_share():
    busy = [bug(1, labels=(IN_PROGRESS,)), bug(2, labels=(IN_PROGRESS,))]
    issues = busy + [bug(20), feature(10), feature(11)]
    p = plan(issues, slots=4, bug_slots=2, running={1, 2}, max_open_prs=0)
    assert started(p) == [10, 11]


def test_office_small_label_runs_two_developers():
    assert small_mode([ticket(1)], 8, 2) == (8, 2, "")
    slots, bugs, note = small_mode([ticket(1), ticket(2, labels=[SMALL])], 8, 2)
    assert (slots, bugs) == (2, 1) and "office-small" in note
    assert small_mode([ticket(2, labels=[SMALL])], 1, 0) == (1, 0, "")  # never more than the setting


def test_no_fixed_number_of_developers():
    assert dev_slots("12") == 12
    assert dev_slots("") == 8
    assert dev_slots("0") == NO_FIXED_SLOTS
    assert slots_text(dev_slots("0")) == "no fixed number"
    assert slots_text(12) == "12"


def test_zero_caps_mean_no_limit():
    # Dilshan, 28 Oct: no limits unless he asks. 0 turns the review backlog cap and the daily cap off.
    issues = [ticket(n, area=f"A{n}") for n in range(1, 31)]
    issues += [ticket(n, area=f"R{n}", labels=("in-review",)) for n in range(100, 120)]
    p = plan(issues, slots=dev_slots("0"), max_open=0, daily_cap=0, runs_today=900, max_open_prs=0, max_total_prs=0,
             pr_linked=set(range(100, 120)), open_prs=set(range(200, 220)))
    assert len(started(p)) == 30
    assert not any("Daily cap" in n or "wait for review" in n for n in p.notes)


def test_no_merged_limit_on_our_own_server():
    assert started(plan([ticket(1, area="a")], merged_24h=200, max_merged_24h=0)) == [1]


def test_calm_pace_stops_new_builds_at_the_merged_limit():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    held = plan(issues, merged_24h=45, max_merged_24h=45)
    assert started(held) == [] and any("Calm pace" in n for n in held.notes)
    assert started(plan(issues, merged_24h=44, max_merged_24h=45)) == [1, 2]


# start only what runners can take (#1153)


def run_of(n, status, hour=9):
    return {"displayTitle": f"Office #{n}", "status": status, "conclusion": "",
            "createdAt": f"2026-10-25T{hour:02d}:00:00Z"}


def test_waiting_runs_counts_only_queued_runs_oldest_first():
    # newest first, as `gh run list` returns them: the oldest queued run is named first
    runs = [run_of(5, "completed", 11), run_of(4, "queued", 10), run_of(3, "queued", 9), run_of(2, "in_progress", 8)]
    assert waiting_runs(runs) == ["Office #3", "Office #4"]
    assert waiting_runs([run_of(1, "in_progress")]) == []


def test_runs_held_by_concurrency_or_approval_dont_block_new_tickets():
    # A label event on a ticket being built starts an office.yml run that Gitea holds as `waiting` behind
    # the build, for most of every build. Counting it would stop the office while runners sit idle.
    held = [run_of(1, "in_progress"), run_of(2, "waiting"), run_of(3, "pending"), run_of(4, "requested")]
    assert waiting_runs(held) == []
    assert started(plan([ticket(7, area="a")], waiting_for_runner=waiting_runs(held))) == [7]


# a run for a label no runner has can't stop the office (#1354)

LINUX = {"ubuntu-latest"}


def job(label, status="queued"):
    return {"status": status, "labels": [label]}


def queued_run(n, hour=9):
    return {**run_of(n, "queued", hour), "databaseId": 100 + n}


def office_jobs(label):
    # What Gitea returns for a run stuck at the developer job: done jobs, the queued one, and later ones not ready.
    return [job("ubuntu-latest", "completed"), job(label), {"status": "requested", "labels": []}]


def test_a_macos_run_is_stranded_and_new_tickets_still_start():
    runs = [queued_run(16)]
    stranded = stranded_runs(runs, LINUX, lambda _: office_jobs("macos-latest"))
    assert stranded == {116: ("Office #16", {"macos-latest"})}
    assert waiting_runs(runs, stranded) == []
    assert started(plan([ticket(7, area="a")], waiting_for_runner=waiting_runs(runs, stranded))) == [7]


def test_a_run_a_runner_could_take_still_counts_towards_the_limit():
    jobs = {116: office_jobs("macos-latest"), 117: office_jobs("ubuntu-latest")}
    runs = [queued_run(17, 10), queued_run(16, 9)]
    stranded = stranded_runs(runs, LINUX, jobs.__getitem__)
    assert set(stranded) == {116}
    waiting = waiting_runs(runs, stranded)
    assert waiting == ["Office #17"]
    assert started(plan([ticket(7, area="a")], waiting_for_runner=waiting, max_waiting_runs=1)) == []


def test_one_takeable_queued_job_keeps_the_run_counted():
    assert missing_labels([job("macos-latest"), job("ubuntu-latest")], LINUX) == set()
    assert missing_labels([job("macos-latest"), job("windows-latest")], LINUX) == {"macos-latest", "windows-latest"}


def test_when_in_doubt_a_queued_run_still_counts():
    # jobs unread, a run with no queued job, a job with no labels: the old safe answer, the run holds the queue
    assert stranded_runs([queued_run(16)], LINUX, lambda _: []) == {}
    assert missing_labels([job("macos-latest", "completed")], LINUX) == set()
    assert missing_labels([{"status": "queued", "labels": []}], LINUX) == set()
    assert missing_labels([{"status": "queued"}], LINUX) == set()

    # no known labels (GitHub) or no run id: nothing is judged, and no job list is even read
    def no_read(_):
        raise AssertionError("jobs read")

    assert stranded_runs([queued_run(16)], set(), no_read) == {}
    assert stranded_runs([run_of(16, "queued")], LINUX, no_read) == {}


def test_only_queued_runs_have_their_jobs_read():
    asked = []
    runs = [{**run_of(1, "in_progress"), "databaseId": 1}, {**run_of(2, "waiting"), "databaseId": 2},
            {**run_of(3, "completed"), "databaseId": 3}, queued_run(4)]
    stranded_runs(runs, LINUX, lambda run_id: asked.append(run_id) or [])
    assert asked == [104]


def test_runner_labels_come_from_the_variable_or_the_host():
    assert runner_labels("ubuntu-latest, macos-latest,", True) == {"ubuntu-latest", "macos-latest"}
    assert runner_labels("macos-latest", False) == {"macos-latest"}
    assert runner_labels("", True) == set(SELF_HOSTED_RUNNER_LABELS)
    assert "macos-latest" not in runner_labels(None, True)
    assert runner_labels(None, False) == set() and runner_labels(" , ", False) == set()


def test_a_macos_runner_listed_in_the_variable_counts_again():
    labels = runner_labels("ubuntu-latest,macos-latest", True)
    assert stranded_runs([queued_run(16)], labels, lambda _: office_jobs("macos-latest")) == {}


def test_the_run_log_names_every_skipped_run():
    assert stranded_note({}) == ""
    one = stranded_note({116: ("Office #16", {"macos-latest"})})
    assert one.startswith("Skipped 1 office run no runner can take: Office #16 (macos-latest). New tickets still start")
    many = stranded_note({930: ("Office #930", {"macos-latest"}), 16: ("Office #16", {"macos-latest", "gpu"}),
                          7: ("", {"gpu"})})
    assert "Skipped 3 office runs no runner can take: run 7 (gpu), Office #16 (gpu, macos-latest), Office #930" in many


def test_jobs_that_cant_be_read_leave_the_run_counted(monkeypatch):
    import json
    import subprocess

    from scripts import office_manager

    def fails(*_):
        raise subprocess.CalledProcessError(1, "gh", stderr="boom")

    monkeypatch.setattr(office_manager, "gh", fails)
    assert run_jobs("arvex/ARVEX", 16) == []
    monkeypatch.setattr(office_manager, "gh", lambda *_: "not json")
    assert run_jobs("arvex/ARVEX", 16) == []
    monkeypatch.setattr(office_manager, "gh", lambda *a: json.dumps({"jobs": [job(a[1])]}))
    assert run_jobs("arvex/ARVEX", 16) == [job("repos/arvex/ARVEX/actions/runs/16/jobs")]


def test_a_short_runner_queue_does_not_stop_new_tickets():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    p = plan(issues, slots=5, waiting_for_runner=["Office #3"])
    assert started(p) == [1, 2]
    assert "1 office run waits for a runner (oldest: Office #3); new tickets still start (limit 25)." in p.notes
    two = plan(issues, waiting_for_runner=["Office #3", "Office #4"]).notes
    assert "2 office runs wait for a runner (oldest: Office #3); new tickets still start (limit 25)." in two
    assert "1 office run waits for a runner; new tickets still start (limit 25)." in plan(
        issues, waiting_for_runner=[""]).notes


def test_nothing_starts_once_the_runner_queue_reaches_the_limit():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    p = plan(issues, waiting_for_runner=["Office #3"] * 25)
    assert started(p) == [] and p.free_slots == 0
    assert "25 office runs wait for a runner (oldest: Office #3); not starting more (limit 25)." in p.notes
    assert started(plan(issues, waiting_for_runner=["Office #3"] * 40)) == []
    assert started(plan(issues, waiting_for_runner=["Office #3"] * 2, max_waiting_runs=2)) == []


def test_starts_fill_the_runner_queue_only_up_to_the_limit():
    issues = [ticket(1, area="a"), ticket(2, area="b"), ticket(3, area="c")]
    p = plan(issues, waiting_for_runner=["Office #9"] * 23)
    assert started(p) == [1, 2] and p.free_slots == 2


def test_a_runner_queue_limit_of_zero_means_no_limit():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    p = plan(issues, waiting_for_runner=["Office #3"] * 40, max_waiting_runs=0)
    assert started(p) == [1, 2]
    assert ("40 office runs wait for a runner (oldest: Office #3); no limit is set, so new tickets still start."
            in p.notes)


def test_waiting_limit_reads_the_setting():
    assert waiting_limit(None) == waiting_limit("") == waiting_limit("  ") == 25
    assert waiting_limit("many") == 25  # a typo must not stop every ticket start
    assert waiting_limit("10") == 10
    assert waiting_limit("0") == 0


def test_a_short_runner_queue_leaves_every_other_stop_in_place():
    issues = [ticket(1, area="a"), ticket(2, area="b")]
    waiting = {"waiting_for_runner": ["Office #3"]}
    assert started(plan(issues + [ticket(9, labels={PAUSED})], **waiting)) == []
    assert started(plan(issues, over_budget="Over budget.", **waiting)) == []
    assert started(plan(issues, probe=True, **waiting)) == [1]


def test_an_empty_queue_starts_tickets_and_high_priority_goes_first():
    issues = [ticket(1, area="a"), ticket(2, area="b", labels={PRIORITY}), ticket(3, area="c")]
    p = plan(issues, slots=2, waiting_for_runner=[])
    assert started(p) == [2, 1]
    assert not any("runner" in n for n in p.notes)


def test_a_queued_ticket_keeps_its_slot_and_is_not_started_twice():
    issues = [ticket(1, area="a", labels={IN_PROGRESS}), ticket(2, area="b")]
    assert started(plan(issues, running={1}, slots=5, waiting_for_runner=["Office #1"])) == [2]
    assert started(plan(issues, running={1}, slots=5)) == [2]  # queue empty: only the new ticket starts


def test_a_runner_wait_does_not_lift_other_stops():
    p = plan([ticket(1, labels={PAUSED})], waiting_for_runner=["Office #1"])
    assert started(p) == [] and p.paused


def test_growth_role_follows_the_ticket_kind():
    def kind(title, body=""):
        return growth_role(Ticket(1, title, body, OWNER))

    assert kind("Earning: Fiverr gig kit") == "seo-listing-specialist"
    assert kind("Earning: Gumroad product listings") == "seo-listing-specialist"
    assert kind("Earning: Upwork proposal pack") == "sales-proposal-writer"
    assert kind("Earning: cold outreach to agencies") == "sales-proposal-writer"
    assert kind("Earning: YouTube Shorts for Byte") == "content-creator"
    assert kind("Earning: pricing for the three tiers") == "finance-pricing-analyst"
    assert kind("Earning: weekly report", "Turn it into a shop page.") == "seo-listing-specialist"  # body next
    assert kind("Earning: weekly report") == "marketing-manager"
    assert set(GROWTH_ROLES) >= {"seo-listing-specialist", "sales-proposal-writer", "content-creator",
                                 "finance-pricing-analyst", "marketing-manager", "copywriter"}


def test_growth_handover_picks_built_earning_tickets_without_a_growth_role():
    def earning(number, title, labels=("earning",), milestone="Earning"):
        return Ticket(number, title, "", OWNER, set(labels), milestone)

    tickets = [
        earning(5, "Fiverr gig kit"),                                                # merged PR
        earning(3, "Upwork proposal pack", labels={KIT_BUILT}),                      # kit built
        earning(4, "YouTube shorts", labels={"earning", "role: content-creator"}),  # already handed over
        earning(6, "Pricing sheet"),                                                 # not built yet
        earning(7, "Gig kit", milestone="Phase 2"),                                  # not an Earning ticket
        earning(10, "HQ: wire the VIDEOS card", labels={"feature"}),                 # an HQ ticket, no earning label
        earning(11, "Bug: the shop page breaks", labels={"earning", "bug"}),         # a bug fix
        earning(8, "Shop banner"),
        earning(9, "Newsletter"),
    ]
    merged = {4, 5, 7, 8, 9, 10, 11}
    handed, waits = growth_handover(tickets, merged, {"Earning"}, 3)
    assert [(t.number, role) for t, role in handed] == [
        (3, "sales-proposal-writer"), (5, "seo-listing-specialist"), (8, "seo-listing-specialist")]
    assert [t.number for t in waits] == [9]
    # Off with no listed milestone or 0 slots; a typo in OFFICE_GROWTH_SLOTS is the default 3.
    assert growth_handover(tickets, merged, set(), 3) == ([], [])
    assert [t.number for t in growth_handover(tickets, merged, {"Earning"}, 0)[1]] == [3, 5, 8, 9]
    assert (growth_slots(None), growth_slots(""), growth_slots("x"), growth_slots("1")) == (3, 3, 3, 1)


def test_a_kit_built_ticket_is_never_rebuilt():
    assert started(plan([ticket(1, labels={KIT_BUILT}), ticket(2, area="Web")])) == [2]


def test_growth_handover_takes_earning_tickets_closed_in_the_last_14_days():
    def closed(number, title, days_ago, labels=("earning",)):
        return Ticket(number, title, "", OWNER, set(labels), "Earning", closed_at=NOW - timedelta(days=days_ago))

    tickets = [
        closed(20, "Fiverr gig kit", 1),
        closed(21, "Shorts pipeline", 14),                                       # exactly at the cutoff: in
        closed(22, "Upwork proposal pack", 14.01),                               # just past the cutoff: out
        closed(23, "Pricing sheet", 2),                                          # closed, but no merged PR
        closed(24, "Gumroad product", 3, labels={"earning", KIT_BUILT}),         # kit-built alone isn't enough
        closed(25, "Payhip shop", 3, labels={"earning", "role: seo-listing-specialist"}),  # already handed
        Ticket(30, "Payhip shop", "", OWNER, {"earning"}, "Earning"),            # open, merged PR
    ]
    merged = {20, 21, 22, 25, 30}
    handed, waits = growth_handover(tickets, merged, {"Earning"}, 3, NOW)
    assert [(t.number, role) for t, role in handed] == [
        (20, "seo-listing-specialist"), (21, "content-creator"), (30, "seo-listing-specialist")]
    assert waits == []
    # Oldest first across open and closed, with the same slots.
    assert [t.number for t, _ in growth_handover(tickets, merged, {"Earning"}, 1, NOW)[0]] == [20]
    # Without a clock no closed ticket counts.
    assert [t.number for t, _ in growth_handover(tickets, merged, {"Earning"}, 3)[0]] == [30]


def test_closed_at_is_read_from_gh_json():
    t = ticket_from_gh({"number": 1, "closedAt": "2026-11-01T10:00:00Z"})
    assert t.closed_at == datetime(2026, 11, 1, 10, tzinfo=timezone.utc)
    assert ticket_from_gh({"number": 2, "closedAt": None}).closed_at is None


def test_the_manager_marks_p1_epics_and_hq_tickets_opus():
    def ticket(title, *labels):
        return Ticket(number=1, title=title, body="", author="dilshan", labels=set(labels))
    for title in ("[P1] Office models", "[p1] x", "HQ: MAP shows OFF", "HQ CARDS: real data", "[P2] HQ: charts",
                  "Epic: phase 2"):
        assert wants_opus(ticket(title)), title
    assert wants_opus(ticket("Big plan", "epic"))
    assert not wants_opus(ticket("[P1] already marked", "opus"))
    for title in ("Bug: a small thing", "Earning: HQ of a shop", "[P2] Docs", "HQs are nice", "Epicurean recipes"):
        assert not wants_opus(ticket(title)), title


def manager_dry_run(monkeypatch, capsys, *, open_issues, closed=(), runs=(), events=None, waiting_limit_env=None,
                    closed_prs=(), dry=True, calls=None, fail=None, errors=None, open_prs=(), plan_file=None):
    """main() --dry-run with every gh call answered here. Returns the run log, and the tickets whose events it read.
    Every gh call's arguments go into `calls` when given. A call that `fail` returns True for fails like gh.
    The run's stderr goes into `errors` when given. open_prs answer every open PR list (with their files).
    plan_file, when given, is where the manager writes its plan (OFFICE_PLAN_FILE)."""
    import json
    import subprocess

    from scripts import office_manager

    read = []

    def fake(*args):
        if calls is not None:
            calls.append(args)
        if fail is not None and fail(args):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh failed")
        if args[:2] == ("issue", "list"):
            return json.dumps(list(closed) if "closed" in args else list(open_issues))
        if args[:2] == ("run", "list"):
            return json.dumps(list(runs))
        if args[:2] == ("pr", "list") and "closed" in args:
            return json.dumps(list(closed_prs))
        if args[:2] == ("pr", "list") and "open" in args:
            return json.dumps(list(open_prs))
        if calls is not None and args[0] == "issue" and args[1] in ("edit", "comment"):
            return ""
        if args[0] == "api" and args[-1].endswith("/events"):
            number = int(args[-1].split("/")[-2])
            read.append(number)
            return json.dumps([(events or {}).get(number, [])])
        if args[0] == "api" and args[-1].endswith("/jobs"):
            return json.dumps({"jobs": []})
        return "[]"

    monkeypatch.setattr(office_manager, "gh", fake)
    clock = type("Clock", (datetime,), {"now": classmethod(lambda cls, tz=None: NOW)})
    monkeypatch.setattr(office_manager, "datetime", clock)
    monkeypatch.setattr("sys.argv", ["office_manager.py", *(["--dry-run"] if dry else [])])
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setenv("OFFICE_OWNER", OWNER)
    monkeypatch.setenv("OFFICE_SLOTS", "0")
    monkeypatch.setenv("OFFICE_MAX_OPEN", "0")
    monkeypatch.setenv("OFFICE_MAX_OPEN_PRS", "0")
    monkeypatch.setenv("OFFICE_DAILY_CAP", "0")
    monkeypatch.setenv("OFFICE_PAUSE_HOURS", "0.25")
    monkeypatch.setenv("OFFICE_MILESTONES", "Phase 2")
    monkeypatch.delenv("OFFICE_QUIET_HOURS", raising=False)
    if plan_file is None:
        monkeypatch.delenv("OFFICE_PLAN_FILE", raising=False)
    else:
        monkeypatch.setenv("OFFICE_PLAN_FILE", str(plan_file))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    if waiting_limit_env is None:
        monkeypatch.delenv("OFFICE_MAX_WAITING_RUNS", raising=False)
    else:
        monkeypatch.setenv("OFFICE_MAX_WAITING_RUNS", waiting_limit_env)
    assert office_manager.main() == 0
    captured = capsys.readouterr()
    if errors is not None:
        errors.append(captured.err)
    return captured.out, read


def gh_issue(number, labels=(), area="a", updated=NOW - timedelta(minutes=10)):
    stamp = updated.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"number": number, "title": f"Ticket {number}", "body": f"area: **{area}**.", "author": {"login": OWNER},
            "labels": [{"name": name} for name in labels], "milestone": {"title": "Phase 2"},
            "updatedAt": stamp, "createdAt": stamp}


def test_the_manager_starts_tickets_after_a_persons_pause_came_off(monkeypatch, capsys):
    # 6 Nov replayed: four runs stopped during a pause on a ticket that is closed now, and one ticket still building.
    removed = NOW - timedelta(minutes=30)
    pause = [pause_event("labeled", "arvex-bot", NOW - timedelta(hours=2)),
             pause_event("unlabeled", "arvex-bot", removed)]
    out, _ = manager_dry_run(
        monkeypatch, capsys,
        open_issues=[gh_issue(1), gh_issue(2, area="b"), gh_issue(3, {QUEUE, IN_PROGRESS}, area="c")],
        closed=[gh_issue(1366)], events={1366: pause},
        runs=[{**office_run(5, None, "in_progress"), "displayTitle": "Office #3"}, office_run(40), office_run(45),
              office_run(50), office_run(55)])
    assert "Start: #1" in out and "Start: #2" in out
    assert "usage pause" not in out.lower()
    assert f"A person lifted a pause at {removed:%Y-%m-%d %H:%M} UTC" in out


def test_the_manager_keeps_the_one_ticket_check_without_a_persons_lift(monkeypatch, capsys):
    out, _ = manager_dry_run(
        monkeypatch, capsys,
        open_issues=[gh_issue(1), gh_issue(2, area="b"), gh_issue(3, {QUEUE, IN_PROGRESS}, area="c")],
        runs=[{**office_run(5, None, "in_progress"), "displayTitle": "Office #3"}, office_run(40), office_run(45),
              office_run(50), office_run(55)])
    assert "A usage pause is over, but a ticket is already running; waiting for it." in out
    assert "Start: #" not in out


def test_the_manager_leaves_a_bot_labelled_pause_on_a_ticket_alone(monkeypatch, capsys):
    added = [pause_event("labeled", "arvex-bot", NOW - timedelta(hours=1))]
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1366, {PAUSED}), gh_issue(1)],
                             events={1366: added})
    assert "Usage pause over" not in out
    assert "Paused: an issue has the office-paused label." in out
    assert "Start: #" not in out


def test_the_manager_still_lifts_a_usage_pause_on_the_ops_issue(monkeypatch, capsys):
    added = [pause_event("labeled", "arvex-bot", NOW - timedelta(hours=1))]
    out, _ = manager_dry_run(monkeypatch, capsys,
                             open_issues=[gh_issue(900, {PAUSED, OFFICE_OPS}), gh_issue(1), gh_issue(2, area="b")],
                             events={900: added})
    assert "Usage pause over, lifting office-paused on #900" in out
    assert "A usage pause is over: starting one ticket to check Claude works again." in out
    assert out.count("Start: #") == 1


def test_the_manager_reads_no_extra_events_while_the_breaker_is_quiet(monkeypatch, capsys):
    _, read = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], closed=[gh_issue(1366)],
                              runs=[office_run(40, "success")])
    assert read == []


def test_the_manager_passes_the_waiting_limit_on(monkeypatch, capsys):
    queued = [office_run(m, None, "queued") for m in (10, 11)]
    held, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], runs=queued, waiting_limit_env="2")
    assert "2 office runs wait for a runner (oldest: Office #11); not starting more (limit 2)." in held
    assert "Start: #" not in held
    runs_on, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], runs=queued)
    assert "new tickets still start (limit 25)." in runs_on and "Start: #1" in runs_on


def closed_pr(number, body, hours_ago=3, merged=False):
    stamp = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"number": number, "body": body, "closedAt": stamp, "mergedAt": stamp if merged else None}


def released(issues, closed, open_prs=(), merged=()):
    return [t.number for t in orphans_to_release(issues, open_prs=list(open_prs), closed_prs=list(closed),
                                                 merged_prs=list(merged), now=NOW)]


def test_an_in_review_ticket_whose_pr_was_closed_unmerged_is_released():
    assert released([ticket(7, labels=(IN_REVIEW,))], [closed_pr(70, "Closes #7")]) == [7]


def test_a_pr_closed_less_than_an_hour_ago_is_left_alone():
    assert released([ticket(7, labels=(IN_REVIEW,))], [closed_pr(70, "Closes #7", hours_ago=0.5)]) == []


def test_a_ticket_a_pr_body_says_was_replaced_is_left_alone():
    issues = [ticket(7, labels=(IN_REVIEW,))]
    assert released(issues, [closed_pr(70, "Closes #7"), closed_pr(71, "Replaces #70, Closes #8")]) == []
    assert released(issues, [closed_pr(70, "Closes #7")], open_prs=[{"number": 72, "body": "supersedes PR #70"}]) == []


def test_a_later_open_or_merged_pr_for_the_ticket_holds_it():
    issues = [ticket(7, labels=(IN_REVIEW,))]
    assert released(issues, [closed_pr(70, "Closes #7")], open_prs=[{"number": 80, "body": "Closes #7"}]) == []
    assert released(issues, [closed_pr(70, "Closes #7")], merged=[{"number": 80, "body": "Fixes #7"}]) == []


def test_a_merged_pr_is_never_a_release():
    assert released([ticket(7, labels=(IN_REVIEW,))], [closed_pr(70, "Closes #7", merged=True)]) == []


def test_other_hold_labels_and_no_pr_history_are_not_touched():
    for hold in ("blocked", "needs-info", "epic", "wontfix", IN_PROGRESS):
        assert released([ticket(7, labels=(IN_REVIEW, hold))], [closed_pr(70, "Closes #7")]) == [], hold
    assert released([ticket(7, labels=(IN_REVIEW,))], []) == []
    assert released([ticket(7)], [closed_pr(70, "Closes #7")]) == []  # not in review


# in-review went on 2 hours ago: the release counts the hour from the label event (#2274), not the last update.
IN_REVIEW_2H = {7: [{"event": "labeled", "label": {"name": IN_REVIEW}, "actor": {"login": "arvex-bot"},
                     "created_at": (NOW - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")}]}


def test_the_release_runs_once(monkeypatch, capsys):
    calls = []
    prs = [closed_pr(70, "Closes #7")]
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})], closed_prs=prs,
                             dry=False, calls=calls, events=IN_REVIEW_2H)
    assert "Released: #7" in out and "Start: #7" in out
    comments = [c for c in calls if c[1] == "comment"]
    assert len(comments) == 1 and comments[0][2] == "7" and comments[0][-1].startswith("### engineering-manager")
    assert any(c[1] == "edit" and "--remove-label" in c and IN_REVIEW in c for c in calls)
    # The next run sees the label gone: nothing is released and no comment is posted.
    calls.clear()
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7)], closed_prs=prs, dry=False, calls=calls)
    assert "Released" not in out and not [c for c in calls if c[1] == "comment"]


def test_a_ticket_whose_label_removal_fails_is_not_started(monkeypatch, capsys):
    calls, errors = [], []
    manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})],
                    closed_prs=[closed_pr(70, "Closes #7")], dry=False, calls=calls, errors=errors,
                    fail=lambda a: a[:2] == ("issue", "edit") and IN_REVIEW in a, events=IN_REVIEW_2H)
    assert "Could not remove in-review from #7" in errors[0] and "Not starting #7" in errors[0]
    assert not [c for c in calls if c[1] == "comment"]  # no release comment
    assert not [c for c in calls if c[:2] == ("workflow", "run")]  # not started either


def test_a_failed_release_comment_still_releases_and_says_which_step(monkeypatch, capsys):
    calls, errors = [], []
    manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})],
                    closed_prs=[closed_pr(70, "Closes #7")], dry=False, calls=calls, errors=errors,
                    fail=lambda a: a[:2] == ("issue", "comment"), events=IN_REVIEW_2H)
    assert "Released #7 but could not comment on it" in errors[0]
    assert [c for c in calls if c[:2] == ("workflow", "run") and "issue_number=7" in c]


def test_the_digest_notes_when_the_closed_pr_read_is_capped(monkeypatch, capsys):
    from scripts.office_manager import CLOSED_PR_LIMIT

    many = [closed_pr(1000 + n, "unrelated") for n in range(CLOSED_PR_LIMIT)]
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], closed_prs=many)
    assert f"Read only the newest {CLOSED_PR_LIMIT} closed PRs" in out
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], closed_prs=many[:5])
    assert "Read only the newest" not in out


def test_a_dry_run_changes_nothing_and_a_recent_close_only_notes(monkeypatch, capsys):
    calls = []
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})],
                             closed_prs=[closed_pr(70, "Closes #7", hours_ago=0.2)], calls=calls)
    assert "Released" not in out and "#7 is in-review but has no open PR" in out
    assert not [c for c in calls if c[:2] in (("issue", "edit"), ("issue", "comment"))]


def test_the_digest_counts_idle_slots_while_tickets_wait():
    assert idle_line(3, 0, 5, 16) == "3 slots idle, 5 tickets queued"
    assert idle_line(1, 0, 1, 16) == "1 slot idle, 1 ticket queued"
    assert idle_line(3, 3, 5, 16) == ""  # every idle slot gets a ticket
    assert idle_line(0, 0, 5, 16) == ""  # no slot idle
    assert idle_line(3, 0, 0, 16) == ""  # nothing waits
    assert idle_line(1000, 0, 5, NO_FIXED_SLOTS) == ""  # no fixed slots: idle means nothing


def test_the_manager_skips_the_merged_search_on_our_own_server(monkeypatch, capsys):
    monkeypatch.setenv("OFFICE_HOST_SELF_HOSTED", "1")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gitea-host.example-tailnet.ts.net:8443")  # a made-up tailnet
    calls = []
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], calls=calls)
    # The growth hand-over (on while OFFICE_MILESTONES is set, #1593) searches the last 14 days: not this check.
    day_ago = (NOW - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert not any(a == f"merged:>={day_ago}" for c in calls for a in c)
    assert "Merged in 24 hours: 0/no cap, own server (platform safety)." in out


def test_the_manager_still_counts_merges_under_the_cap(monkeypatch, capsys):
    monkeypatch.delenv("OFFICE_HOST_SELF_HOSTED", raising=False)
    monkeypatch.delenv("MERGED_PER_DAY", raising=False)
    calls = []
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(1)], calls=calls)
    assert any(a.startswith("merged:>=") for c in calls for a in c)
    assert "Merged in 24 hours: 0/45 (platform safety)." in out
