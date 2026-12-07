"""The office alarm never says "stuck" and "back to normal" in one push (#2353). No network: ntfy is a fake."""

import json

from arvex.notify import Urgency
from arvex.watch.alarm_checks_text import alarm_text
from arvex.watch.local_checks_text import local_text
from arvex.watch.office_checks import Problem
from scripts.office_alarm_push import _tell

T0, T1 = "2026-12-03T02:00:00Z", "2026-12-03T03:00:00Z"


class FakeNtfy:
    configured = True

    def __init__(self, ok=(True, True)):
        self.ok, self.sent = list(ok), []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok.pop(0)


def states(problem, recovered):
    old = {"v": 1, "problems": {recovered: {"since": T0, "told": T0}}, "cooldown": {}, "last_run": T0}
    new = {"v": 1, "problems": {problem: {"since": T1, "told": T1}}, "cooldown": {recovered: T1}, "last_run": T1}
    return old, new


async def test_a_round_with_one_problem_and_one_recovery_sends_two_pushes(tmp_path):
    old, new = states("merges_stopped", "runner_offline")
    ntfy = FakeNtfy()
    out = await _tell(tmp_path / "s.json", old, new, [Problem("merges_stopped", True, 50)], ["runner_offline"],
                      "summary", alarm_text, ntfy, False)
    assert out == "summary; push: sent"
    assert [t for t, _ in ntfy.sent] == ["The office is stuck: nothing merged for 50 minutes.",
                                         "Back to normal: the test runners are back online."]
    assert [u for _, u in ntfy.sent] == [Urgency.URGENT, Urgency.NORMAL]
    assert not any("stuck" in t and "Back to normal" in t for t, _ in ntfy.sent)
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8")) == new


async def test_the_local_check_splits_too_and_a_dry_run_sends_nothing(tmp_path):
    old, new = states("hq_stale", "runner_unseen:DILSHAN-2")
    ntfy = FakeNtfy()
    out = await _tell(tmp_path / "s.json", old, new, [Problem("hq_stale", False, 25)], ["runner_unseen:DILSHAN-2"],
                      "s", local_text, ntfy, True)
    assert ntfy.sent == [] and not (tmp_path / "s.json").exists()
    first, second = out.split("would send: ")[1].split(" | ")
    assert "stuck" in first and "Back to normal" not in first and second.startswith("Back to normal")
    await _tell(tmp_path / "s.json", old, new, [Problem("hq_stale", False, 25)], ["runner_unseen:DILSHAN-2"],
                "s", local_text, ntfy, False)
    assert len(ntfy.sent) == 2 and "stuck" in ntfy.sent[0][0] and ntfy.sent[1][0].startswith("Back to normal")


async def test_a_lost_recovery_push_is_tried_again_but_the_problem_is_not(tmp_path):
    old, new = states("merges_stopped", "runner_offline")
    out = await _tell(tmp_path / "s.json", old, new, [Problem("merges_stopped", True, 50)], ["runner_offline"],
                      "summary", alarm_text, FakeNtfy(ok=(True, False)), False)
    assert "sent in part" in out
    saved = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert saved["problems"]["merges_stopped"]["told"] == T1  # told: not again
    assert saved["problems"]["runner_offline"] == old["problems"]["runner_offline"]  # back to normal: next run
    assert "runner_offline" not in saved["cooldown"]


async def test_a_recovery_with_no_text_sends_no_empty_push(tmp_path):
    old, new = states("merges_stopped", "no_such_check")  # an id with no "back to normal" line
    ntfy = FakeNtfy()
    out = await _tell(tmp_path / "s.json", old, new, [Problem("merges_stopped", True, 50)], ["no_such_check"],
                      "summary", alarm_text, ntfy, False)
    assert out == "summary; push: sent"
    assert [t for t, _ in ntfy.sent] == ["The office is stuck: nothing merged for 50 minutes."]
