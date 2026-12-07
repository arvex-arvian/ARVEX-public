"""The office follows the week usage plan (#1169): the line, the check, the modes, the scope and the Fable guard."""

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import hq_data, usage_pacer, usage_plan, usage_scope, usage_watch
from scripts.office_manager import Ticket, make_plan, usage_slots
from tests.test_usage_watch import run_main

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "office_model_wp", ROOT / ".github" / "actions" / "role" / "office_model.py")
office_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(office_model)

UTC = timezone.utc
MEL = usage_plan.MELBOURNE
AFTER_WINDOW = datetime(2026, 11, 12, tzinfo=UTC)  # the all-Opus window has ended
ROLE_NAMES = sorted(f.stem for f in (ROOT / ".claude" / "agents").glob("*.md"))


def mel(y, m, d, h=0, minute=0):
    return datetime(y, m, d, h, minute, tzinfo=MEL)


# ------------------------------------------------------------------ the line

def test_the_line_hits_each_plan_total_at_each_10am():
    start = mel(2026, 11, 9, 10)  # Mon 9 Nov, 10:00 (AEDT)
    assert usage_plan.line_at(start) == 0
    for day, total in enumerate(usage_plan.TOTALS, 1):
        end = start + timedelta(days=day)
        assert usage_plan.line_at(end - timedelta(seconds=1)) == pytest.approx(total, abs=0.01)
    assert [usage_plan.line_at(mel(2026, 11, 9 + d, 10)) for d in range(1, 7)] == [13, 26, 39, 52, 65, 81]
    assert usage_plan.line_at(mel(2026, 11, 16, 10)) == 0  # the next week starts again


def test_the_totals_hold_the_day_job_so_it_is_not_taken_off_twice():
    assert 5 * (usage_plan.OFFICE_PER_DAY["weekday"] + usage_plan.DAY_JOB_PCT) + 16 + 15 + usage_plan.RESERVE_PCT == 99
    assert usage_plan.TOTALS[-1] == 99


def test_the_line_rises_within_a_day_so_9pm_is_not_far_under():
    line = usage_plan.line_at(mel(2026, 11, 9, 21))  # Mon 9pm, 11 of 24 hours into day 1
    assert line == pytest.approx(13 * 11 / 24, abs=0.01)


def test_the_25_hour_day_when_clocks_go_back_5_april_2026():
    # Sat 4 Apr 10:00 (AEDT) to Sun 5 Apr 10:00 (AEST) is 25 hours: day 6, from 65 to 81.
    begin, end = mel(2026, 4, 4, 10), mel(2026, 4, 5, 10)
    assert (end - begin).total_seconds() == 24 * 3600  # wall-clock subtraction; the real gap is 25 hours
    real = (end.astimezone(UTC) - begin.astimezone(UTC)).total_seconds()
    assert real == 25 * 3600
    middle = begin.astimezone(UTC) + timedelta(hours=12.5)
    assert usage_plan.line_at(middle) == 73
    assert usage_plan.line_at(end) == 81


def test_the_23_hour_day_when_clocks_go_forward_4_october_2026():
    begin, end = mel(2026, 10, 3, 10), mel(2026, 10, 4, 10)  # Sat 10:00 AEST to Sun 10:00 AEDT
    assert (end.astimezone(UTC) - begin.astimezone(UTC)).total_seconds() == 23 * 3600
    assert usage_plan.line_at(begin.astimezone(UTC) + timedelta(hours=11.5)) == 73
    assert usage_plan.line_at(end) == 81
    assert usage_plan.line_at(mel(2026, 10, 5, 9, 59)) == pytest.approx(99, abs=0.02)  # the week still ends Mon 10:00


def test_the_week_starts_monday_10am_and_before_that_belongs_to_the_last_week():
    assert usage_plan.week_start(mel(2026, 11, 9, 9, 59)) == mel(2026, 11, 2, 10)
    assert usage_plan.week_start(mel(2026, 11, 9, 10)) == mel(2026, 11, 9, 10)
    assert usage_plan.line_at(mel(2026, 11, 9, 9, 59)) == pytest.approx(99, abs=0.02)


# ------------------------------------------------------------------ over / under

@pytest.mark.parametrize("actual, line, expected", [
    (55.0, 52.0, "normal"),     # exactly +3
    (55.1, 52.0, "no-ideas"),   # +3.1
    (58.0, 52.0, "no-ideas"),   # exactly +6
    (58.1, 52.0, "essential"),  # +6.1
    (49.0, 52.0, "normal"),     # exactly -3
    (48.9, 52.0, "boost"),      # -3.1
    (52.0, 52.0, "normal"),
])
def test_each_boundary_of_the_over_under_rules(actual, line, expected):
    assert usage_plan.mode(usage_plan.drift(actual, line)) == expected


def test_drift_is_rounded_so_float_noise_cannot_cross_a_boundary():
    assert usage_plan.drift(0.1 + 0.2 + 54.7, 52.0) == 3.0
    assert usage_plan.mode(usage_plan.drift(0.1 + 0.2 + 54.7, 52.0)) == "normal"


def test_no_gap_or_no_usable_source_means_off():
    assert usage_plan.mode(None) == "off" and usage_plan.mode(10.0, source_ok=False) == "off"


# ------------------------------------------------------------------ the check

NOW = mel(2026, 11, 12, 21, 5)  # Thu 9:05pm Melbourne
LINE = usage_pacer.target_at(NOW)  # the check measures against the pacer's straight line to 98% (#2289)
THU_RESET = mel(2026, 11, 16, 10).astimezone(UTC)


def test_slot_keys_name_the_latest_10am_or_9pm_check():
    assert usage_watch.slot_key(mel(2026, 11, 12, 9, 59)) == "2026-11-11@21"
    assert usage_watch.slot_key(mel(2026, 11, 12, 10)) == "2026-11-12@10"
    assert usage_watch.slot_key(mel(2026, 11, 12, 20, 59)) == "2026-11-12@10"
    assert usage_watch.slot_key(mel(2026, 11, 12, 21)) == "2026-11-12@21"


def test_the_check_records_actual_line_drift_and_mode():
    rules = usage_watch.evaluate_rules({}, NOW, (LINE + 4, THU_RESET), None, enabled=True)
    assert rules["actual"] == round(LINE + 4, 2) and rules["line"] == LINE and rules["drift"] == 4.0
    assert rules["mode"] == "no-ideas" and rules["source"] == "plan" and rules["slot"] == "2026-11-12@21"


def test_the_switch_off_records_the_figures_but_the_rules_do_nothing():
    rules = usage_watch.evaluate_rules({}, NOW, (LINE + 20, THU_RESET), None, enabled=False)
    assert rules["mode"] == "off" and "OFFICE_USAGE_RULES" in rules["reason"] and rules["drift"] == 20.0


def test_no_figure_means_off_and_never_the_dollar_estimate():
    rules = usage_watch.evaluate_rules({}, NOW, None, None, enabled=True)
    assert rules["mode"] == "off" and rules["reason"] == "no plan figure" and rules["actual"] is None
    estimate_only = {"readings": [[NOW.isoformat(), 90.0, "estimate"]]}
    assert usage_watch.evaluate_rules(estimate_only, NOW, None, None, enabled=True)["mode"] == "off"


def test_a_plan_figure_older_than_24_hours_is_not_acted_on():
    old = {"readings": [[(NOW - timedelta(hours=25)).isoformat(), 80.0, "plan"]]}
    assert usage_watch.evaluate_rules(old, NOW, None, None, enabled=True)["mode"] == "off"
    recent = {"readings": [[(NOW - timedelta(hours=23)).isoformat(), 80.0, "plan"]]}
    assert usage_watch.evaluate_rules(recent, NOW, None, None, enabled=True)["mode"] == "essential"


def test_a_reading_from_before_the_week_rollover_is_last_weeks_and_not_acted_on():
    monday = mel(2026, 11, 9, 10, 30)  # the Monday 10:00 plan read failed; this is the next hourly run
    last_week = {"readings": [[mel(2026, 11, 9, 3).isoformat(), 97.0, "plan"]]}
    assert usage_watch.evaluate_rules(last_week, monday, None, None, enabled=True)["mode"] == "off"
    this_week = {"readings": [[mel(2026, 11, 9, 10, 10).isoformat(), 1.0, "plan"]]}
    assert usage_watch.evaluate_rules(this_week, monday, None, None, enabled=True)["mode"] != "off"


def test_a_week_that_does_not_match_monday_10am_is_off():
    wrong = THU_RESET + timedelta(hours=3)
    rules = usage_watch.evaluate_rules({}, NOW, (LINE, wrong), None, enabled=True)
    assert rules["mode"] == "off" and rules["reason"] == "week mismatch"
    close = THU_RESET + timedelta(hours=2)
    assert usage_watch.evaluate_rules({}, NOW, (LINE, close), None, enabled=True)["mode"] == "normal"


def test_dilshans_manual_reading_counts_when_newer_than_the_plan_one(tmp_path):
    path = tmp_path / "readings.json"
    at = (NOW - timedelta(hours=2)).isoformat()
    rows = [{"pool": "all", "pct": 30, "at": at, "reset": THU_RESET.isoformat()},
            {"pool": "fable", "pct": 99, "at": at}, {"pool": "all", "pct": 500, "at": at},
            {"pool": "all", "pct": 10, "at": (NOW + timedelta(hours=1)).isoformat()}]  # future: ignored
    path.write_text(json.dumps({"readings": rows}), encoding="utf-8")
    manual = usage_watch.manual_reading(str(path), NOW)
    assert manual[0] == 30.0
    old_plan = {"readings": [[(NOW - timedelta(hours=10)).isoformat(), 70.0, "plan"]]}
    rules = usage_watch.evaluate_rules(old_plan, NOW, None, manual, enabled=True)
    assert rules["source"] == "manual" and rules["actual"] == 30.0 and rules["mode"] == "boost"


def test_a_missing_or_broken_readings_file_is_no_manual_reading(tmp_path):
    assert usage_watch.manual_reading(str(tmp_path / "none.json"), NOW) is None
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    assert usage_watch.manual_reading(str(bad), NOW) is None


def test_checks_run_once_per_slot_and_off_is_retried_every_run():
    done = {"plan_rules": {"slot": usage_watch.slot_key(NOW), "mode": "normal"}}
    assert not usage_watch.rules_due(done, NOW)
    assert usage_watch.rules_due(done, NOW + timedelta(hours=13))  # the next 10am slot
    done["plan_rules"]["mode"] = "off"
    assert usage_watch.rules_due(done, NOW) and usage_watch.rules_due({}, NOW)


def test_the_hourly_run_saves_the_check_in_the_state_comment(monkeypatch, capsys):
    monkeypatch.setenv("OFFICE_USAGE_RULES", "on")
    monkeypatch.setattr(usage_watch, "READINGS", "/nonexistent/readings.json")
    monkeypatch.setattr(usage_watch, "PACER", "/nonexistent/pacer.json")
    now = datetime.now(UTC)
    plan = (usage_pacer.target_at(now) + 8, usage_plan.week_start(now).astimezone(UTC) + timedelta(days=7))
    code, calls, out = run_main(monkeypatch, capsys, [{"number": 5}], plan=(plan[0], plan[1], "ok"))
    posted = [c for c in calls if c[:2] == ("issue", "comment")][0][-1]
    state = usage_watch.state_of(posted)
    assert code == 0 and state["plan_rules"]["mode"] == "essential" and "Week plan check" in out


def test_the_hourly_run_measures_against_the_pacers_anchored_line(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("OFFICE_USAGE_RULES", "on")
    monkeypatch.setattr(usage_watch, "READINGS", "/nonexistent/readings.json")
    now = datetime.now(UTC)
    start = usage_plan.week_start(now)
    anchor = (start + (now - start) / 2, 1.0)  # far below the no-anchor line, so the line differs
    pacer = tmp_path / "pacer.json"
    pacer.write_text(json.dumps({"anchor": {"at": anchor[0].isoformat(), "pct": anchor[1]}}), encoding="utf-8")
    monkeypatch.setattr(usage_watch, "PACER", str(pacer))
    plan = (usage_pacer.target_at(now, anchor), start.astimezone(UTC) + timedelta(days=7))
    _, calls, _ = run_main(monkeypatch, capsys, [{"number": 5}], plan=(plan[0], plan[1], "ok"))
    rules = usage_watch.state_of([c for c in calls if c[:2] == ("issue", "comment")][0][-1])["plan_rules"]
    assert rules["mode"] == "normal" and abs(rules["drift"]) < 0.1  # on the anchored line, not the no-anchor one


def test_the_run_without_the_switch_records_off(monkeypatch, capsys):
    monkeypatch.delenv("OFFICE_USAGE_RULES", raising=False)
    monkeypatch.setattr(usage_watch, "READINGS", "/nonexistent/readings.json")
    monkeypatch.setattr(usage_watch, "PACER", "/nonexistent/pacer.json")
    now = datetime.now(UTC)
    plan = (usage_pacer.target_at(now) + 8, usage_plan.week_start(now).astimezone(UTC) + timedelta(days=7))
    _, calls, _ = run_main(monkeypatch, capsys, [{"number": 5}], plan=(plan[0], plan[1], "ok"))
    state = usage_watch.state_of([c for c in calls if c[:2] == ("issue", "comment")][0][-1])
    assert state["plan_rules"]["mode"] == "off"


# ------------------------------------------------------------------ the scope

def test_what_each_mode_allows():
    allows = usage_scope.scope_allows
    for mode in ("normal", "boost", "off"):
        assert all(allows(kind, mode) for kind in usage_scope.KINDS)
    assert not allows("ideas", "no-ideas") and not allows("research", "no-ideas")
    assert all(allows(k, "no-ideas") for k in ("build", "hq", "stall-alert", "security", "earning"))
    assert [k for k in usage_scope.KINDS if allows(k, "essential")] == ["hq", "stall-alert", "security", "earning"]
    assert not allows("build", "essential") and not allows("anything", "normal") and not allows("hq", "bogus")


def test_a_check_that_is_missing_stale_or_odd_gives_off():
    fresh = {"plan_rules": {"at": NOW.isoformat(), "mode": "essential"}}
    assert usage_scope.mode_of(fresh, NOW + timedelta(hours=1)) == "essential"
    assert usage_scope.mode_of(fresh, NOW + timedelta(hours=25)) == "off"
    assert usage_scope.mode_of({}, NOW) == "off" and usage_scope.mode_of({"plan_rules": "x"}, NOW) == "off"
    assert usage_scope.mode_of({"plan_rules": {"at": "junk", "mode": "boost"}}, NOW) == "off"
    assert usage_scope.mode_of({"plan_rules": {"at": NOW.isoformat(), "mode": "rm -rf"}}, NOW) == "off"
    assert usage_scope.mode_of({"plan_rules": {"at": (NOW + timedelta(hours=3)).isoformat(), "mode": "boost"}},
                               NOW) == "off"  # from the future


def test_fable_overflow_runs_only_in_boost_and_stops_at_90_percent_of_its_pool():
    assert usage_scope.overflow_on("boost") and usage_scope.overflow_on("boost", 89.9)
    assert not usage_scope.overflow_on("boost", 90.0)
    assert not any(usage_scope.overflow_on(m) for m in ("normal", "no-ideas", "essential", "off"))


def _comment(user, mode, at=NOW):
    state = {"plan_rules": {"at": at.isoformat(), "mode": mode}}
    return {"user": {"login": user}, "body": f"{usage_watch.MARKER}\n<!-- usage-watch-state: {json.dumps(state)} -->"}


def test_only_an_office_bot_comment_sets_the_mode(monkeypatch):
    def reader(comments):
        def gh(*args):
            return json.dumps([{"number": 5}] if args[:2] == ("issue", "list") else [comments])
        return gh
    bot = usage_watch.office_bots.GITHUB_BOT
    monkeypatch.setattr(usage_scope, "gh", reader([_comment("someone-else", "essential")]))
    assert usage_scope.read_state("a/b") == {}
    monkeypatch.setattr(usage_scope, "gh",
                        reader([_comment(bot, "boost"), _comment("someone-else", "essential")]))
    state = usage_scope.read_state("a/b")
    assert state and usage_scope.mode_of(state, NOW) == "boost"


def test_an_unreadable_state_is_off_not_a_crash(monkeypatch, capsys):
    def broken(*args):
        raise usage_scope.subprocess.CalledProcessError(1, "gh")
    monkeypatch.setattr(usage_scope, "gh", broken)
    assert usage_scope.read_state("a/b") == {}
    assert "::warning::" in capsys.readouterr().err  # said, not hidden (lesson 15)


# ------------------------------------------------------------------ the manager

def _ticket(n, title, labels=()):
    return Ticket(n, title, "area: **Core**", "dilshan", set(labels), "Phase 2", NOW - timedelta(hours=1))


def _plan(issues, **kw):
    args = dict(owner="dilshan", open_prs=set(), pr_linked=set(), running=set(), slots=5, max_open=10,
                runs_today=0, daily_cap=10, milestones={"Phase 2"}, now=NOW)
    args.update(kw)
    return make_plan(issues, **args)


def test_at_more_than_6_over_only_hq_stall_alert_security_and_earning_start():
    issues = [_ticket(1, "Add a new skill"), _ticket(2, "HQ usage tab shows the mode", ["area: HQ"]),
              _ticket(3, "Fix the token check", ["security"]), _ticket(4, "Stall alert pings late", ["stall-alert"]),
              _ticket(5, "Gumroad listing", ["earning"]), _ticket(6, "Rework the phone ring"),
              _ticket(7, "Security: a title alone does not count")]
    for n, t in enumerate(issues):
        t.body = f"area: **A{n}**"  # one area each, so the slots are the only limit
    assert [t.number for t in _plan(issues, essential_only=True).start] == [2, 3, 4, 5]
    assert [t.number for t in _plan(issues).start] == [1, 2, 3, 4, 5]


def test_the_manager_pulls_two_more_slots_when_under_and_notes_it():
    slots, note = usage_slots(5, "boost")
    assert slots == 7 and "Fable overflow" in note
    assert usage_slots(1000, "boost")[0] == 1000  # no fixed number stays that
    assert usage_slots(5, "normal") == (5, "") and usage_slots(5, "off") == (5, "")
    assert "no new ideas" in usage_slots(5, "no-ideas")[1] and "only HQ" in usage_slots(5, "essential")[1]


# ------------------------------------------------------------------ the Fable guard

OVERFLOW = {"OVERFLOW": "true", "USAGE_MODE": "boost"}
FABLE = "claude-fable-5-1"


def _pick(role, env, ticket=""):
    return office_model.pick_model(role, False, ticket, env, AFTER_WINDOW, lambda n: {})[0]


@pytest.mark.parametrize("role", sorted(office_model.OVERFLOW_ROLES))
def test_a_developer_overflow_job_runs_on_fable(role):
    model = _pick(role, {"OFFICE_MODEL": "claude-sonnet-5-5", **OVERFLOW})
    assert model == FABLE and office_model.fable_refusal(role, model, OVERFLOW) == ""


def test_the_overflow_roles_are_real_roles_and_never_a_reviewer_approver_or_merger():
    assert office_model.OVERFLOW_ROLES <= set(ROLE_NAMES)
    assert not office_model.OVERFLOW_ROLES & {"approver", "security-reviewer", "code-reviewer", "release-manager",
                                              "qa-tester", "chief-operating-officer", "tech-lead"}


@pytest.mark.parametrize("role", ["approver", "security-reviewer", "merge"]
                         + [r for r in ROLE_NAMES if r not in office_model.OVERFLOW_ROLES])
def test_every_other_role_is_refused_fable_from_every_source(role):
    for env in ({"OFFICE_MODEL": FABLE}, {"OFFICE_STRONG_MODEL": FABLE}, {"OFFICE_LIGHT_MODEL": FABLE}, dict(OVERFLOW)):
        assert "Fable" in office_model.fable_refusal(role, FABLE, env)  # even with overflow switched on
    assert office_model.fable_refusal(role, "claude-opus-5-5", OVERFLOW) == ""


@pytest.mark.parametrize("role", ["approver", "security-reviewer", "release-manager", "code-reviewer", "qa-tester"])
def test_overflow_never_picks_fable_for_other_roles(role):
    assert _pick(role, {"OFFICE_STRONG_MODEL": "claude-opus-5-5", **OVERFLOW}) != FABLE


def test_overflow_needs_the_flag_boost_mode_and_a_developer():
    base = {"OFFICE_MODEL": "claude-sonnet-5-5"}
    assert _pick("backend-developer", base) == "claude-sonnet-5-5"
    assert _pick("backend-developer", {**base, "OVERFLOW": "true"}) == "claude-sonnet-5-5"  # no boost mode
    assert _pick("backend-developer", {**base, "USAGE_MODE": "boost"}) == "claude-sonnet-5-5"  # no flag
    assert _pick("backend-developer", {**base, "OVERFLOW": "true", "USAGE_MODE": "essential"}) == "claude-sonnet-5-5"


TRIAL_TICKET = {"labels": [{"name": "model: fable"}, {"name": "opus"}]}
OFFICE_YML = (ROOT / ".github" / "workflows" / "office.yml").read_text(encoding="utf-8")


def _trial_pick(role):
    env = {"OFFICE_MODEL": "claude-sonnet-5-5", "OFFICE_STRONG_MODEL": "claude-opus-5-5"}
    model, why = office_model.pick_model(role, False, "5", env, AFTER_WINDOW, lambda n: TRIAL_TICKET)
    return model, office_model.fable_refusal(role, model, env, trial=why.endswith(office_model.TRIAL_WHY))


def test_the_trial_roles_are_every_planner_designer_and_developer_the_office_runs():
    developers = set(json.loads(OFFICE_YML.split("DEVELOPERS: '", 1)[1].split("'", 1)[0]))
    assert developers | {"product-manager", "solution-architect", "ui-designer", "conversation-designer"} \
        == office_model.TRIAL_ROLES
    assert office_model.TRIAL_ROLES <= set(ROLE_NAMES)


@pytest.mark.parametrize("role", sorted(office_model.TRIAL_ROLES))
def test_a_fable_trial_ticket_runs_its_spec_design_build_and_fix_jobs_on_fable(role):
    assert _trial_pick(role) == (office_model.FABLE, "")


@pytest.mark.parametrize("role", ["approver", "code-reviewer", "security-reviewer", "qa-tester", "merge"]
                         + [r for r in ROLE_NAMES if r not in office_model.TRIAL_ROLES])
def test_every_other_role_on_a_fable_trial_ticket_keeps_its_model_and_is_not_refused(role):
    model, refusal = _trial_pick(role)
    assert "fable" not in model and refusal == ""


def test_the_trial_model_does_not_open_overflow_fable_and_back():
    assert office_model.fable_refusal("product-manager", FABLE, dict(OVERFLOW)), "5.1 stays developer overflow only"
    assert office_model.fable_refusal("code-reviewer", office_model.FABLE, {}), "5.2 stays trial roles only"


def test_a_developer_given_fable_by_a_variable_outside_overflow_is_refused():
    assert office_model.fable_refusal("backend-developer", FABLE, {"OFFICE_MODEL": FABLE})


@pytest.mark.parametrize("variable", ["OFFICE_MODEL", "OFFICE_STRONG_MODEL", "OFFICE_LIGHT_MODEL"])
def test_the_trial_model_from_a_variable_without_the_label_is_refused(variable):
    env = {variable: office_model.FABLE}
    ticket = {"labels": [{"name": "opus"}] if variable == "OFFICE_STRONG_MODEL" else []}
    for role in ("product-manager", "ui-designer", "backend-developer"):
        model, why = office_model.pick_model(role, variable == "OFFICE_LIGHT_MODEL", "5", env, AFTER_WINDOW,
                                             lambda n: ticket)
        assert model == office_model.FABLE and not why.endswith(office_model.TRIAL_WHY)
        assert "model: fable" in office_model.fable_refusal(role, model, env, trial=False)


def _main_on_ticket(monkeypatch, capsys, env, labels):
    for key, value in {"MAX_TURNS": "30", "TICKET": "5", "GITHUB_REPOSITORY": "arvex/ARVEX", **env}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(office_model, "ALL_OPUS_UNTIL", datetime(2000, 1, 1, tzinfo=UTC))
    issue = json.dumps({"labels": [{"name": name} for name in labels]})
    monkeypatch.setattr(office_model.subprocess, "run",
                        lambda cmd, **kw: office_model.subprocess.CompletedProcess(cmd, 0, stdout=issue, stderr=""))
    monkeypatch.setattr(office_model.sys, "argv", ["office_model"])
    code = office_model.main()
    return code, capsys.readouterr()


def test_the_job_runs_the_trial_model_only_when_the_label_picked_it(monkeypatch, capsys):
    code, out = _main_on_ticket(monkeypatch, capsys, {"ROLE": "product-manager"}, ["model: fable"])
    assert code == 0 and f"model={office_model.FABLE}" in out.out
    code, out = _main_on_ticket(monkeypatch, capsys, {"ROLE": "product-manager", "OFFICE_MODEL": office_model.FABLE},
                                [])
    assert code == 1 and "::error::" in out.err and "model=" not in out.out


def test_the_job_fails_with_an_error_and_prints_no_model_output(monkeypatch, capsys):
    for key, value in {"ROLE": "approver", "OFFICE_STRONG_MODEL": FABLE, "MAX_TURNS": "30"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(office_model, "ALL_OPUS_UNTIL", datetime(2000, 1, 1, tzinfo=UTC))
    monkeypatch.setattr(office_model.sys, "argv", ["office_model"])
    assert office_model.main() == 1
    captured = capsys.readouterr()
    assert "::error::" in captured.err and "model=" not in captured.out


def test_a_developer_overflow_job_prints_the_fable_model(monkeypatch, capsys):
    for key, value in {"ROLE": "backend-developer", "MAX_TURNS": "30", **OVERFLOW}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(office_model, "ALL_OPUS_UNTIL", datetime(2000, 1, 1, tzinfo=UTC))
    monkeypatch.setattr(office_model.sys, "argv", ["office_model"])
    assert office_model.main() == 0
    assert f"model={FABLE}" in capsys.readouterr().out


# ------------------------------------------------------------------ HQ

def test_hq_shows_actual_line_drift_and_mode_and_drops_odd_values():
    state = {"plan_rules": {"at": "2026-11-12T21:05:00+11:00", "actual": 55.0, "line": 52.0, "drift": 3.0,
                            "mode": "normal", "reason": "ok"}}
    assert hq_data.plan_rules_view(state) == {"mode": "normal", "actual": 55.0, "line": 52.0, "drift": 3.0,
                                              "reason": "ok", "checked_at": "2026-11-12T21:05:00+11:00"}
    odd = {"plan_rules": {"mode": "off", "actual": "x", "line": True, "drift": None, "reason": 5, "at": 7}}
    assert hq_data.plan_rules_view(odd) == {"mode": "off", "actual": None, "line": None, "drift": None,
                                            "reason": "", "checked_at": None}
    assert hq_data.plan_rules_view({"plan_rules": {"mode": "<img>"}}) is None
    assert hq_data.plan_rules_view({}) is None and hq_data.plan_rules_view(None) is None


def test_hq_usage_block_carries_the_rules_and_the_day_follows_dst():
    block = hq_data.usage(NOW, [], {"plan_rules": {"mode": "boost", "at": "x", "actual": 1, "line": 9, "drift": -8}})
    assert block["rules"]["mode"] == "boost" and hq_data.usage(NOW, [])["rules"] is None
    # Sunday 5 Apr 2026, 9:30 am (AEST, after the clocks went back) is still day 6, which ends Sun 10:00
    assert hq_data.usage_day(mel(2026, 4, 5, 9, 30))["day"] == 6
    assert hq_data.usage_day(mel(2026, 4, 5, 10, 0))["day"] == 7
    assert hq_data.usage_day(mel(2026, 10, 4, 9, 30))["day"] == 6
    assert hq_data.usage_day(mel(2026, 10, 4, 10, 0))["day"] == 7
