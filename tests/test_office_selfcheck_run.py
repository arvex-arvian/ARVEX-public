"""One whole office self-check run (#1246): once per problem, once when it clears, with a fake Gitea and ntfy."""

import json
from datetime import timedelta

import pytest

from arvex.notify import Urgency
from arvex.watch.gitea import GiteaError
from scripts.office_alarm import SELF_EVERY

from .office_selfcheck_helpers import SHA, world  # noqa: F401


async def test_a_healthy_run_pushes_nothing_and_saves_only_ids_and_times(world):  # noqa: F811
    out = await world.run()
    assert "problems: none" in out and "push: none needed" in out and world.ntfy.sent == []
    assert world.saved()["problems"] == {}


async def test_one_push_per_problem_then_silence_then_one_when_it_clears(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    await world.run()
    assert world.pushes() == ["Office workflows switched off: release.yml."]
    assert world.ntfy.sent[0][1] is Urgency.URGENT
    for _ in range(30):
        await world.run(hours=1)
    assert len(world.ntfy.sent) == 1  # a day later, no repeat
    world.gitea.workflows["release.yml"] = "active"
    await world.run(hours=1)
    assert world.pushes()[1:] == ["Back to normal: switched on again: release.yml."]
    await world.run(hours=1)
    assert len(world.ntfy.sent) == 2


async def test_a_second_workflow_going_off_is_news_while_the_first_is_open(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    await world.run()
    world.gitea.workflows["ci.yml"] = "disabled_manually"
    await world.run(hours=1)
    assert world.pushes()[1] == "Office workflows switched off: ci.yml."


async def test_a_pr_that_gets_ci_or_closes_clears(world):  # noqa: F811
    world.gitea.prs = [(1148, SHA), (1149, "b" * 40)]
    await world.run()
    assert "PRs: 1148, 1149." in world.pushes()[0] and world.ntfy.sent[0][1] is Urgency.NORMAL
    world.gitea.ci_runs = {SHA: ["success"]}
    world.gitea.prs = [(1148, SHA)]
    await world.run(hours=1)
    assert world.pushes()[1] == "Back to normal: CI has run, or the PR closed: 1148, 1149."


async def test_ci_started_by_a_dispatch_counts(world):  # noqa: F811
    world.gitea.prs = [(1148, SHA)]
    world.gitea.ci_runs = {SHA: ["success"]}
    await world.run()
    assert world.ntfy.sent == []


async def test_a_cancelled_run_is_no_ci(world):  # noqa: F811
    world.gitea.prs = [(1148, SHA)]
    world.gitea.ci_runs = {SHA: ["cancelled"]}
    await world.run()
    assert "1148" in world.pushes()[0]


async def test_release_overdue_pushes_and_clears_with_a_new_release(world):  # noqa: F811
    world.gitea.release_hours_ago = 60
    await world.run()
    assert world.pushes() == ["The weekly release has been due for 30 hours and hasn't come."]
    world.gitea.release_hours_ago = 1
    await world.run(hours=1)
    assert world.pushes()[1] == "Back to normal: the release is out."


@pytest.mark.parametrize("nightly, ahead", [([("failure", 30), ("success", 54)], 3), ([("success", 30)], 0), ([], 3)])
async def test_a_red_nightly_or_no_merges_are_no_release_due(world, nightly, ahead):  # noqa: F811
    world.gitea.release_hours_ago, world.gitea.nightly, world.gitea.ahead = 60, nightly, ahead
    await world.run()
    assert world.ntfy.sent == []


async def test_a_release_due_after_a_quiet_spell_gets_its_day(world):  # noqa: F811
    world.gitea.release_hours_ago, world.gitea.nightly = 24 * 21, [("success", 3)]
    await world.run()
    assert world.ntfy.sent == []
    world.gitea.nightly = [("success", 25)]  # the fake's times follow the clock, so age the nightly by hand
    await world.run(hours=1)
    assert world.pushes() == ["The weekly release has been due for 25 hours and hasn't come."]


async def test_stopped_timers_are_told(world):  # noqa: F811
    world.gitea.timer_minutes_ago = 60 * 24 * 7
    await world.run()
    assert world.pushes()[0].startswith("Office timers have stopped running: office-automerge.yml, office-ci.yml")


async def test_runs_only_once_an_hour_on_the_five_minute_task(world):  # noqa: F811
    assert await world.run() is not None
    calls = len(world.gitea.calls)
    assert await world.run(hours=5 / 60) is None
    assert await world.run(hours=(SELF_EVERY - timedelta(minutes=6)).total_seconds() / 3600) is None
    assert len(world.gitea.calls) == calls
    assert await world.run(hours=2 / 60) is not None


async def test_a_push_that_fails_is_tried_on_the_next_tick_not_in_an_hour(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    world.ntfy.ok = False
    out = await world.run()
    assert "skipped" in out and world.saved()["last_run"] is None
    world.ntfy.ok = True
    await world.run(hours=5 / 60)
    assert len(world.ntfy.sent) == 2 and world.saved()["problems"]["workflow_disabled:release.yml"]["told"]


async def test_no_ntfy_set_up_still_runs_and_loses_nothing(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    world.ntfy = None
    out = await world.run()
    assert "skipped" in out and world.saved()["problems"]["workflow_disabled:release.yml"]["told"] is None


async def test_nothing_clears_while_gitea_cant_be_read(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    await world.run()
    world.gitea.broken = {"/actions/workflows": GiteaError(500)}
    out = await world.run(hours=1)
    assert "some parts unreadable" in out and len(world.ntfy.sent) == 1
    assert "workflow_disabled:release.yml" in world.saved()["problems"]


async def test_office_alerts_off_silences_it(world):  # noqa: F811
    world.alerts_path.write_text(json.dumps({"v": 1, "mode": "off", "problems": {}, "last_ok": None}))
    world.gitea.workflows["release.yml"] = "disabled_manually"
    await world.run()
    assert world.ntfy.sent == []


async def test_dry_run_runs_now_sends_and_saves_nothing(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    await world.run()
    world.gitea.workflows["ci.yml"] = "disabled_manually"
    before = world.state_path.read_text()
    out = await world.run(hours=0.01, dry_run=True)
    assert "would send" in out and len(world.ntfy.sent) == 1 and world.state_path.read_text() == before


async def test_the_output_and_the_state_hold_only_ids_and_times(world):  # noqa: F811
    world.gitea.workflows["release.yml"] = "disabled_manually"
    out = await world.run()
    assert out == ("self-check: behind:UNKNOWN; problems: workflow_disabled:release.yml; "
                   "back to normal: none; push: sent")
    assert set(world.saved()) == {"v", "problems", "cooldown", "last_run"}
