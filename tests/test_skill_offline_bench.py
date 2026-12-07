""""How fast are you offline?" (#41): the last saved offline bench result, read out; missing and broken files."""

import json
import socket
from datetime import date

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.backup_brain import BackupBrainSkill
from arvex.skills.offline_bench import SAID_BROKEN, SAID_NO_RUN, SAID_NONE, OfflineBenchSkill
from arvex.skills.offline_bench_result import Result, save
from arvex.skills.reply_speed import ReplySpeedSkill

TODAY = date(2026, 12, 1)
ASKS = ["ARVEX, how fast are you offline?", "how quick are you offline", "how fast are you without the internet",
        "Offline benchmark results.", "offline bench results", "What were your offline benchmark results?",
        "your last offline results", "Offline speed", "What's your offline speed?",
        "hey arvex tell me your offline speed"]


def result(**kw):
    values = dict(measured=date(2026, 11, 28), voice=0.42, hearing=0.88, brain=1.61, accuracy=96.2, table="| x |")
    return Result(**{**values, **kw})


async def ask(tmp_path, text="how fast are you offline"):
    skill = OfflineBenchSkill(path=tmp_path / "offline-bench.json", today=lambda: TODAY)
    request = skill.match(text)
    assert request is not None
    return await skill.run(SkillContext(hub=None), request)


@pytest.mark.parametrize("text", ASKS)
def test_each_wording_asks_for_the_result(text):
    assert OfflineBenchSkill().match(text) == "ask"


@pytest.mark.parametrize("text", ["how fast are you", "how fast are you today", "why are you slow",
                                  "can you work offline", "are you offline ready", "what can this pc run",
                                  "how fast is my internet", "what is an offline benchmark",
                                  "how fast are you offline and online", "offline"])
def test_near_misses_are_left_alone(text):
    assert OfflineBenchSkill().match(text) is None


def test_the_speed_and_offline_skills_keep_their_questions_and_no_other_skill_takes_these():
    assert ReplySpeedSkill().match("how fast are you") == "recent"
    assert BackupBrainSkill().match("can you work offline") == "offline"
    for cls in discover("arvex.skills"):
        if cls is OfflineBenchSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ASKS + ["run the offline benchmark"]:
            assert other.match(text) is None, (cls.__name__, text)


async def test_found_reads_out_the_warm_medians_accuracy_and_date(tmp_path):
    save(result(), tmp_path / "offline-bench.json")
    said = await ask(tmp_path)
    assert said == ("Offline, measured on the 28th of November: voice 0.4 seconds, hearing 0.9, local brain 1.6. "
                    "Hearing got 96 percent of words right.")
    assert len(said.split()) < 25


async def test_no_local_brain_says_so(tmp_path):
    save(result(brain=None), tmp_path / "offline-bench.json")
    said = await ask(tmp_path, "offline benchmark results")
    assert "hearing 0.9, no local brain. Hearing got 96 percent" in said


@pytest.mark.parametrize(("measured", "said"), [(TODAY, "Offline, measured today:"),
                                                (date(2026, 11, 30), "Offline, measured yesterday:"),
                                                (date(2025, 12, 3), "Offline, measured on the 3rd of December 2025:"),
                                                (date(2026, 11, 11), "Offline, measured on the 11th of November:")])
async def test_the_date_is_said_the_british_way(tmp_path, measured, said):
    save(result(measured=measured), tmp_path / "offline-bench.json")
    assert (await ask(tmp_path)).startswith(said)


async def test_the_longest_reply_stays_under_25_words(tmp_path):
    save(result(measured=date(2025, 12, 23), voice=12.34, hearing=18.9, brain=44.4, accuracy=100),
         tmp_path / "offline-bench.json")
    assert len((await ask(tmp_path)).split()) < 25


async def test_missing_names_the_command_and_guesses_no_numbers(tmp_path):
    said = await ask(tmp_path, "what's your offline speed")
    assert said == SAID_NONE and "offline bench dot py" in said and not any(c.isdigit() for c in said)


@pytest.mark.parametrize("text", ["{not json", "", json.dumps([1, 2]),
                                  json.dumps({"voice": 0.4, "hearing": 0.9, "accuracy": 96}),  # no version: old
                                  json.dumps({"version": 2, "measured": "2026-11-28"}),
                                  json.dumps({"version": 1, "voice": 0.4, "hearing": 0.9, "accuracy": 96}),
                                  json.dumps({"version": 1, "measured": "28 Nov", "voice": 0.4, "hearing": 0.9,
                                              "accuracy": 96}),
                                  json.dumps({"version": 1, "measured": "2026-11-28", "voice": "fast",
                                              "hearing": 0.9, "accuracy": 96}),
                                  json.dumps({"version": 1, "measured": "2026-11-28", "voice": -1, "hearing": 0.9,
                                              "accuracy": 96}),
                                  json.dumps({"version": 1, "measured": "2026-11-28", "voice": True,
                                              "hearing": 0.9, "accuracy": 96}),
                                  json.dumps({"version": 1, "measured": "2026-11-28", "voice": 0.4, "hearing": 0.9,
                                              "accuracy": 140}),
                                  '{"version": 1, "measured": "2026-11-28", "voice": NaN, "hearing": 0.9, '
                                  '"accuracy": 96}'])
async def test_a_broken_or_old_file_is_a_short_line_not_a_crash(tmp_path, text):
    (tmp_path / "offline-bench.json").write_text(text, encoding="utf-8")
    assert await ask(tmp_path) == SAID_BROKEN


async def test_a_file_that_isnt_text_is_broken_too(tmp_path):
    (tmp_path / "offline-bench.json").write_bytes(b"\xff\xfe\x00bad")
    assert await ask(tmp_path) == SAID_BROKEN


async def test_asking_to_run_it_never_runs_it(tmp_path, monkeypatch):
    def no_net(*args, **kwargs):
        raise AssertionError("the skill opened a connection")

    monkeypatch.setattr(socket, "create_connection", no_net)
    assert await ask(tmp_path, "run the offline benchmark") == SAID_NO_RUN
    assert not (tmp_path / "offline-bench.json").exists()


def test_save_leaves_no_temp_file_and_round_trips(tmp_path):
    path = tmp_path / "sub" / "offline-bench.json"
    save(result(brain=None), path)
    assert [p.name for p in path.parent.iterdir()] == ["offline-bench.json"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["measured"] == "2026-11-28" and data["brain"] is None
