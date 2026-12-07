""""Did the offline check pass?" (#36): the last saved offline check, read out; never run, broken and refused."""

import json
import socket
import time
from datetime import date

import pytest

from arvex.offline_check import Step
from arvex.offline_check_result import STEPS, from_steps, save
from arvex.skills import SkillContext, discover
from arvex.skills.backup_brain import BackupBrainSkill
from arvex.skills.offline_bench import OfflineBenchSkill
from arvex.skills.offline_check_last import SAID_BROKEN, SAID_NO_RUN, SAID_NONE, OfflineCheckLastSkill

from .timing import SLOWDOWN, took

TODAY = date(2026, 12, 5)
ASKS = ["ARVEX, did the offline check pass?", "what was the last offline check?", "are you tested offline?",
        "did your offline check pass", "offline check results", "how did the offline check go",
        "have you been tested without the internet", "hey arvex what was your last offline test result"]
RUNS = ["run the offline check", "ARVEX, run your offline check now", "start an offline test", "do the offline check"]


def saved(tmp_path, *oks, detail="x", checked=date(2026, 12, 3)):
    steps = [Step(name, ok, 1.0, detail) for name, ok in zip(STEPS, oks, strict=True)]
    save(from_steps(steps, "v", checked), tmp_path / "offline-check.json")


async def ask(tmp_path, text="did the offline check pass"):
    skill = OfflineCheckLastSkill(path=tmp_path / "offline-check.json", today=lambda: TODAY)
    request = skill.match(text)
    assert request is not None
    return await skill.run(SkillContext(hub=None), request)


@pytest.mark.parametrize("text", ASKS)
def test_each_wording_asks_for_the_result(text):
    assert OfflineCheckLastSkill().match(text) == "ask"


@pytest.mark.parametrize("text", RUNS)
def test_each_wording_asks_to_run_it(text):
    assert OfflineCheckLastSkill().match(text) == "run"


@pytest.mark.parametrize("text", ["can you work offline", "how fast are you offline", "are you offline ready",
                                  "run the offline benchmark", "check if im offline", "offline", "run a check",
                                  "did the offline check pass and what time is it"])
def test_near_misses_are_left_alone(text):
    assert OfflineCheckLastSkill().match(text) is None


def test_the_older_offline_skills_keep_their_questions_and_no_other_skill_takes_these():
    assert BackupBrainSkill().match("can you work offline") == "offline"
    assert OfflineBenchSkill().match("how fast are you offline") == "ask"
    for cls in discover("arvex.skills"):
        if cls is OfflineCheckLastSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ASKS + RUNS:
            assert other.match(text) is None, (cls.__name__, text)


async def test_all_pass(tmp_path):
    saved(tmp_path, True, True, True, True)
    assert await ask(tmp_path) == ("My offline check passed on the 3rd of December: hearing, wake word, voice and "
                                   "brain all worked with no internet.")


async def test_a_fail_names_the_step_and_its_fix(tmp_path):
    saved(tmp_path, True, False, None, None,
          detail="Whisper small isn't on this PC: it fell back to base. Download small while online")
    assert await ask(tmp_path) == ("My offline check failed on the 3rd of December: hearing failed: Whisper small "
                                   "isn't on this PC, download it while online.")


async def test_a_brain_that_didnt_answer_is_a_fail(tmp_path):
    saved(tmp_path, True, True, True, False, checked=TODAY)
    assert await ask(tmp_path) == ("My offline check failed today: brain failed: the local brain didn't answer, "
                                   "check it's running.")


async def test_brain_skipped_says_the_other_three_passed(tmp_path):
    saved(tmp_path, True, True, True, None, checked=date(2026, 12, 4))
    assert await ask(tmp_path, "are you tested offline") == (
        "My offline check passed yesterday: hearing, wake word and voice worked with no internet. "
        "The brain needs a local model.")


async def test_last_years_check_says_the_year(tmp_path):
    saved(tmp_path, True, True, True, True, checked=date(2025, 11, 22))
    assert (await ask(tmp_path)).startswith("My offline check passed on the 22nd of November 2025:")


async def test_never_run_names_the_command(tmp_path):
    said = await ask(tmp_path, "what was the last offline check")
    assert said == ("I have not run my offline check yet. In a Command Prompt, run python dash m arvex dot "
                    "offline check.") == SAID_NONE


@pytest.mark.parametrize("text", ["{not json", "", json.dumps([1]), json.dumps({"version": 2}),
                                  json.dumps({"version": 1, "checked": "3 Dec", "steps": [], "verdict": "v"}),
                                  json.dumps({"version": 1, "checked": "2026-12-03", "steps": [{"name": "voice"}],
                                              "verdict": "v"}),
                                  json.dumps({"version": 1, "checked": "2026-12-03", "verdict": "v",
                                              "steps": [{"name": n, "status": "MAYBE", "seconds": 1}
                                                        for n in STEPS]}),
                                  json.dumps({"version": 1, "checked": "2026-12-03", "verdict": "v",
                                              "steps": [{"name": n, "status": "PASS", "seconds": -1}
                                                        for n in STEPS]}),
                                  json.dumps({"version": 1, "checked": "2026-12-03",
                                              "steps": [{"name": n, "status": "PASS", "seconds": 1}
                                                        for n in STEPS]})])
async def test_a_broken_file_is_a_short_line_not_a_crash(tmp_path, text):
    (tmp_path / "offline-check.json").write_text(text, encoding="utf-8")
    assert await ask(tmp_path) == SAID_BROKEN


async def test_asking_to_run_it_never_runs_it_and_opens_no_connection(tmp_path, monkeypatch):
    def no_net(*args, **kwargs):
        raise AssertionError("the skill opened a connection")

    monkeypatch.setattr(socket, "create_connection", no_net)
    assert await ask(tmp_path, "run the offline check") == SAID_NO_RUN
    assert "python dash m arvex dot offline check" in SAID_NO_RUN
    assert not (tmp_path / "offline-check.json").exists()


async def test_the_answer_comes_well_under_half_a_second(tmp_path):
    saved(tmp_path, True, True, True, True)
    started = time.perf_counter()
    await ask(tmp_path)
    seconds = time.perf_counter() - started
    assert seconds < 0.5 * SLOWDOWN, took("the offline check answer", seconds, 0.5 * SLOWDOWN)
