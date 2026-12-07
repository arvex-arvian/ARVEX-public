"""Daily Shorts (#1850): the voice switch (on, off, switch, unknown channel, status) and the kept channel.

tmp_path files, a fake OK queue, no Claude. No network, mic, ffmpeg or API key."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from arvex.autopilot import daily_state
from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.oks import OkQueue
from arvex.skills import SkillContext, discover
from arvex.skills import _daily_shorts_words as w
from arvex.skills.daily_shorts import DailyShortsSkill

NOW = datetime(2026, 12, 4, 7, 30)


def skill(tmp_path, monkeypatch, on="1"):
    monkeypatch.setenv("ARVEX_DAILY_SHORTS", on)
    found = DailyShortsSkill(path=tmp_path / "autopilot" / "daily-shorts.json", clock=lambda: NOW)
    ctx = SkillContext()
    ctx.assistant = SimpleNamespace(skills=[SimpleNamespace(name="shorts", shorts_root=tmp_path / "shorts"), found])
    found.setup(ctx)
    return found, ctx


def say(found, ctx, text):
    request = found.match(text)
    assert request is not None, text
    return asyncio.run(found.run(ctx, request))


@pytest.mark.parametrize("text, want", [
    ("ARVEX, two Shorts a day for Nova", ("on", "nova")),
    ("2 shorts a day for nover please", ("on", "nover")),
    ("make two YouTube Shorts per day for Byte", ("on", "byte")),
    ("turn on the daily Shorts for Revo", ("on", "revo")),
    ("daily shorts for bite", ("on", "bite")),
    ("stop the daily Shorts", ("off", "")),
    ("turn the daily shorts off", ("off", "")),
    ("how are the daily Shorts going?", ("status", "")),
    ("daily shorts status", ("status", "")),
])
def test_the_phrases_are_heard(text, want):
    assert DailyShortsSkill().match(text) == want


@pytest.mark.parametrize("text", ["make two shorts today", "skip the short today", "write a short about cats",
                                  "two shorts a day", "which channels do you run", "stop the autopilot"])
def test_other_phrases_are_left_alone(text):
    assert DailyShortsSkill().match(text) is None


def test_the_skill_is_found_by_discovery():
    assert DailyShortsSkill in discover()


def test_on_is_kept_across_a_restart(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    assert say(found, ctx, "two Shorts a day for Nova") == w.SAID_ON.format(name="Nova")
    again, ctx2 = skill(tmp_path, monkeypatch)
    assert asyncio.run(again.run(ctx2, ("status", ""))).startswith("Daily Shorts on for Nova")
    assert say(again, ctx2, "two Shorts a day for nover") == w.SAID_SAME.format(name="Nova")


def test_an_unknown_channel_names_the_known_ones_and_changes_nothing(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    said = say(found, ctx, "two Shorts a day for Gordon")
    assert said == w.SAID_UNKNOWN and "Nova, Byte and Revo" in said
    assert not found.path.exists()
    say(found, ctx, "two Shorts a day for Byte")
    assert say(found, ctx, "two Shorts a day for Gordon") == w.SAID_UNKNOWN
    assert daily_state.load(found.path) == "byte"


def test_a_second_channel_switches_and_says_so(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    say(found, ctx, "two Shorts a day for Nova")
    assert say(found, ctx, "two Shorts a day for Byte") == "Switched daily Shorts from Nova to Byte."
    assert daily_state.load(found.path) == "byte"


def test_stop_turns_it_off(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    assert say(found, ctx, "stop the daily Shorts") == w.SAID_WAS_OFF
    say(found, ctx, "two Shorts a day for Revo")
    assert say(found, ctx, "stop the daily Shorts") == w.SAID_OFF
    assert daily_state.load(found.path) is None
    assert say(found, ctx, "how are the daily shorts going") == w.SAID_OFF


def test_the_setting_off_changes_nothing(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch, on="")
    assert say(found, ctx, "two Shorts a day for Nova") == w.SAID_DISABLED
    assert say(found, ctx, "how are the daily Shorts going") == w.SAID_DISABLED
    assert not found.path.exists()


def test_a_failed_save_says_so_and_keeps_the_old_channel(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    say(found, ctx, "two Shorts a day for Nova")

    def broken(path, channel):
        raise PermissionError("locked")

    monkeypatch.setattr(daily_state, "save", broken)
    assert say(found, ctx, "two Shorts a day for Byte") == w.SAID_SAVE_FAILED
    assert say(found, ctx, "stop the daily Shorts") == w.SAID_SAVE_FAILED
    assert daily_state.load(found.path) == "nova"


@pytest.mark.parametrize("raw", ["{broken", "[]", '{"channel": "gordon"}', '{"channel": 3}'])
def test_a_broken_or_odd_file_reads_as_off(tmp_path, monkeypatch, raw):
    found, ctx = skill(tmp_path, monkeypatch)
    found.path.parent.mkdir(parents=True)
    found.path.write_text(raw, encoding="utf-8")
    assert say(found, ctx, "how are the daily Shorts going") == w.SAID_OFF
    assert say(found, ctx, "two Shorts a day for Nova") == w.SAID_ON.format(name="Nova")


def test_status_counts_today_and_the_oks_waiting(tmp_path, monkeypatch):
    found, ctx = skill(tmp_path, monkeypatch)
    say(found, ctx, "two Shorts a day for Nova")
    root = tmp_path / "shorts"
    for name, channel, day in [("a", "nova", NOW.date()), ("b", "nova", datetime(2026, 12, 3).date()),
                               ("c", "byte", NOW.date())]:
        (root / name).mkdir(parents=True)
        daily_state.mark(root / name, channel, day)
    (root / "plain").mkdir()  # not a daily Short
    queue = OkQueue(tmp_path / "oks.json")
    for ref in ("short:a", "short:b", "short:c", "short:plain"):
        queue.ask("upload", "a Short", ref)
    monkeypatch.setattr(autopilot_jobs, "QUEUE", queue)
    assert say(found, ctx, "how are the daily Shorts going") == w.SAID_STATUS.format(name="Nova", made=1, waiting=2,
                                                                                    a="12 PM", b="7 PM")


def test_the_marker_survives_a_rewritten_script(tmp_path):
    folder = tmp_path / "shorts" / "2026-12-04-x"
    folder.mkdir(parents=True)
    daily_state.mark(folder, "nova", NOW.date())
    (folder / "script.json").write_text(json.dumps({"topic": "x"}), encoding="utf-8")
    assert daily_state.made_today(tmp_path / "shorts", "nova", NOW.date()) == 1
    (folder / daily_state.MARKER).write_text("{broken", encoding="utf-8")
    assert daily_state.made_today(tmp_path / "shorts", "nova", NOW.date()) == 0
    assert daily_state.made_today(tmp_path / "missing", "nova", NOW.date()) == 0
