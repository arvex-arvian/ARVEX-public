"""Weekly clash report (#1641): Mondays only, once a week, report only. Fake git, fake dates, no Gitea."""

import datetime as dt
import importlib.util
import pathlib
import sys
import types

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cw = load("clash_week")
MONDAY = dt.date(2026, 11, 23)


class Office:
    def __init__(self, files=None, rc=0):
        self.git_calls, self.logs, self.asked = [], [], []
        self.files = files or {}
        self.rc = rc

    def git(self, *args):
        self.git_calls.append(args)
        if self.rc:
            return self.rc, "fatal: not a git repository"
        return 0, "\narvex/a.py\n" * 20 if args[0] == "log" else "origin/main:arvex/b.py:180\n"

    def files_of(self, n):
        self.asked.append(n)
        return self.files.get(n, set())

    def check(self, state, day, prs=(), **kw):
        return cw.check(self.git, self.files_of, self.logs.append, state, list(prs), day, **kw)


def test_monday_logs_the_report_and_keeps_it_in_state():
    office, state = Office({1: {"web/x.js"}, 2: {"web/x.js"}, 3: {"web/x.js"}}), {}
    lines = office.check(state, MONDAY, [{"number": n} for n in (1, 2, 3)])
    assert lines == office.logs == state["clash_report"]
    assert lines[0] == ("Top clash files this week: web/x.js (3 open PRs, 0 changes in 14 days), "
                        "arvex/a.py (0 open PRs, 20 changes in 14 days)")
    assert lines[1].startswith("Code files at 170+ lines: arvex/b.py (180)")
    assert state["clash_week"] == "2026-W48"
    assert office.asked == [1, 2, 3]


@pytest.mark.parametrize("day", [MONDAY + dt.timedelta(days=d) for d in range(1, 7)])
def test_other_days_do_nothing(day):
    office, state = Office(), {}
    assert office.check(state, day) is None
    assert office.git_calls == [] and office.logs == [] and state == {}


def test_once_a_week_then_again_next_monday():
    office, state = Office(), {}
    assert office.check(state, MONDAY) is not None
    assert office.check(state, MONDAY) is None  # the next round, same Monday
    assert len(office.git_calls) == 2
    assert office.check(state, MONDAY + dt.timedelta(days=7)) is not None
    assert state["clash_week"] == "2026-W49"


def test_over_the_round_budget_it_waits_without_touching_git():
    office, state = Office(), {}
    assert office.check(state, MONDAY, out_of_time=lambda: True) is None
    assert office.git_calls == [] and state == {}
    assert office.logs == ["clash report waits for the next round: this one is over its time"]
    assert office.check(state, MONDAY) is not None  # the next round still runs it this week


def test_a_failed_git_read_raises_and_is_tried_again_next_round():
    office, state = Office(rc=128), {}
    with pytest.raises(RuntimeError):
        office.check(state, MONDAY)
    assert state == {} and office.logs == []
    office.rc = 0
    assert office.check(state, MONDAY) is not None


def test_the_budget_runs_out_part_way_through_the_open_prs():
    office, state, ticks = Office(), {}, iter([False, False, True])
    assert office.check(state, MONDAY, [{"number": n} for n in (1, 2, 3)], out_of_time=lambda: next(ticks)) is None
    assert office.asked == [1] and office.git_calls == [] and state == {}
    assert office.logs == ["clash report waits for the next round: this one is over its time"]


def test_it_loads_clash_hotspots_next_to_itself_never_from_the_clone(tmp_path, monkeypatch):
    assert cw.load_hotspots().PR_LIMIT == 3  # scripts/ in the repo
    clone = tmp_path / "work" / "delivery-lead" / "scripts"  # the clone's tree stays at its first commit
    clone.mkdir(parents=True)
    (clone / "clash_hotspots.py").write_text("PR_LIMIT = 99\n", encoding="utf-8")
    tools = tmp_path / "gitea" / "office-tools"
    tools.mkdir(parents=True)
    monkeypatch.setattr(cw, "HERE", tools)
    with pytest.raises(ImportError, match="copy it into office-tools"):
        cw.load_hotspots()
    (tools / "clash_hotspots.py").write_text("PR_LIMIT = 7\n", encoding="utf-8")
    assert cw.load_hotspots().PR_LIMIT == 7


def test_the_delivery_lead_passes_the_round_budget_and_survives_a_broken_report(monkeypatch):
    seen = []
    quiet = types.SimpleNamespace(check=lambda *a, **k: None, run=lambda *a, **k: None)
    for name in ("burn_guard", "model_guard", "runner_guard", "auto_bug_tickets", "promise_guard",
                 "claude_app_guard", "idle_guard", "starve_guard", "ci_retry", "digest_guard", "red_tickets",
                 "milestone_guard", "usage_pacer_step", "nightly_guard", "clash_days"):
        monkeypatch.setitem(sys.modules, name, quiet)

    def broken(*args, **kwargs):
        seen.append(kwargs)
        raise RuntimeError("git log failed")

    monkeypatch.setitem(sys.modules, "clash_week", types.SimpleNamespace(check=broken))
    logs, laps = [], []
    dl = types.SimpleNamespace(audit_merged=lambda state, gitea: None, call=None, push=None, log=logs.append, git=None,
                               files_of=None, REPO="C:/clone", LOG=None)
    budget = lambda: True  # noqa: E731
    def guard(name, step):  # the round's runner: a failing step is logged, then lapped
        try:
            step()
        except Exception as err:  # noqa: BLE001 - as in lead_round
            logs.append(f"{name} skipped: {type(err).__name__}")
        laps.append(name)

    load("lead_guards").after_merge(dl, {}, [], laps.append, guard, dl.call, budget)
    assert seen == [{"out_of_time": budget}]
    assert logs == ["clash report skipped: RuntimeError"] and laps[-2:] == ["clash report", "clash count"]
