"""#2187: a busy office's Delivery Lead round stays near 5 minutes. 27 Nov: rounds of 535 s and 804 s, with the speed
guard at 225 s, the conflict guard at 194 s and the burn guard at 190 s. Fakes only: no Gitea, no git, no HQ."""

import importlib.util
import json
import pathlib
import sys
import threading
import time
import types

from .test_office_pc_round_budget import office, pr  # noqa: F401  (office is a fixture)

SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def test_a_guard_that_keeps_calling_gitea_stops_at_its_own_budget(office, monkeypatch):  # noqa: F811
    calls = []

    def burn(gitea, push, log, state):  # a burn guard reading page after page of a slow Gitea
        for page in range(100):
            gitea("GET", f"/repos/x/y/pulls?page={page}")
            calls.append(page)
            office.clock.now += 20

    office.dl.GUARD_STEP_BUDGET = 60
    monkeypatch.setitem(sys.modules, "burn_guard", types.SimpleNamespace(check=burn))
    office.dl.main(clock=office.clock)
    assert len(calls) == 3  # 0, 20 and 40 s in; the call at 60 s would start past the budget
    assert any(line.startswith("burn guard stopped after its 60 s budget") for line in office.logs)
    assert "model_guard" in office.ran  # the next guards still run, each with its own budget


def test_a_guard_that_used_most_of_its_budget_holds_back_no_other_step(office, monkeypatch):  # noqa: F811
    def burn(gitea, push, log, state):
        office.clock.now += 59  # nearly all of its own budget, then it ends

    office.dl.GUARD_STEP_BUDGET = 60
    monkeypatch.setitem(sys.modules, "burn_guard", types.SimpleNamespace(check=burn))
    office.dl.main(clock=office.clock)
    assert not any("stopped after its" in line for line in office.logs)
    assert {"model_guard", "runner_guard", "digest_guard"} <= set(office.ran)


def test_the_conflict_guard_starts_no_new_pr_after_its_budget(office, monkeypatch):  # noqa: F811
    office.prs = [pr(n) for n in range(1, 9)]
    seen = []

    def drop(prs, held, out_of_time):
        for p in prs:
            if out_of_time():
                break
            seen.append(p["number"])
            office.clock.now += 40
        return []

    office.dl.CONFLICT_BUDGET = 90
    monkeypatch.setattr(office.dl, "drop_conflicted", drop)
    office.dl.main(clock=office.clock)
    assert len(seen) == 3  # 0, 40 and 80 s in; at 120 s the rest wait a round


def alarm_guards(calls):
    """Fake runner guard, promise guard, digest and red tickets that each make one Gitea read through the round."""
    def fake(name):
        def step(gitea, *args, **kwargs):
            gitea("GET", f"/{name}")
            calls.append(name)
        return types.SimpleNamespace(check=step)
    return {name: fake(name) for name in ("runner_guard", "promise_guard", "digest_guard", "red_tickets")}


def test_a_busy_round_past_the_guard_budget_still_raises_its_alarms(office, monkeypatch):  # noqa: F811
    """#2187 review: with GUARD_BUDGET at 4 min, a busy round reached the digest and red tickets past it, and their
    Gitea calls, the runner guard ("stuck office") and the promise guard were all skipped, round after round."""
    def slow_merge_step(*args, **kwargs):  # no budget: it reads every open PR's files on a busy Gitea
        office.clock.now += office.dl.GUARD_BUDGET + 30
        return "nothing to hand over"

    calls = []
    monkeypatch.setattr(office.dl, "merge_step", slow_merge_step)
    for name, fake in alarm_guards(calls).items():
        monkeypatch.setitem(sys.modules, name, fake)
    office.dl.main(clock=office.clock)
    assert calls == ["runner_guard", "promise_guard", "digest_guard", "red_tickets"]
    assert all(("GET", f"/{name}") in office.gitea for name in calls)
    for g in ("merge audit", "model guard", "auto bug tickets", "milestone guard"):
        assert f"{g} skipped: round budget" in office.logs  # the optional guards still wait for the next round
    assert "claude app guard skipped: round budget" not in office.logs  # #1539: a skip would look like sleep


def test_the_alarms_start_no_gitea_call_past_the_alert_budget(office, monkeypatch):  # noqa: F811
    def very_slow_merge_step(*args, **kwargs):
        office.clock.now += office.dl.ALERT_BUDGET
        return "nothing to hand over"

    calls = []
    monkeypatch.setattr(office.dl, "merge_step", very_slow_merge_step)
    for name, fake in alarm_guards(calls).items():
        monkeypatch.setitem(sys.modules, name, fake)
    office.dl.main(clock=office.clock)
    assert calls == []
    assert {"runner guard skipped: round budget", "promise guard skipped: round budget", "digest skipped: RoundBudget",
            "red tickets skipped: RoundBudget"} <= set(office.logs)
    assert office.state()["round_seconds"] < 600  # still saved, before the 10-minute red


def test_a_guards_last_call_and_push_end_within_the_lines_the_round_promises():
    """#2187 review: a guard's budget is checked when a call starts, so one starting just under its line can still run
    that call to its 60 s timeout and push (PUSH_TIMEOUT). Optional guards end by 5.5 min, the alarms before the red."""
    spec = importlib.util.spec_from_file_location("dl_consts", SCRIPTS / "delivery_lead.py")
    src = spec.loader.get_source("dl_consts")
    values = {}
    for name in ("ROUND_BUDGET", "GUARD_BUDGET", "ALERT_BUDGET", "CONFLICT_BUDGET", "PUSH_TIMEOUT"):
        line = next(x for x in src.splitlines() if x.startswith(name + " ="))
        values[name] = eval(line.split("=", 1)[1].split("#")[0])  # noqa: S307 - our own constants
    gitea_timeout = 60
    assert values["GUARD_BUDGET"] + gitea_timeout + values["PUSH_TIMEOUT"] <= 5.5 * 60
    assert values["GUARD_BUDGET"] < values["ALERT_BUDGET"]
    assert values["ALERT_BUDGET"] + gitea_timeout + values["PUSH_TIMEOUT"] <= 9 * 60  # the worst case in lead_round
    assert values["CONFLICT_BUDGET"] < values["ROUND_BUDGET"]


def test_the_speed_guard_check_ends_in_time_when_gitea_never_answers(tmp_path, monkeypatch):
    """#2187 review: the cap was only tested on timed(); here the whole check() runs with a Gitea read that hangs."""
    spec = importlib.util.spec_from_file_location("speed_guard_hang", SCRIPTS / "speed_guard.py")
    sg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sg)
    monkeypatch.setattr(sg, "TIMEOUT", 0.2)
    release = threading.Event()

    def hung_call(method, path, timeout=None):  # a trickling answer: never done while the round waits
        release.wait(10)

    started = time.monotonic()
    try:
        sg.check(hung_call, lambda *a: None, lambda *a: None, now=1.0, hq_fetch=lambda: None,
                 state_path=tmp_path / "speed.json", round_path=tmp_path / "round.json", wal_path=tmp_path / "wal")
    finally:
        release.set()  # let the left-running read end
    assert time.monotonic() - started < 2
    assert json.loads((tmp_path / "speed.json").read_text(encoding="utf-8"))["gitea"] == 0.2  # recorded as TIMEOUT


def test_the_speed_guards_reads_stop_at_their_cap_however_slow_the_answer():
    spec = importlib.util.spec_from_file_location("speed_guard_cap", SCRIPTS / "speed_guard.py")
    sg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sg)
    started = time.monotonic()
    assert sg.timed(lambda: time.sleep(5), cap=0.2) == float(sg.TIMEOUT)  # a trickling answer counts as slow
    assert time.monotonic() - started < 2
    assert sg.timed(lambda: None, cap=1.0) < 1.0

    def broken():
        raise OSError("no route")

    assert sg.timed(broken, cap=1.0) == float(sg.TIMEOUT)
