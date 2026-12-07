"""The needs-info sweep's ready target and per-run max (#2373): fake Gitea, fake clock. No network."""

import pytest

from arvex.skills._office_control_labels import MAX_READY_TARGET
from scripts.office.needs_info_sweep import MOST_READY_TARGET
from tests.test_office_needs_info_sweep_run import FakeGitea, issue, run, sweep_log


@pytest.fixture(autouse=True)
def _no_env_limits(monkeypatch):
    for name in ("OFFICE_NEEDS_INFO_READY_TARGET", "OFFICE_NEEDS_INFO_SWEEP_MAX", "OFFICE_NEEDS_INFO_SWEEP"):
        monkeypatch.delenv(name, raising=False)


def ready_and_parked(ready, parked):
    return FakeGitea(*(issue(n, "office-queue") for n in range(1000, 1000 + ready)),
                     *(issue(n, "needs-info", days=n % 30) for n in range(1, parked + 1)))


def requeued(gitea, parked):
    return sum(1 for n in range(1, parked + 1) if "office-queue" in gitea.labels(n))


@pytest.mark.parametrize("ready, moved", [(12, 10), (35, 5)])
async def test_target_40_moves_up_to_10_and_never_past_the_target(tmp_path, ready, moved):
    gitea = ready_and_parked(ready, 50)
    done = await run(gitea, tmp_path)
    assert requeued(gitea, 50) == moved and done.note.count("#") == moved
    assert sweep_log(tmp_path)[-1] == f"2026-12-04T10:00:00Z ready {ready} of 40"


@pytest.mark.parametrize("ready", [10, 12])
async def test_no_change_once_the_target_is_ready(tmp_path, ready):
    gitea = ready_and_parked(ready, 3)
    gitea.variables["OFFICE_NEEDS_INFO_READY_TARGET"] = "10"
    done = await run(gitea, tmp_path)
    assert requeued(gitea, 3) == 0 and "needs-info sweep" not in done.note
    assert sweep_log(tmp_path) == [f"2026-12-04T10:00:00Z ready {ready} of 10"]


async def test_the_repo_variable_wins_over_the_env_and_the_env_works_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_NEEDS_INFO_READY_TARGET", "14")
    monkeypatch.setenv("OFFICE_NEEDS_INFO_SWEEP_MAX", "3")
    gitea = ready_and_parked(12, 20)
    await run(gitea, tmp_path)
    assert requeued(gitea, 20) == 2  # 14 - 12
    gitea, again = ready_and_parked(2, 20), tmp_path / "again"  # a fresh log: these tickets were never swept
    gitea.variables["OFFICE_NEEDS_INFO_READY_TARGET"] = "30"
    again.mkdir()
    await run(gitea, again)
    assert requeued(gitea, 20) == 3  # the .env's max of 3, the variable's target of 30
    assert sweep_log(again)[-1] == "2026-12-04T10:00:00Z ready 2 of 30"


@pytest.mark.parametrize("name, value, default, most", [("OFFICE_NEEDS_INFO_READY_TARGET", "forty", 40, 500),
                                                        ("OFFICE_NEEDS_INFO_READY_TARGET", "0", 40, 500),
                                                        ("OFFICE_NEEDS_INFO_READY_TARGET", "501", 40, 500),
                                                        ("OFFICE_NEEDS_INFO_SWEEP_MAX", "-2", 10, 25),
                                                        ("OFFICE_NEEDS_INFO_SWEEP_MAX", "100", 10, 25)])
async def test_a_bad_value_falls_back_to_the_default_and_the_note_says_so(tmp_path, name, value, default, most):
    gitea = ready_and_parked(12, 50)
    gitea.variables[name] = value
    done = await run(gitea, tmp_path)
    assert requeued(gitea, 50) == 10  # the defaults: target 40, 10 a run
    assert f"{name} isn't a whole number from 1 to {most}, so {default} is used" in done.note


async def test_a_typo_in_the_max_from_the_env_cannot_send_every_parked_ticket_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_NEEDS_INFO_SWEEP_MAX", "100")
    monkeypatch.setenv("OFFICE_NEEDS_INFO_READY_TARGET", "500")
    gitea = ready_and_parked(0, 60)
    await run(gitea, tmp_path)
    assert requeued(gitea, 60) == 10  # the default max, not 60


async def test_the_highest_allowed_values_are_used(tmp_path):
    gitea = ready_and_parked(0, 30)
    gitea.variables.update({"OFFICE_NEEDS_INFO_SWEEP_MAX": "25", "OFFICE_NEEDS_INFO_READY_TARGET": "500"})
    done = await run(gitea, tmp_path)
    assert requeued(gitea, 30) == 25 and "isn't a whole number" not in done.note


def test_the_sweep_takes_every_target_the_voice_command_can_set():
    assert MOST_READY_TARGET == MAX_READY_TARGET


async def test_a_bad_value_is_named_even_when_nothing_moves(tmp_path):
    gitea = ready_and_parked(45, 1)
    gitea.variables["OFFICE_NEEDS_INFO_SWEEP_MAX"] = "lots"
    done = await run(gitea, tmp_path)
    assert requeued(gitea, 1) == 0 and "OFFICE_NEEDS_INFO_SWEEP_MAX isn't a whole number" in done.note
