"""The "how well do you hear me" voice summary (#679)."""

import json
from types import SimpleNamespace

import pytest

from arvex.accent import read_result
from arvex.skills import SkillContext, discover
from arvex.skills.accent import AccentSkill


def write_report(folder, rows, recommended, date="2026-10-26"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps({"date": date, "device": "cpu", "rows": rows,
                                                    "recommended": recommended}), encoding="utf-8")


ROWS = [{"model": "small.en", "wer": 7.8, "wer_prompt": 5.7, "sec": 0.5},
        {"model": "medium.en", "wer": 7.8, "wer_prompt": 5.0, "sec": 2.0}]


def test_it_is_found_automatically():
    assert AccentSkill in discover()


@pytest.mark.parametrize("text", ["how well do you hear me", "ARVEX, how well do you hear me?",
                                  "How well can you hear me", "accent check result", "accent check results please"])
def test_matches(text):
    assert AccentSkill().match(text)


@pytest.mark.parametrize("text", ["how are you", "how well do you hear the radio", "what is an accent check",
                                  "run the accent check", ""])
def test_does_not_match(text):
    assert AccentSkill().match(text) is None


def test_summary_with_a_report(tmp_path):
    write_report(tmp_path, ROWS, "small.en")
    assert read_result(tmp_path, "small.en") == (
        "Last check on 26 October: small.en got 94 words in 100 right. I'd stay on small.en.")


def test_summary_suggests_a_switch_and_handles_no_fast_model(tmp_path):
    write_report(tmp_path, ROWS, "medium.en")
    assert read_result(tmp_path, "small.en").endswith("I'd switch to medium.en.")
    write_report(tmp_path, ROWS, None)
    assert read_result(tmp_path, "small.en").endswith("None was fast enough, so I'd keep small.en.")


def test_summary_clamps_the_score(tmp_path):
    write_report(tmp_path, [{"model": "small.en", "wer": 150, "wer_prompt": 150, "sec": 1}], "small.en")
    assert "got 0 words in 100" in read_result(tmp_path, "small.en")


@pytest.mark.parametrize("content", [None, "{not json", "[]", '{"rows": [], "date": "2026-10-26"}',
                                     '{"rows": [{"model": "a"}], "date": "2026-10-26"}',
                                     '{"rows": [{"model": "a", "wer_prompt": 1}], "date": "yesterday"}'])
def test_no_or_broken_report_says_how_to_run_it(tmp_path, content):
    if content is not None:
        (tmp_path / "report.json").write_text(content, encoding="utf-8")
    assert "I haven't run an accent check yet" in read_result(tmp_path)
    assert "python -m arvex.accent record" in read_result(tmp_path)


async def test_the_skill_reads_the_report_next_to_the_database(tmp_path):
    write_report(tmp_path / "accent", ROWS, "small.en")
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db", whisper_model="small.en"))
    skill = AccentSkill()
    assert skill.setup(ctx)
    assert "small.en got 94 words" in await skill.run(ctx, "result")


async def test_the_skill_without_settings_still_answers():
    skill = AccentSkill()
    assert skill.setup(SkillContext())
    assert "haven't run an accent check" in await skill.run(SkillContext(), "result")
