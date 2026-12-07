"""Security audit staleness guard (#1646): the digest says when the audit last ran, red after 3 days. No Gitea."""

import importlib.util
import os
import pathlib
import sys
import time

import pytest

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE_PC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dg, rt = load("digest_guard"), load("red_tickets")
dp = dg.dp  # the pure checks, in digest_problems.py


@pytest.fixture(autouse=True)
def quiet_rest_of_the_digest(monkeypatch):
    """The real disk and Gitea database must not decide these tests."""
    monkeypatch.setattr(dg, "free_gb", lambda drive="C:\\": 100.0)
    monkeypatch.setattr(dg, "DISK_GUARD_STATE", pathlib.Path("no-such-folder") / "disk_guard.json")
    monkeypatch.setattr(dg, "read_cut_off", lambda now, db_path=dg.DB: None)


def local(y, m, d, hour=15):
    return time.mktime((y, m, d, hour, 0, 0, 0, 0, -1))


NOW = local(2026, 11, 21)


@pytest.mark.parametrize("last, red", [("2026-11-21", False), ("2026-11-18", False), ("2026-11-17", True)])
def test_0_and_3_days_are_normal_and_4_days_are_red(last, red):
    line, is_red = dp.audit_line(last, NOW)
    assert line.startswith(f"Last security audit: {last}") and is_red is red


def test_never_ran_is_red_and_says_never():
    line, red = dp.audit_line(None, NOW)
    assert line.startswith("Last security audit: never") and red


def test_the_age_counts_calendar_days_across_a_year_end():
    assert dp.audit_line("2026-12-30", local(2027, 1, 2, hour=23))[1] is False
    assert dp.audit_line("2026-12-30", local(2027, 1, 3, hour=0))[1] is True


def test_the_newest_audit_wins_whatever_order_gitea_lists_them():
    today = dp.local_day(NOW)
    assert dp.last_audit(["Security audit 2026-11-19", "Security audit 2026-11-21"], today) == "2026-11-21"
    assert dp.last_audit(["Security audit 2026-11-21", "Security audit 2026-11-19"], today) == "2026-11-21"


def test_titles_that_do_not_parse_are_ignored_without_a_crash():
    titles = ["Security audit 2026-13-45", "Security audit fortnightly", "Re: Security audit 2026-11-21",
              "Security audit 2026-11-21 follow-up", "", None, "Feature: Security audit every 2 days"]
    assert dp.last_audit(titles, dp.local_day(NOW)) is None
    assert dp.last_audit(titles + ["Security audit 2026-11-02"], dp.local_day(NOW)) == "2026-11-02"


class Gitea:
    """Open and closed tickets for the audit search; the rest of the digest's reads see nothing."""

    def __init__(self, titles=(), error=None):
        self.titles, self.error, self.audit_paths = list(titles), error, []

    def __call__(self, method, path, body=None):
        if "Security%20audit" not in path:
            return {"data": "false"} if path.startswith("/actions/variables/") else []
        self.audit_paths.append(path)
        if self.error:
            raise self.error
        page = int(path.rsplit("page=", 1)[1])
        return [{"title": t, "user": {"login": "gitea-actions"}} for t in self.titles[(page - 1) * 50:page * 50]]


def run(gitea, state, now=NOW):
    pushed, logged = [], []
    found = dg.check(gitea, lambda t, m: pushed.append(m), logged.append, state, [], now=now)
    return found, pushed, logged


def test_the_read_searches_open_and_closed_tickets_and_pages_to_the_end():
    gitea = Gitea(["Fix the face"] * 50 + ["Security audit 2026-11-20"])
    assert dg.read_last_audit(gitea, NOW) == "2026-11-20"
    assert len(gitea.audit_paths) == 2 and all("state=all" in p for p in gitea.audit_paths)


def test_a_stale_audit_is_stuck_and_pushed_in_red():
    state = {}
    found, pushed, _ = run(Gitea(["Security audit 2026-11-10"]), state)
    assert found == ["audit"] and "2026-11-10, 11 days ago" in pushed[0]
    assert state["digest"]["audit"] == "2026-11-10"


def test_no_audit_ticket_at_all_is_stuck_as_never():
    found, pushed, _ = run(Gitea(), {})
    assert found == ["audit"] and "Last security audit: never" in pushed[0]


def test_a_fresh_audit_is_not_stuck_but_its_line_rides_on_every_push():
    state = {}
    found, pushed, _ = run(Gitea(["Security audit 2026-11-20"]), state)
    assert found == [] and pushed == []
    state["fresh_rounds"] = {"now": {"at": NOW, "free": 2, "waiting": 0, "open": 3}}
    found, pushed, _ = run(Gitea(["Security audit 2026-11-20"]), state)
    assert found == ["idle"] and pushed[0].count("Last security audit: 2026-11-20.") == 1


def test_a_stale_audit_alone_repeats_once_a_day_not_every_hour():
    state = {}
    assert len(run(Gitea(), state)[1]) == 1
    assert run(Gitea(), state, now=NOW + 3 * 3600)[1] == []
    assert len(run(Gitea(), state, now=NOW + 86400)[1]) == 1


def test_a_failed_read_keeps_the_last_answer_instead_of_saying_never():
    state = {}
    run(Gitea(["Security audit 2026-11-20"]), state)
    found, _, logged = run(Gitea(error=TimeoutError()), state, now=NOW + 600)
    assert found == [] and state["digest"]["audit"] == "2026-11-20"
    assert logged == ["digest: audit read skipped: TimeoutError"]


def test_a_failed_first_read_shows_no_audit_line_rather_than_a_false_red():
    state = {}
    found, _, logged = run(Gitea(error=TimeoutError()), state)
    assert found == [] and "audit" not in state["digest"] and logged


def test_a_stale_audit_points_at_1131_so_no_duplicate_red_ticket_is_filed():
    state = {}
    run(Gitea(), state)
    assert "digest:audit" in rt.causes(state, NOW, disk=False)
    assert rt.KNOWN["digest:audit"] == 1131 and "security audit" in rt.title_of("digest:audit")


def test_a_future_dated_title_never_silences_the_alarm():
    """#2203: a typo such as 2062 would give a negative age and keep the red line quiet for good."""
    today = dp.date(2026, 11, 21)
    assert dp.last_audit(["Security audit 2062-11-21"], today) is None
    assert dp.last_audit(["Security audit 2062-11-21", "Security audit 2026-11-10"], today) == "2026-11-10"
    assert dp.last_audit(["Security audit 2026-11-21"], today) == "2026-11-21"  # today itself counts


def test_future_titles_are_judged_by_the_now_check_was_given():
    """#2203: one clock. A title after `now` but before the real date must not count either."""
    state = {}
    found, pushed, _ = run(Gitea(["Security audit 2026-11-25"]), state)  # NOW is 21 Nov
    assert found == ["audit"] and "Last security audit: never" in pushed[0]
    assert state["digest"]["audit"] is None


def test_a_future_stored_date_is_red_not_quiet():
    line, red = dp.audit_line("2026-11-25", NOW)
    assert red and line == "Last security audit: 2026-11-25, a date in the future."


def test_only_the_audit_authors_and_the_owner_count(monkeypatch):
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    issues = [{"title": "Security audit 2026-11-20", "user": {"login": "someone-else"}},
              {"title": "Security audit 2026-11-19", "user": {"login": "gitea-actions"}},
              {"title": "Security audit 2026-11-18", "user": {"login": "dilshan"}},
              {"title": "Security audit 2026-11-17"},
              {"title": "Security audit 2026-11-16", "user": {"login": "github-actions"}},  # registrable on Gitea
              {"title": "Security audit 2026-11-15", "user": {"login": "arvex-bot"}}]
    assert dp.audit_titles(issues) == ["Security audit 2026-11-19", "Security audit 2026-11-18",
                                       "Security audit 2026-11-15"]


def test_the_scripts_folder_goes_last_so_it_never_shadows_a_guard_file(monkeypatch):
    office_pc, scripts = os.path.abspath(OFFICE_PC), os.path.abspath(OFFICE_PC.parent)
    monkeypatch.setattr(sys, "path", [office_pc, *(p for p in sys.path if os.path.abspath(p or ".") != scripts)])
    load("digest_problems")
    assert sys.path[0] == office_pc and sys.path[-1] == scripts and sys.path.count(scripts) == 1


def test_the_audit_authors_are_office_bots_gitea_names_and_the_fallback_matches():
    sys.path.insert(0, str(OFFICE_PC.parent))
    import office_bots

    assert dp.AUDIT_AUTHORS == office_bots.GITEA_BOTS == dp.GITEA_BOTS_COPY  # one trust list, in office_bots.py


def test_a_stored_audit_that_does_not_parse_drops_the_line_and_the_check_runs_on():
    assert dp.audit_line("not a date", NOW) == ("", False)
    state = {"digest": {"audit": "2026-99-99"}}
    found, pushed, logged = run(Gitea(error=OSError("down")), state)
    assert found == [] and state["digest"]["audit"] == "2026-99-99"
    assert "digest: stored audit date does not parse, audit line skipped" in logged
