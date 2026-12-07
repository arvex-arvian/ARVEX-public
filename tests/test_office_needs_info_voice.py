"""The needs-info sweep by voice (#2373): the switch and "how many moved today?". Fake Gitea, a temp data folder."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.office_control import OfficeControlSkill
from arvex.skills.office_status import OfficeStatusSkill
from arvex.tools import Tier
from arvex.watch.gitea import GiteaError
from arvex.watch.needs_info_log import LOG_FILE
from tests.test_office_autoqueue_voice import FakeVariables

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, stop clearing needs-info", "sweep off"), ("stop clearing the needs info tickets", "sweep off"),
    ("turn off the needs-info sweep", "sweep off"),
    ("start clearing needs-info", "sweep on"), ("resume clearing needs info.", "sweep on"),
])
def test_the_switch_phrases(text, wanted):
    assert OfficeControlSkill().match(text) == wanted
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_control"


def test_the_switch_needs_a_yes():
    assert {OfficeControlSkill().tier_for(r) for r in ("sweep off", "sweep on")} == {Tier.CONFIRM}


async def test_stop_sets_the_variable_to_false_and_start_to_true_creating_it_once():
    gitea = FakeVariables()
    skill, ctx = OfficeControlSkill(client=gitea), SkillContext()
    assert "won't clear needs-info" in await skill.run(ctx, "sweep off")
    assert gitea.variables == {"OFFICE_NEEDS_INFO_SWEEP": "false"}
    assert "again" in await skill.run(ctx, "sweep on")
    assert gitea.variables == {"OFFICE_NEEDS_INFO_SWEEP": "true"}
    assert gitea.calls[:2] == [("PUT", "/actions/variables/OFFICE_NEEDS_INFO_SWEEP"),
                               ("POST", "/actions/variables/OFFICE_NEEDS_INFO_SWEEP")]


async def test_a_refused_token_says_so():
    gitea = FakeVariables(existing={"OFFICE_NEEDS_INFO_SWEEP": "true"}, fail=GiteaError(403))
    assert "token" in await OfficeControlSkill(client=gitea).run(SkillContext(), "sweep off")
    assert gitea.variables == {"OFFICE_NEEDS_INFO_SWEEP": "true"}


# -- the ready target

@pytest.mark.parametrize("text, number", [
    ("ARVEX, set the ready target to 30", 30), ("set the ready target to 40.", 40),
    ("set the office ready target to 25 tickets", 25), ("could you set ready target to 12", 12),
])
def test_the_target_phrases(text, number):
    assert OfficeControlSkill().match(text) == ("target", number)
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_control"


def test_setting_the_target_needs_a_yes():
    assert OfficeControlSkill().tier_for(("target", 30)) == Tier.CONFIRM


async def test_the_target_phrase_sets_the_variable_creating_it_once():
    gitea = FakeVariables()
    skill, ctx = OfficeControlSkill(client=gitea), SkillContext()
    assert "ready target is 30" in await skill.run(ctx, ("target", 30))
    assert gitea.variables == {"OFFICE_NEEDS_INFO_READY_TARGET": "30"}
    assert "ready target is 45" in await skill.run(ctx, ("target", 45))
    assert gitea.variables == {"OFFICE_NEEDS_INFO_READY_TARGET": "45"}
    assert gitea.calls == [("PUT", "/actions/variables/OFFICE_NEEDS_INFO_READY_TARGET"),
                           ("POST", "/actions/variables/OFFICE_NEEDS_INFO_READY_TARGET"),
                           ("PUT", "/actions/variables/OFFICE_NEEDS_INFO_READY_TARGET")]


@pytest.mark.parametrize("number", [0, 501, 4000])
async def test_a_target_out_of_range_changes_nothing(number):
    gitea = FakeVariables(existing={"OFFICE_NEEDS_INFO_READY_TARGET": "40"})
    assert "left it as it was" in await OfficeControlSkill(client=gitea).run(SkillContext(), ("target", number))
    assert gitea.calls == [] and gitea.variables == {"OFFICE_NEEDS_INFO_READY_TARGET": "40"}


async def test_a_refused_token_on_the_target_says_so():
    gitea = FakeVariables(existing={"OFFICE_NEEDS_INFO_READY_TARGET": "40"}, fail=GiteaError(403))
    assert "token" in await OfficeControlSkill(client=gitea).run(SkillContext(), ("target", 30))
    assert gitea.variables == {"OFFICE_NEEDS_INFO_READY_TARGET": "40"}


# -- how many moved today

@pytest.mark.parametrize("text", ["ARVEX, how many needs-info tickets moved today?",
                                  "how many needs info tickets were moved today",
                                  "did the office clear any needs-info tickets today?"])
def test_the_question_goes_to_office_status(text):
    assert OfficeStatusSkill().match(text) == ("swept", False)
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_status"


def status(tmp_path):
    return OfficeStatusSkill(now=lambda: NOW, data_dir=tmp_path)


async def test_todays_moves_are_counted_in_local_time_from_the_log(tmp_path):
    (tmp_path / LOG_FILE).write_text("2026-12-03T17:00:00Z requeuing #1 Yesterday here\n"  # 22:30 on the 3rd
                                     "2026-12-03T19:00:00Z requeuing #2 Today here\n"  # 00:30 on the 4th
                                     "2026-12-04T09:00:00Z requeuing #3 B\n"
                                     "2026-12-04T09:00:01Z FAILED #3 (HTTP 403)\n"
                                     "2026-12-04T10:00:00Z waiting #4 C\n", encoding="utf-8")
    assert await status(tmp_path).run(SkillContext(), ("swept", False)) == (
        "1 needs-info ticket went back to the queue for a re-spec today, and 1 now waits on you.")
    with (tmp_path / LOG_FILE).open("a", encoding="utf-8") as log:
        log.write("2026-12-04T10:00:00Z ready 12 of 40\n")
    assert await status(tmp_path).run(SkillContext(), ("swept", False)) == (
        "1 needs-info ticket went back to the queue for a re-spec today, and 1 now waits on you. "
        "12 ready of target 40.")


async def test_no_log_yet_is_none_moved_and_an_unreadable_one_says_so(tmp_path, monkeypatch):
    assert await status(tmp_path).run(SkillContext(), ("swept", False)) == "No needs-info tickets moved today."
    (tmp_path / LOG_FILE).write_text("2026-12-04T09:00:00Z requeuing #3 B\n", encoding="utf-8")

    def locked(*args, **kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "read_text", locked)
    assert await status(tmp_path).run(SkillContext(), ("swept", False)) == (
        "I couldn't read the needs-info sweep's log.")  # never "none moved" on a guess
    monkeypatch.undo()
    no_data = OfficeStatusSkill(now=lambda: NOW)
    assert await no_data.run(SkillContext(), ("swept", False)) == "I couldn't read the needs-info sweep's log."
