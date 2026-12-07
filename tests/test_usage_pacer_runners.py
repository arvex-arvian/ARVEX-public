"""The usage pacer's step 3 (#2289, PR 2b): DILSHAN's runners to full on the way up, back to light on the way down,
only on a change, never blocking the round. A fake light/full helper, a fake clock, no processes."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.test_usage_pacer_step import Gitea, repo, step, usage_pacer, watch_comment

runners = step.usage_pacer_runners
MEL = usage_pacer.usage_plan.MELBOURNE
SAT = datetime(2026, 12, 5, 12, 0, tzinfo=MEL)  # Saturday noon: DILSHAN may go full
MON_0859 = datetime(2026, 12, 7, 8, 59, tzinfo=MEL)
MON_0900 = datetime(2026, 12, 7, 9, 0, tzinfo=MEL)
NAMES = ["DILSHAN-2", "DILSHAN-3"]


class Mode:
    """runner_mode_async's stand-in: records each start; `wait` makes it hold, `fail` makes it raise."""

    def __init__(self, before=None, wait="", fail=None):
        self.calls, self.before, self.wait, self.fail = [], before, wait, fail

    def _start(self, what, names):
        self.calls.append((what, list(names)))
        if self.fail:
            raise self.fail
        return [] if self.wait else list(names)

    def drain(self, names):
        return self._start("light", names)

    def undrain(self, names):
        return self._start("full", names)

    def held(self, names, mode="light"):
        return self.wait

    def current_mode(self):
        return self.before


def follow(old_step, new_step, now=SAT, mode=None, extra=None):
    mode, logs = mode or Mode(), []
    old = {"step": old_step, "changed_at": now.timestamp() - 1200, **(extra or {})}
    new = {"step": new_step, "changed_at": now.timestamp()}
    return runners.follow(old, new, now, logs.append, mode), mode, logs


def test_up_to_step_3_starts_full_once_and_staying_there_starts_nothing():
    state, mode, logs = follow(2, 3)
    assert mode.calls == [("full", NAMES)] and "pending" not in state
    assert logs == ["usage pacer: DILSHAN-2, DILSHAN-3 to full mode (started; running jobs finish)"]
    state, mode, logs = follow(3, 3, extra=state)
    assert mode.calls == [] and logs == []


@pytest.mark.parametrize("old, new", [(3, 2), (3, 0)])  # the gap closed, or the pacer went off
def test_down_from_step_3_starts_light_once(old, new):
    state, mode, logs = follow(old, new)
    assert mode.calls == [("light", NAMES)] and logs[0].endswith("to light mode (started; running jobs finish)")
    state, mode, _ = follow(new, max(new - 1, 0), extra=state)
    assert mode.calls == []  # 2 -> 1 changes no runners


def test_steps_that_never_cross_3_change_no_runners():
    for old, new in [(0, 1), (1, 2), (2, 1), (2, 2), (1, 0)]:
        assert follow(old, new)[1].calls == []


def test_9am_on_a_weekday_puts_dilshan_back_to_light_even_if_it_was_full_before():
    # 08:59 Monday: step 3 holds, nothing started; 09:00: the ladder caps it at 2, and work hours always mean light
    assert follow(3, 3, MON_0859, extra={"before": "full"})[1].calls == []
    state, mode, _ = follow(3, 2, MON_0900, extra={"before": "full"})
    assert mode.calls == [("light", NAMES)] and "before" not in state


def test_dilshan_already_full_before_step_3_is_left_full_outside_work_hours():
    state, mode, _ = follow(2, 3, mode=Mode(before="full"))
    assert state["before"] == "full"
    state, mode, logs = follow(3, 2, extra=state)
    assert mode.calls == [] and logs == [] and "before" not in state and "pending" not in state


def test_a_change_that_must_wait_is_kept_and_tried_again_until_it_starts():
    state, mode, logs = follow(2, 3, mode=Mode(wait="DILSHAN-2 still draining"))
    assert state["pending"] == "full" and state["step"] == 3
    assert logs == ["usage pacer: runner change to full waits: DILSHAN-2 still draining"]
    state, mode, _ = follow(3, 3, extra=state)  # next round: the drain is over
    assert mode.calls == [("full", NAMES)] and "pending" not in state


def test_a_guard_holds_a_pending_full_mode_so_the_battery_guards_light_stays():
    state, _, _ = follow(2, 3, mode=Mode(wait="DILSHAN-2 still draining"))
    mode, logs = Mode(), []
    old = {**state, "changed_at": SAT.timestamp() - 1200}
    state = runners.follow(old, {"step": 3, "changed_at": old["changed_at"]}, SAT, logs.append, mode,
                           ["battery guard"])
    assert mode.calls == [] and state["pending"] == "full"
    assert logs == ["usage pacer: runner change to full waits: held by battery guard"]
    state, mode, _ = follow(3, 3, extra=state)  # the guard is gone: it starts
    assert mode.calls == [("full", NAMES)] and "pending" not in state


def test_a_start_that_fails_is_logged_the_step_stands_and_it_is_tried_again():
    state, mode, logs = follow(2, 3, mode=Mode(fail=OSError("access denied")))
    assert state["step"] == 3 and state["pending"] == "full"
    assert logs == ["usage pacer: runner change failed: OSError"]  # the error type only, never its text
    state, mode, _ = follow(3, 2, extra=state)  # the gap closed before it ever started: light replaces it
    assert mode.calls == [("light", NAMES)] and "pending" not in state


def test_odd_saved_state_is_step_0_and_starts_nothing():
    for old in (None, [], {"step": "3"}, {"step": True}):
        assert runners.follow(old, {"step": 2, "changed_at": 0}, SAT, print, Mode()) == {"step": 2, "changed_at": 0}


def test_the_round_reaches_step_3_on_saturday_and_opens_dilshan_without_waiting(tmp_path, monkeypatch):
    monkeypatch.setattr(step, "STEP_FILE", tmp_path / "web" / "usage-pacer.json")
    repo(tmp_path)
    rows = [[(SAT - timedelta(minutes=20)).isoformat(timespec="seconds"), 55.0, "plan"]]  # about 15 behind
    state = {"usage_pacer": {"step": 2, "changed_at": SAT.timestamp() - 1200}}
    mode, logs = Mode(), []
    v = step.check(Gitea(comments=[watch_comment(rows)]), logs.append, SAT, tmp_path, state=state, runners=mode)
    assert v["step"] == 3 and state["usage_pacer"]["step"] == 3 and mode.calls == [("full", NAMES)]
    assert logs[0].endswith(" step 3") and logs[1].startswith("usage pacer: DILSHAN-2, DILSHAN-3 to full mode")
    v = step.check(Gitea(comments=[watch_comment(rows)]), logs.append, SAT + timedelta(minutes=10), tmp_path,
                   state=state, runners=mode)
    assert v["step"] == 3 and len(mode.calls) == 1  # 3 -> 3: nothing new
