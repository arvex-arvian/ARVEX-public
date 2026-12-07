import json
import os
from datetime import datetime, timedelta, timezone

import pytest

import scripts.office_dashboard as dash
from scripts.office_dashboard import (
    PLAN_READING,
    build,
    earning_tracks,
    events,
    failures,
    jobs_by_hour,
    merge_history,
    nice,
    parse_eta,
    plan_from_file,
    plan_used,
    read_history,
    role_of,
    slowdowns,
    snapshot,
    spend,
    stage_of,
    tickets,
    week_start,
    working_now,
    write_atomic,
)

NOW = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)  # Tue 27 Oct, 9:00pm in Melbourne
OPENED = NOW - timedelta(days=1)


def issue(number, labels=(), body="", **extra):
    return {"number": number, "title": f"Ticket {number}", "html_url": f"https://x/issues/{number}", "body": body,
            "labels": [{"name": n} for n in labels], "created_at": OPENED.isoformat(),
            "updated_at": NOW.isoformat(), **extra}


def test_role_of_names_claude_jobs_and_skips_robot_steps():
    assert role_of("review / code-reviewer") == ("Code reviewer", "Checking")
    assert role_of("developer") == ("Developer", "Building")
    assert role_of("solution-architect") == ("Solution architect", "Planning")
    assert role_of("review / qa-tester (3.12)") == ("QA tester", "Checking")
    assert role_of("dispatch") is None
    assert role_of("test (ubuntu-latest, 3.11)") is None


def test_nice_keeps_short_words_upper_case():
    assert nice("ai-engineer") == "AI engineer"
    assert nice("ios-developer") == "iOS developer"


def test_parse_eta_dates_and_spans():
    text, eta = parse_eta("**Size:** M · **ETA:** 2026-10-31 · **Owner role:** developer", OPENED)
    assert text == "2026-10-31"
    assert eta == datetime(2026, 10, 31, 12, 59, tzinfo=timezone.utc)  # 11:59pm in Melbourne
    text, eta = parse_eta("Size: S. ETA: 1 day. Owner role: ai-engineer", OPENED)
    assert text.startswith("1 day") and eta == OPENED + timedelta(days=1)
    assert parse_eta("**ETA:** 30 minutes for Dilshan to check.", OPENED)[1] == OPENED + timedelta(minutes=30)
    assert parse_eta("No date here", OPENED) == ("", None)
    assert parse_eta("| ETA | |", OPENED) == ("", None)
    # A date that doesn't exist never stops the dashboard; a later real ETA line still counts.
    assert parse_eta("ETA: 2026-02-30", OPENED) == ("2026-02-30", None)
    assert parse_eta("See the ETA chart.\n**ETA:** 2026-10-31", OPENED)[0] == "2026-10-31"
    assert parse_eta("See the ETA chart.", OPENED) == ("chart", None)


def test_week_starts_monday_10am_melbourne():
    assert week_start(NOW) == datetime(2026, 10, 25, 23, 0, tzinfo=timezone.utc)
    # Monday 9am in Melbourne is still last week.
    assert week_start(datetime(2026, 10, 25, 22, 0, tzinfo=timezone.utc)) == datetime(2026, 10, 18, 23, 0,
                                                                                       tzinfo=timezone.utc)


def test_spend_windows_and_groups():
    arts = [
        {"name": "office-cost-300c-1-1-backend-developer-abc123", "created_at": "2026-10-27T09:30:00Z"},
        {"name": "office-cost-100c-2-1-approver-abc124", "created_at": "2026-10-27T02:00:00Z"},
        {"name": "office-cost-999c-3-1-approver-abc125", "created_at": "2026-10-20T02:00:00Z"},  # older than a week
        {"name": "github-pages", "created_at": "2026-10-27T09:30:00Z"},
    ]
    s = spend(arts, NOW, {"budget_week": 1600})
    assert s["last_5h"] == 3.0
    assert s["today"] == 4.0  # Melbourne day began 13:00 UTC on the 26th
    assert s["rolling_7d"] == 4.0
    assert s["by_group_24h"] == {"Building": 3.0, "Checking": 1.0}
    assert s["week_reset"] == "Mon 26 Oct, 10:00am"
    # The last bar is the hour now under way; 9:30 UTC is the hour before it.
    assert s["by_hour"][-2]["usd"] == 3.0 and len(s["by_hour"]) == 24
    hours = jobs_by_hour(arts, NOW)
    assert hours[-2] == {"hour": "8pm", "Building": 1, "Checking": 0, "Planning": 0}


def test_working_now_and_ticket_stages():
    runs = [{"id": 1, "name": "Office #12", "display_title": "Office #12", "status": "in_progress",
             "created_at": "2026-10-27T09:40:00Z", "html_url": "https://x/runs/1"},
            {"id": 2, "name": "Review desk on PR #50", "display_title": "Review desk on PR #50",
             "status": "in_progress",
             "created_at": "2026-10-27T09:50:00Z", "html_url": "https://x/runs/2"},
            {"id": 3, "name": "CI", "display_title": "CI", "status": "in_progress",
             "created_at": "2026-10-27T09:50:00Z"}]
    jobs = {1: [{"name": "developer", "status": "in_progress", "started_at": "2026-10-27T09:45:00Z"},
                {"name": "dispatch", "status": "completed"}],
            2: [{"name": "review / approver", "status": "in_progress", "started_at": "2026-10-27T09:55:00Z"}],
            3: [{"name": "test (ubuntu-latest, 3.11)", "status": "in_progress"}]}
    live = working_now(runs, jobs, NOW)
    assert [(w["role"], w["ref"], w["minutes"]) for w in live] == [("Developer", 12, 15), ("Approver", 50, 5)]
    prs = [{"number": 50, "body": "Closes #13"}]
    board = tickets([issue(12, ["dev: Ava"], "ETA: 2026-10-26"), issue(13), issue(14, ["needs-info"]),
                     issue(15, ["epic"]), issue(16, ["office-failed"])], prs, live, NOW)
    by = {t["number"]: t for t in board}
    assert by[12]["stage"] == "Working now" and by[12]["dev"] == "Ava" and by[12]["overdue"]
    assert by[13]["stage"] == "Working now" and by[13]["working"] == ["Approver"] and by[13]["pr"] == 50
    assert by[14]["stage"] == "Blocked"
    assert by[16]["stage"] == "Failed"
    assert 15 not in by  # epics have their own section


def test_a_due_date_counted_from_a_relative_eta_can_pass():
    board = tickets([issue(20, body="ETA: 1 hour")], [], [], NOW)
    assert board[0]["eta"] and board[0]["overdue"]


def test_stage_of_order():
    assert stage_of({"in-review"}, False, False) == "In review"
    assert stage_of(set(), False, True) == "In review"
    assert stage_of({"in-progress"}, False, False) == "In progress"
    assert stage_of(set(), False, False) == "Waiting"


def test_failures_group_one_row_per_pr():
    title, at = "Fix the thing (#9)", "2026-10-27T09:00:00Z"
    runs = [{"name": "CI", "display_title": title, "html_url": "u1", "created_at": at},
            {"name": "Security", "display_title": title, "html_url": "u2", "created_at": at}]
    assert failures(runs) == [{"title": "Fix the thing (#9)", "workflows": ["CI", "Security"], "url": "u1",
                               "when": "Tue 27 Oct, 8:00pm"}]


def test_build_puts_it_together():
    epic = issue(853, ["epic"], sub_issues_summary={"total": 4, "completed": 1})
    pr = {"number": 7, "title": "PR", "html_url": "u", "body": "Closes #1", "labels": [{"name": "merge-conflict"}],
          "created_at": "2026-10-27T08:00:00Z", "user": {"login": "bot"}}
    merged = {"number": 6, "title": "Merged", "html_url": "u", "merged_at": "2026-10-27T09:00:00Z"}
    data = build(issues=[issue(1, ["office-paused"]), epic], prs=[pr], closed_prs=[merged],
                 closed_issues=[], runs=[], failed=[], jobs={}, artifacts=[], settings={"repo": "o/r"}, now=NOW)
    assert data["settings"]["paused"] is True
    assert data["prs"][0]["state"] == "Merge conflict" and data["prs"][0]["closes"] == [1]
    assert [p["number"] for p in data["merged_today"]] == [6]
    assert data["merged_by_day"][-1] == {"day": "Tue 27", "count": 1}
    assert data["epics"][0] == {"number": 853, "title": "Ticket 853", "url": "https://x/issues/853", "done": 1,
                                "total": 4, "earning": True, "eta": "Fri 30 Oct"}
    assert data["closed_recent"] == []


def closed(number, at, labels=(), **extra):
    return issue(number, labels, closed_at=at.isoformat(), state="closed", **extra)


def test_closed_recent_keeps_the_last_7_days_of_tickets_newest_first():
    rows = [closed(1, NOW - timedelta(days=3)), closed(2, NOW - timedelta(hours=1), ["bug"]),
            closed(3, NOW - timedelta(days=7) + timedelta(minutes=1)),  # just inside the window
            closed(4, NOW - timedelta(days=7) - timedelta(minutes=1)),  # just outside
            closed(5, NOW - timedelta(days=8)), closed(6, NOW - timedelta(days=20)),
            closed(7, NOW - timedelta(hours=2), pull_request={"merged": True}),  # the PR that closed #2
            closed(8, NOW - timedelta(hours=3), pull_request={}),  # a PR with no ticket
            issue(9)]  # no close time
    data = build(issues=[], prs=[], closed_prs=[], closed_issues=rows, runs=[], failed=[], jobs={}, artifacts=[],
                 settings={}, now=NOW)
    done = data["closed_recent"]
    assert [d["number"] for d in done] == [2, 1, 3]
    assert done[0] == {"number": 2, "title": "Ticket 2", "url": "https://x/issues/2", "closed": "Tue 27 Oct, 8:00pm",
                       "day": "Tue 27 Oct", "kind": "Bug"}
    assert [d["day"] for d in done] == ["Tue 27 Oct", "Sat 24 Oct", "Tue 20 Oct"]
    assert done[1]["kind"] == "Feature"


def test_closed_recent_counts_a_ticket_listed_twice_once():
    twice = [closed(1, NOW - timedelta(days=1)), closed(1, NOW - timedelta(days=1))]  # pages overlap
    data = build(issues=[], prs=[], closed_prs=[], closed_issues=twice, runs=[], failed=[], jobs={}, artifacts=[],
                 settings={}, now=NOW)
    assert [d["number"] for d in data["closed_recent"]] == [1]


def test_history_keeps_saved_slots_and_recounts_the_last_day():
    old_slot = (NOW - timedelta(days=3)).strftime("%Y-%m-%dT%H:00Z")
    recent = (NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:00Z")
    old = {"snapshots": [{"t": "2026-10-20T09:00:00Z", "building": 1}],
           "events": {"jobs": {old_slot: {"Building": [5, 2.5]}, recent: {"Building": [9, 9.0]}},
                      "pr_merged": {"7": "2026-10-25T01:00:00Z"}, "failed": {}},
           "covers": {"jobs": "2026-10-20T00:00:00Z"}}
    art = {"name": "office-cost-150c-1-1-developer-abc123", "created_at": (NOW - timedelta(hours=1)).isoformat()}
    found = events(issues=[], prs=[], closed_prs=[{"number": 8, "created_at": OPENED.isoformat(),
                                                   "merged_at": NOW.isoformat()}],
                   closed_issues=[], failed=[], artifacts=[art], releases=[])
    snap = {"t": "2026-10-27T10:00:00Z", "building": 2}
    out = merge_history(old, found, snap, NOW, {"jobs": NOW - timedelta(days=8), "prs": NOW})
    assert out["events"]["jobs"][old_slot] == {"Building": [5, 2.5]}  # kept, GitHub may have dropped it
    assert out["events"]["jobs"][recent] == {"Building": [1, 1.5]}  # recounted from GitHub
    assert out["events"]["pr_merged"] == {"7": "2026-10-25T01:00:00Z", "8": "2026-10-27T10:00:00Z"}
    assert [s["t"] for s in out["snapshots"]] == ["2026-10-20T09:00:00Z", "2026-10-27T10:00:00Z"]
    assert out["covers"] == {"jobs": "2026-10-19T10:00:00Z", "prs": "2026-10-27T10:00:00Z"}


def test_history_trims_to_30_days_and_thins_old_snapshots_to_one_an_hour():
    snaps = [{"t": (NOW - timedelta(days=5, minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")} for m in (50, 40, 30, 20)]
    snaps.insert(0, {"t": (NOW - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    old = {"snapshots": snaps, "events": {"pr_merged": {"1": "2026-09-01T00:00:00Z"}}}
    out = merge_history(old, {"pr_merged": {}}, {"t": "2026-10-27T10:00:00Z"}, NOW, {})
    # The 40-day-old one is gone; the four from 5 days ago share an hour, so one stays.
    assert [s["t"] for s in out["snapshots"]] == ["2026-10-22T09:10:00Z", "2026-10-27T10:00:00Z"]
    assert out["events"]["pr_merged"] == {}


def test_failures_count_once_per_title_per_quarter_hour():
    t = NOW.isoformat()
    runs = [{"display_title": "PR #5", "name": "CI", "updated_at": t},
            {"display_title": "PR #5", "name": "Security", "updated_at": t},
            {"display_title": "PR #6", "name": "CI", "updated_at": t}]
    found = events(issues=[], prs=[], closed_prs=[], closed_issues=[], failed=runs, artifacts=[], releases=[])
    assert found["failed"] == {"2026-10-27T10:00Z": 2}


def test_history_recounts_from_the_fresh_boundary_and_skips_bad_saved_entries():
    fresh = (NOW - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%MZ")
    before = (NOW - timedelta(hours=24, minutes=15)).strftime("%Y-%m-%dT%H:%MZ")
    old = {"snapshots": [{"t": "not a time"}],
           "events": {"failed": {fresh: 4, before: 3, "garbage": 1}, "pr_merged": {"1": "nope"}}}
    out = merge_history(old, {"failed": {fresh: 1, before: 9}, "pr_merged": {}}, {"t": "2026-10-27T10:00:00Z"},
                        NOW, {})
    assert out["events"]["failed"] == {fresh: 1, before: 3}  # GitHub recounts the last day only
    assert out["events"]["pr_merged"] == {}
    assert [s["t"] for s in out["snapshots"]] == ["2026-10-27T10:00:00Z"]


def test_read_history_stops_rather_than_overwrite_an_unreadable_one(tmp_path):
    assert read_history(str(tmp_path / "missing.json")) == {}
    bad = tmp_path / "history.json"
    bad.write_text('{"snapshots": [')
    with pytest.raises(SystemExit):
        read_history(str(bad))


def test_snapshot_reads_the_numbers_build_writes():
    live = [{"status": "in_progress", "id": 1, "display_title": "#5", "name": "Office #5"}]
    jobs = {1: [{"name": "developer", "status": "in_progress", "started_at": NOW.isoformat()},
                {"name": "review / code-reviewer", "status": "in_progress", "started_at": NOW.isoformat()}]}
    data = build(issues=[issue(5), issue(6, ["blocked"])], prs=[], closed_prs=[], closed_issues=[], runs=live,
                 failed=[], jobs=jobs, artifacts=[], settings={}, now=NOW)
    assert snapshot(data) == {"t": "2026-10-27T10:00:00Z", "building": 1, "checking": 1, "planning": 0,
                              "open_prs": 0, "open_tickets": 2, "waiting": 0, "stuck": 1, "paused": 0}



def test_on_gitea_the_earning_tracks_come_from_the_earning_label():
    def ticket(n, title, labels=("earning", "feature")):
        return {**issue(n, labels), "title": title}

    open_ = [ticket(94, "YouTube: visuals from the screen"), ticket(99, "Shop: product maker"),
             ticket(1, "Persona: a prompt", labels=("feature",)), ticket(408, "Bug: Autopilot OK queue lock")]
    closed = [ticket(95, "YouTube: approve screen"), ticket(120, "Shorts: voiceover"),
              ticket(300, "Fiverr: gig swap"), ticket(301, "Paperwork for Wise")]
    data = build(issues=open_, prs=[], closed_prs=[], closed_issues=[], runs=[], failed=[], jobs={}, artifacts=[],
                 settings={"repo": "arvex/ARVEX", "web": "http://gitea"}, now=NOW, earning_closed=closed)
    tracks = {e["title"]: (e["done"], e["total"], e["eta"]) for e in data["epics"]}
    assert tracks == {"Freelance: gigs and proposals": (1, 1, "Fri 30 Oct"),
                      "Shop: digital products": (0, 1, "Sat 31 Oct"),
                      "YouTube Shorts": (2, 3, "Mon 2 Nov"),
                      "Earning autopilot and team": (0, 1, ""),
                      "Other earning work": (1, 1, "")}
    assert all(e["earning"] for e in data["epics"])
    assert data["epics"][0]["url"].startswith("http://gitea/arvex/ARVEX/issues?state=all&labels=earning")


def test_on_github_the_epics_stay_as_before():
    epic = issue(853, ["epic"], sub_issues_summary={"total": 4, "completed": 1})
    data = build(issues=[epic], prs=[], closed_prs=[], closed_issues=[], runs=[], failed=[], jobs={}, artifacts=[],
                 settings={"repo": "o/r"}, now=NOW)
    assert data["epics"][0]["done"] == 1 and data["epics"][0]["total"] == 4


def test_slowdowns_say_who_is_held_up_and_why():
    live = [{"role": "Developer", "ref": 12, "status": "queued", "minutes": 3},
            {"role": "Qa tester", "ref": 13, "status": "in_progress", "minutes": 45},
            {"role": "Approver", "ref": 14, "status": "in_progress", "minutes": 5}]
    runs = [{"status": "queued"}, {"status": "queued"}, {"status": "in_progress"}]
    prs = [{"number": 20, "state": "Waiting for review", "age_hours": 5.2},
           {"number": 21, "state": "Waiting for review", "age_hours": 0.5},
           {"number": 22, "state": "Merge conflict", "age_hours": 1.0}]
    board = [{"number": 30, "stage": "Blocked", "owner": "Voice engineer"},
             {"number": 31, "stage": "Failed", "owner": ""}, {"number": 32, "stage": "Waiting", "owner": ""}]
    money = {"budget_week": 100, "since_reset": 70, "stop_at": 0.85}
    rows = slowdowns(live=live, runs=runs, prs=prs, board=board, money=money, paused=True)
    kinds = [(r["role"], r["kind"]) for r in rows]
    assert kinds == [("Whole office", "paused"), ("Whole office", "usage"), ("Developer", "queue"),
                     ("Qa tester", "slow-run"), ("Approver", "review"), ("Developer", "conflict"),
                     ("Voice engineer", "blocked"), ("Developer", "failed")]
    assert "about $70 of the $100 weekly budget" in rows[1]["why"] and "an estimate" in rows[1]["why"]
    assert "pauses at about $85" in rows[1]["why"] and "%" not in rows[1]["why"]
    assert "#12" in rows[2]["why"] and "2 jobs waiting" in rows[2]["why"]
    assert "45 min on #13" in rows[3]["why"]
    assert rows[4]["why"].startswith("1 PR waiting for review, the oldest 5 h")


def test_plan_used_only_takes_a_fresh_measured_reading():
    good = {"percent": 45, "checked_at": (NOW - timedelta(hours=1)).isoformat()}
    used = plan_used(good, NOW)
    assert used["percent"] == 45 and used["checked_at"] == good["checked_at"] and used["checked"]
    stale = {"percent": 45, "checked_at": (NOW - timedelta(hours=25)).isoformat()}
    last_week = {"percent": 45, "checked_at": (week_start(NOW) - timedelta(minutes=1)).isoformat()}
    future = {"percent": 45, "checked_at": (NOW + timedelta(hours=1)).isoformat()}
    for bad in (None, "45", [], {}, {"percent": 45}, {"percent": "45", "checked_at": good["checked_at"]},
                {"percent": True, "checked_at": good["checked_at"]}, {"percent": 101, "checked_at": good["checked_at"]},
                {"percent": -1, "checked_at": good["checked_at"]}, {"percent": 45, "checked_at": "soon"},
                {"percent": 45, "checked_at": 7}, {"percent": 45, "checked_at": "2026-10-27T10:00:00"},
                stale, last_week, future):
        assert plan_used(bad, NOW) is None, bad


def test_the_queue_line_shows_fed_or_dry_since_and_a_stale_file_says_so(tmp_path):
    path = tmp_path / "office_queue.json"
    assert dash.queue_line(path, NOW) is None  # no file: nothing to show
    at = (NOW - timedelta(minutes=20)).isoformat()
    path.write_text(json.dumps({"ready": 4, "dry_since": None, "at": at}), encoding="utf-8")
    assert dash.queue_line(path, NOW) == "queue: 4 ready, refill: ok"
    since = (NOW - timedelta(hours=3)).isoformat()
    path.write_text(json.dumps({"ready": 0, "dry_since": since, "at": at}), encoding="utf-8")
    assert dash.queue_line(path, NOW) == "queue: 0 ready, refill: dry since Tue 27 Oct, 6:00pm"
    old = (NOW - timedelta(hours=4)).isoformat()
    path.write_text(json.dumps({"ready": 4, "dry_since": None, "at": old}), encoding="utf-8")
    assert "not checked" in dash.queue_line(path, NOW)
    path.write_text("not json", encoding="utf-8")
    assert "not checked" in dash.queue_line(path, NOW)


def test_the_plan_reading_file_is_optional_but_a_broken_one_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(dash, "WARNINGS", [])
    path = tmp_path / PLAN_READING
    assert plan_from_file(path, NOW) is None and dash.WARNINGS == []  # no file: silent
    good = {"percent": 45, "checked_at": (NOW - timedelta(hours=1)).isoformat()}
    path.write_text(json.dumps(good), encoding="utf-8-sig")  # as PowerShell writes it
    assert plan_from_file(path, NOW)["percent"] == 45 and dash.WARNINGS == []
    path.write_text("not json", encoding="utf-8")
    assert plan_from_file(path, NOW) is None
    assert dash.WARNINGS == [f"the weekly plan reading in {PLAN_READING} was ignored: "
                             "it can't be read (JSONDecodeError)."]
    dash.WARNINGS.clear()
    path.write_text(json.dumps({"percent": 45, "checked_at": "2026-10-27T09:00:00"}), encoding="utf-8")  # no offset
    assert plan_from_file(path, NOW) is None
    assert len(dash.WARNINGS) == 1 and "was ignored: it is over a day old" in dash.WARNINGS[0]


def test_the_dollars_never_become_the_plan_figure():
    s = spend([], NOW, {"budget_week": 100})
    assert s["plan_used"] is None


def test_a_calm_office_has_no_slowdowns():
    rows = slowdowns(live=[{"role": "Developer", "ref": 1, "status": "in_progress", "minutes": 4}], runs=[],
                     prs=[], board=[], money={"budget_week": 100, "since_reset": 10}, paused=False)
    assert rows == []


def test_build_includes_slowdowns():
    data = build(issues=[issue(1, ["office-paused"])], prs=[], closed_prs=[], closed_issues=[], runs=[], failed=[],
                 jobs={}, artifacts=[], settings={}, now=NOW)
    assert data["slowdowns"][0]["kind"] == "paused"


def test_earning_titles_find_their_track_after_the_earning_prefix():
    def ticket(n, title):
        return {**issue(n, ["earning"]), "title": title}

    tracks = earning_tracks([ticket(1, 'Earning: Fiverr gig "skits"'), ticket(2, "Earning: pack on Gumroad"),
                             ticket(3, "Earning: stock pictures"), ticket(4, "Earning: voice receptionist gig")],
                            [], NOW)
    assert {t["title"]: t["total"] for t in tracks} == {"Freelance: gigs and proposals": 2,
                                                        "Shop: digital products": 1, "Other earning work": 1}


def test_a_job_shows_the_pr_it_works_on_not_the_push_that_started_the_run():
    runs = [{"id": 1, "name": "Office conflicts", "display_title": "Legiit (#1095)", "status": "in_progress",
             "created_at": "2026-10-27T09:40:00Z"}]
    jobs = {1: [{"name": "recheck (map[head:abc number:1171])", "status": "in_progress"}]}
    assert working_now(runs, jobs, NOW)[0]["ref"] == 1171


def test_only_jobs_really_running_count_as_busy():
    data = {"generated_at": "2026-10-27T10:00:00+00:00", "prs": [], "tickets": [], "stages": {}, "settings": {},
            "working_now": [{"group": "Building", "status": "in_progress"}, {"group": "Building", "status": "pending"}]}
    assert snapshot(data)["building"] == 1


def test_failed_runs_are_kept_beside_the_per_pr_count():
    runs = [{"display_title": "PR", "updated_at": "2026-10-27T10:01:00Z"},
            {"display_title": "PR", "updated_at": "2026-10-27T10:02:00Z"}]
    found = events(issues=[], prs=[], closed_prs=[], closed_issues=[], failed=runs, artifacts=[], releases=[])
    assert found["failed"] == {"2026-10-27T10:00Z": 1} and found["failed_runs"] == {"2026-10-27T10:00Z": 2}


def test_busy_counts_only_running_jobs_and_queued_are_counted_apart():
    runs = [{"id": i, "name": "Office #12", "display_title": "Office #12",
             "status": "in_progress" if i == 0 else "queued", "created_at": "2026-10-27T09:40:00Z"}
            for i in range(32)]
    jobs = {i: [{"name": "developer", "status": "in_progress" if i == 0 else "queued"}] for i in range(32)}
    data = build(issues=[], prs=[], closed_prs=[], closed_issues=[], runs=runs, failed=[], jobs=jobs,
                 artifacts=[], settings={}, now=NOW)
    assert (data["busy_count"], data["queued_count"]) == (1, 31)
    assert len(data["working_now"]) == 32


def test_write_atomic_replaces_whole_and_leaves_no_tmp(tmp_path):
    target = tmp_path / "data.json"
    target.write_text('{"old":1}')
    write_atomic(target, '{"new":2}')
    assert target.read_text() == '{"new":2}'
    assert [p.name for p in tmp_path.iterdir()] == ["data.json"]


def test_a_reader_never_sees_a_partial_file(tmp_path, monkeypatch):
    target = tmp_path / "data.json"
    target.write_text('{"old":1}')
    seen = []
    real = os.replace

    def replace(src, dst):
        seen.append(json.loads(target.read_text()))  # a page reading mid-write: still the whole old file
        real(src, dst)

    monkeypatch.setattr("scripts.office_dashboard.os.replace", replace)
    write_atomic(target, json.dumps({"new": "x" * 100000}))
    assert seen == [{"old": 1}]
    assert json.loads(target.read_text())["new"].startswith("x")


def test_a_failed_write_keeps_the_old_file_and_removes_the_tmp(tmp_path, monkeypatch):
    target = tmp_path / "data.json"
    target.write_text('{"old":1}')

    def boom(src, dst):
        raise OSError("disk")

    monkeypatch.setattr("scripts.office_dashboard.os.replace", boom)
    with pytest.raises(OSError):
        write_atomic(target, '{"new":2}')
    assert target.read_text() == '{"old":1}'
    assert [p.name for p in tmp_path.iterdir()] == ["data.json"]


def test_parse_eta_reads_the_words_the_office_writes():
    """#1233: most tickets showed "no ETA yet" because their ETA was "6 Nov", "tomorrow" or "half a day"."""
    opened = datetime(2026, 11, 5, 1, 0, tzinfo=timezone.utc)  # 5 Nov, midday in Melbourne
    assert parse_eta("ETA: 6 Nov", opened)[1] == datetime(2026, 11, 6, 12, 59, tzinfo=timezone.utc)
    assert parse_eta("Normal priority. Area: stt. ETA: Fri 27 November", opened)[1].day == 27
    late = parse_eta("**ETA:** earliest tomorrow (24 Nov) midday, likely 25 Nov.", opened)[1]
    assert (late.month, late.day) == (11, 24)
    assert parse_eta("ETA: about half a day.", opened)[1] == opened + timedelta(hours=12)
    assert parse_eta("ETA: tomorrow", opened)[1] == datetime(2026, 11, 6, 12, 59, tzinfo=timezone.utc)
    assert parse_eta("ETA: 2 Jan", opened)[1].year == 2027  # early next year, not ten months ago
    assert parse_eta("ETA: 31 Nov", opened)[1] is None  # no such day
    assert parse_eta("ETA: about 1-2 hours.", opened)[1] == opened + timedelta(hours=2)  # the old rule still first
    assert parse_eta("ETA: 3 decisions left", opened)[1] is None  # not 3 Dec
    leap = parse_eta("ETA: 29 Feb", datetime(2027, 11, 5, 1, 0, tzinfo=timezone.utc))[1]  # 2027 has no 29 Feb
    assert leap == datetime(2028, 2, 29, 12, 59, tzinfo=timezone.utc)


def test_parse_eta_loose_words_never_beat_a_later_real_eta():
    """#2151 review: a prose line that mentions the ETA column "today" must not hide a later ISO date."""
    opened = datetime(2026, 11, 5, 1, 0, tzinfo=timezone.utc)
    body = "The refresh runs once a day, so the ETA column is empty today.\nMore text.\nETA: 2026-12-01"
    assert parse_eta(body, opened) == ("2026-12-01", datetime(2026, 12, 1, 12, 59, tzinfo=timezone.utc))
    assert parse_eta("Shows the ETA column for today.", opened)[1] is None  # not a labelled ETA line
    assert parse_eta("ETA numbers on HQ look wrong today.", opened)[1] is None  # starts with the word, no label
    assert parse_eta("The queue (ETA: Fri 27 Nov) is busy.", opened)[1] is None  # an aside, even with a colon
    assert parse_eta("The queue (**ETA:** Fri 27 Nov) is busy.", opened)[1] is None
    assert parse_eta("The queue ( ETA: Fri 27 Nov) is busy.", opened)[1] is None
    assert parse_eta("The queue (*ETA:* Fri 27 Nov) is busy.", opened)[1] is None
    assert parse_eta("*ETA numbers on HQ look wrong today*", opened)[1] is None  # italic prose, not a bullet
    assert parse_eta("- ETA tomorrow", opened)[1] == datetime(2026, 11, 6, 12, 59, tzinfo=timezone.utc)
    assert parse_eta("Size: S (small). ETA: tomorrow", opened)[1].day == 6  # a closed aside before the label


def test_parse_eta_skips_a_passing_eta_and_reads_the_eta_heading():
    """Shaped like #2045: a "(ETA ...)" aside about other tickets, and the real ETA under an "## ETA" heading."""
    opened = datetime(2026, 11, 25, 1, 0, tzinfo=timezone.utc)
    facts = "Facts: the queue ahead (ETA Thu 26 to Fri 27 Nov per project memory) is busy."
    assert parse_eta(facts, opened)[1] is None
    body = f"## Facts\n{facts}\n\n## ETA (rough)\n\nEarliest Mon 30 Nov, likely Wed 2 Dec.\n"
    text, due = parse_eta(body, opened)
    assert text == "Earliest Mon 30 Nov, likely Wed 2 Dec."
    assert due == datetime(2026, 11, 30, 12, 59, tzinfo=timezone.utc)  # not 27 Nov from the aside
    assert parse_eta("## ETA\n\n## Next\nsoon", opened)[1] is None  # an empty ETA section reads nothing
