"""The offline check saves its result (#36): steps, seconds, fixes and verdict, never what it heard or said."""

import asyncio
import json
from datetime import date

import pytest

from arvex import offline_check, offline_check_result
from arvex.offline_check import Step, run_checks, verdict
from arvex.offline_check_result import BadResult, from_steps, load, record, save
from arvex.wake import WakeWordMatcher

from .test_offline_check import LocalBrain, hears, speak
from .test_offline_check_more import _parts

DAY = date(2026, 12, 3)


def steps(*oks, detail="x", timed_out=False):
    return [Step(name, ok, 1.234, detail, timed_out) for name, ok in zip(offline_check_result.STEPS, oks, strict=True)]


async def test_a_real_run_round_trips_without_the_words_heard_or_said(tmp_path):
    ran = await run_checks(speak, hears("Arvex, what time is it?"), WakeWordMatcher().match,
                           LocalBrain("Half past ten exactly."))
    save(from_steps(ran, verdict(ran), DAY), tmp_path / "offline-check.json")
    text = (tmp_path / "offline-check.json").read_text(encoding="utf-8")
    assert "time is it" not in text.lower() and "half past" not in text.lower()
    result = load(tmp_path / "offline-check.json")
    assert result.checked == DAY and result.verdict == "The voice path works with no internet."
    assert [(s.name, s.status, s.fix) for s in result.steps] == [
        ("voice", "PASS", ""), ("hearing", "PASS", ""), ("wake word", "PASS", ""), ("brain", "PASS", "")]


async def test_a_failed_wake_word_saves_a_fix_not_the_transcript(tmp_path):
    ran = await run_checks(speak, hears("Jarvis secret plans"), WakeWordMatcher().match, None)
    save(from_steps(ran, verdict(ran), DAY), tmp_path / "offline-check.json")
    text = (tmp_path / "offline-check.json").read_text(encoding="utf-8")
    assert "secret" not in text and "Jarvis" not in text
    wake = load(tmp_path / "offline-check.json").steps[2]
    assert wake.status == "FAIL" and wake.fix == "it didn't hear its wake word in the test sentence"


@pytest.mark.parametrize(("name", "detail", "timed_out", "fix"), [
    ("hearing", "Whisper small.en isn't on this PC: it fell back to base.en. Download small.en while online", False,
     "Whisper small.en isn't on this PC, download it while online"),
    ("hearing", "heard nothing", False, "Whisper heard nothing in the test sentence"),
    ("hearing", "RuntimeError: C:\\Users\\someone\\model.bin missing", False,
     "Whisper isn't ready on this PC, set it up while online"),
    ("voice", "no answer in 180 s (stuck loading or running)", True,
     "it got stuck loading, try again once the PC is less busy"),
    ("brain", "tried the internet: blocked a connection to 8.8.8.8", False, "it tried to use the internet"),
])
def test_each_failure_gets_a_short_fix(name, detail, timed_out, fix):
    assert offline_check_result.fix_for(Step(name, False, 1.0, detail, timed_out)) == fix


def test_save_leaves_no_temp_file_and_writes_the_spec_fields(tmp_path):
    path = tmp_path / "sub" / "offline-check.json"
    save(from_steps(steps(True, True, True, None), "v", DAY), path)
    assert [p.name for p in path.parent.iterdir()] == ["offline-check.json"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["checked"] == "2026-12-03" and data["verdict"] == "v"
    assert data["steps"][3] == {"name": "brain", "status": "SKIP", "seconds": 1.23, "fix": ""}


def test_missing_is_none_and_unreadable_bytes_are_bad(tmp_path):
    assert load(tmp_path / "nothing.json") is None
    (tmp_path / "offline-check.json").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(BadResult):
        load(tmp_path / "offline-check.json")


def test_a_save_that_fails_is_a_line_not_a_crash(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    record(steps(True, True, True, True), "v", blocker / "offline-check.json")  # its folder is a file
    assert "Couldn't save the result" in capsys.readouterr().err


async def test_main_saves_the_result_even_when_a_step_times_out(monkeypatch, tmp_path):
    async def hangs(text):
        await asyncio.sleep(60)

    def fake_exit(code):
        raise SystemExit(code)

    monkeypatch.setattr(offline_check_result, "RESULT_FILE", tmp_path / "offline-check.json")
    monkeypatch.setattr(offline_check, "_real_parts", _parts(hangs, hears("x")))
    monkeypatch.setattr(offline_check, "STEP_TIMEOUT", 0.1)
    monkeypatch.setattr(offline_check.os, "_exit", fake_exit)
    with pytest.raises(SystemExit):
        await offline_check.main()
    saved = load(tmp_path / "offline-check.json")
    assert saved.checked == date.today() and [s.status for s in saved.steps] == ["FAIL", "SKIP", "SKIP", "SKIP"]
    assert saved.steps[0].fix.startswith("it got stuck loading")


async def test_main_saves_a_pass(monkeypatch, tmp_path):
    monkeypatch.setattr(offline_check_result, "RESULT_FILE", tmp_path / "offline-check.json")
    monkeypatch.setattr(offline_check, "_real_parts", _parts(speak, hears("Arvex what time is it")))
    assert await offline_check.main() == 0
    assert [s.status for s in load(tmp_path / "offline-check.json").steps] == ["PASS", "PASS", "PASS", "SKIP"]
