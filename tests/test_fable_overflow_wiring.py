"""Fable overflow wiring (#1169): the manager marks the tickets it starts in boost slots, the developer job asks
usage_scope whether this ticket may run on Fable, and the role action hands that to office_model.py. Off unless
the repo variable OFFICE_FABLE_OVERFLOW is "on" (Dilshan's sign-off)."""

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from scripts import office_manager_act, usage_scope
from scripts.office.model import FABLE_OVERFLOW, Plan, Ticket
from scripts.office.plan import make_plan
from scripts.office.slots import overflow_starts

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)


def _t(n, labels=(), area="A"):
    return Ticket(n, f"Ticket {n}", f"area: **{area}**", "dilshan", set(labels), "Phase 2", NOW - timedelta(hours=1))


# ------------------------------------------------------------------ which starts are overflow

def test_only_starts_past_the_normal_slots_are_overflow():
    start = [_t(1), _t(2), _t(3)]
    assert overflow_starts(start, building=4, base_slots=5, mode="boost") == {2, 3}  # 4 + 3 = 7, 2 past 5
    assert overflow_starts(start, building=0, base_slots=5, mode="boost") == set()  # all fit the normal slots
    assert overflow_starts(start, building=5, base_slots=5, mode="boost") == {2, 3}  # never more than the 2 boost
    assert overflow_starts(start, building=9, base_slots=5, mode="normal") == set()
    assert overflow_starts(start, building=9, base_slots=1000, mode="boost") == set()  # no fixed number
    assert overflow_starts([], building=9, base_slots=5, mode="boost") == set()


def test_a_live_run_whose_pr_is_open_holds_no_slot():
    # Base 8, boost 10: 5 building, 3 with an open PR whose office.yml run is still live (review, wrap-up), 3 new.
    # 5 + 3 fit the normal 8, so none is overflow; counting live runs instead said 2 were.
    building = [_t(n, {"in-progress"}, f"B{n}") for n in range(1, 6)]
    in_review = [_t(n, {"in-progress"}, f"R{n}") for n in range(6, 9)]
    new = [_t(n, area=f"N{n}") for n in range(9, 12)]
    plan = make_plan(building + in_review + new, owner="dilshan", open_prs={106, 107, 108}, pr_linked={6, 7, 8},
                     running=set(range(1, 9)), slots=10, max_open=0, runs_today=0, daily_cap=0,
                     milestones={"Phase 2"}, now=NOW, max_open_prs=0, dev_prs=set())
    assert [t.number for t in plan.start] == [9, 10, 11]
    assert plan.building == 5
    assert overflow_starts(plan.start, plan.building, base_slots=8, mode="boost") == set()
    assert overflow_starts(plan.start, plan.building + 2, base_slots=8, mode="boost") == {10, 11}


# ------------------------------------------------------------------ the manager labels them

def _act(start, overflow):
    calls = []
    om = SimpleNamespace(gh=lambda *a: calls.append(a) or "", lock_office_ticket=lambda *a, **k: True)
    plan = Plan(start=start, retry=set(), stuck=[], free_slots=0, notes=[], overflow=overflow)
    code = office_manager_act.act(
        om, plan, repo="o/r", owner="dilshan", issues=start, handover=[], held_open=set(), done=[], orphans=[],
        lifted=[], cooldown=timedelta(0), names={t.number: "Ada" for t in start}, want_ideas=False,
        build_ideas=False, build_role_tickets=False, build_role_bugs=False)
    return code, calls


def _edit(calls, n):
    return next(c for c in calls if c[:3] == ("issue", "edit", str(n)) and "in-progress" in c)


def test_an_overflow_start_gets_the_label_and_others_lose_an_old_one():
    code, calls = _act([_t(1), _t(2, {FABLE_OVERFLOW}), _t(3)], {3})
    assert code == 0
    assert FABLE_OVERFLOW not in _edit(calls, 1)
    two = _edit(calls, 2)
    assert two[two.index(FABLE_OVERFLOW) - 1] == "--remove-label"  # a normal slot now: back to Sonnet
    three = _edit(calls, 3)
    assert three[three.index(FABLE_OVERFLOW) - 1] == "--add-label"
    assert any(c[:3] == ("label", "create", FABLE_OVERFLOW) for c in calls)


def test_plan_has_no_overflow_by_default():
    assert Plan(start=[], retry=set(), stuck=[], free_slots=0, notes=[]).overflow == set()


# ------------------------------------------------------------------ the developer job's check

def test_overflow_needs_boost_and_the_label():
    assert usage_scope.overflow_lines("boost", {FABLE_OVERFLOW}) == "usage_mode=boost\noverflow=true"
    assert usage_scope.overflow_lines("boost", set()) == "usage_mode=boost\noverflow=false"
    for mode in ("normal", "no-ideas", "essential", "off"):
        assert usage_scope.overflow_lines(mode, {FABLE_OVERFLOW}).endswith("overflow=false")


def test_labels_are_read_and_a_failed_read_is_none_and_said(monkeypatch, capsys):
    monkeypatch.setattr(usage_scope, "gh", lambda *a: '{"labels": [{"name": "fable-overflow"}, {"name": "dev: Ada"}]}')
    assert usage_scope.ticket_labels("o/r", 5) == {FABLE_OVERFLOW, "dev: Ada"}

    def broken(*a):
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(usage_scope, "gh", broken)
    assert usage_scope.ticket_labels("o/r", 5) == set()
    out = capsys.readouterr()
    assert "::warning::" in out.err and "CalledProcessError" in out.err
    assert out.out == ""  # stdout is GITHUB_OUTPUT


def test_a_hung_gh_gives_up_after_the_timeout(monkeypatch):
    seen = {}

    def hung(cmd, **kw):
        seen.update(kw)
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(usage_scope.subprocess, "run", hung)
    assert usage_scope.ticket_labels("o/r", 5) == set()
    assert usage_scope.read_state("o/r") == {}
    assert seen["timeout"] == usage_scope.GH_TIMEOUT == 30


def test_the_cli_prints_output_lines_and_never_fails(monkeypatch, capsys):
    monkeypatch.setattr(usage_scope, "read_state", lambda repo: {})
    monkeypatch.setattr(usage_scope, "ticket_labels", lambda repo, n: {FABLE_OVERFLOW})
    monkeypatch.setattr(usage_scope.sys, "argv", ["usage_scope.py", "--overflow-for", "12"])
    assert usage_scope.main() == 0
    assert capsys.readouterr().out.strip() == "usage_mode=off\noverflow=false"  # no check yet: off


# ------------------------------------------------------------------ the workflow and the action

def test_the_developer_job_checks_only_behind_the_switch_and_passes_it_on():
    office = (ROOT / ".github" / "workflows" / "office.yml").read_text(encoding="utf-8")
    step = office[office.index("- name: Check Fable overflow"):]
    assert "if: vars.OFFICE_FABLE_OVERFLOW == 'on'" in step.split("- id: role")[0]
    assert 'python3 scripts/usage_scope.py --overflow-for "$ISSUE" >> "$GITHUB_OUTPUT"' in step
    role = step[step.index("- id: role"):step.index("task:")]
    assert "overflow: ${{ steps.usage.outputs.overflow || 'false' }}" in role
    assert "usage_mode: ${{ steps.usage.outputs.usage_mode }}" in role
    assert office.count("steps.usage.outputs.overflow") == 1  # only the developer job


def test_the_wrap_up_takes_the_label_off_after_the_run():
    office = (ROOT / ".github" / "workflows" / "office.yml").read_text(encoding="utf-8")
    wrap = office[office.index("\n  wrap-up:"):]
    assert "if: ${{ always()" in wrap.split("steps:")[0]  # runs after a failed or cancelled developer job too
    assert '--remove-label fable-overflow' in wrap
    assert "::warning::Could not remove fable-overflow" in wrap


def test_the_role_action_hands_both_to_office_model():
    action = (ROOT / ".github" / "actions" / "role" / "action.yml").read_text(encoding="utf-8")
    assert "  overflow:\n" in action and "  usage_mode:\n" in action
    brief = action[action.index("- name: Load role instructions"):action.index("office_model.py\")")]
    assert "OVERFLOW: ${{ inputs.overflow }}" in brief and "USAGE_MODE: ${{ inputs.usage_mode }}" in brief
