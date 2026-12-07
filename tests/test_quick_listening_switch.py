"""Quick listening's switch (#1980): the phrases, the saved setting, the env rollback, Claude's feature line and the
cheap partial decode."""

import json

import numpy as np
import pytest

from arvex import commands_quick as quick
from arvex.brain.prompts import SYSTEM_PROMPT
from arvex.commands import wake_command, web_search_command
from arvex.commands_quick import QuickSetting, quick_listening_command
from arvex.selfstate import SelfState
from arvex.stt import WhisperTranscriber

from .fakes import FakeTranscriber
from .quick_listening_fakes import ScriptedPartials, make_assistant
from .test_stt import install_fake_whisper

OFF = ["ARVEX, turn off quick listening.", "switch quick listening off", "stop quick listening",
       "disable quick listening", "no quick listening", "Quick listening off", "shut off the quick listen",
       "Arvex, quicker listening off please"]
ON = ["turn on quick listening again", "Turn quick listening back on, please.", "enable quick listening",
      "start quick listening", "resume quick listening", "quick listening on", "quick listening back on",
      "switch on quick listen"]
NEITHER = ["What is quick listening?", "is quick listening on", "why did quick listening cut me off",
           "turn off quick listening when the TV is on", "you keep cutting me off", "stop listening",
           "listen quickly", "turn off listening", "stop listening for your name", "quick", ""]


@pytest.mark.parametrize("text", OFF)
def test_off_phrases(text):
    assert quick_listening_command(text) is False


@pytest.mark.parametrize("text", ON)
def test_on_phrases(text):
    assert quick_listening_command(text) is True


@pytest.mark.parametrize("text", NEITHER)
def test_questions_and_near_misses_are_not_the_switch(text):
    assert quick_listening_command(text) is None


def test_the_wake_and_search_switches_keep_their_own_phrases():
    assert wake_command("stop listening for your name") == "off" and wake_command("stop quick listening") is None
    assert all(web_search_command(t) is None for t in OFF + ON)


def test_the_choice_survives_a_restart_and_a_bad_file_means_on(tmp_path):
    path = tmp_path / "data" / "quick_listening.json"
    setting = QuickSetting(path)
    assert setting.on and setting.switch(False) == quick.QUICK_OFF
    assert setting.switch(False) == quick.QUICK_ALREADY_OFF
    assert json.loads(path.read_text(encoding="utf-8")) == {"on": False}
    restarted = QuickSetting(path)
    assert not restarted.on and restarted.switch(True) == quick.QUICK_ON and restarted.switch(True) == \
        quick.QUICK_ALREADY_ON
    path.write_text("{half", encoding="utf-8")
    assert QuickSetting(path).on


def test_a_failed_save_keeps_the_choice_for_this_run(tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    setting = QuickSetting(blocker / "quick_listening.json")  # its folder can't be made
    assert setting.switch(False) == quick.QUICK_OFF and not setting.on
    assert "Couldn't save the quick listening choice" in caplog.text


def test_the_env_rollback_wins_over_the_saved_choice(tmp_path, monkeypatch):
    monkeypatch.setenv(quick.ENV, "off")
    setting = QuickSetting(tmp_path / "q.json", quick.env_allows())
    assert not setting.on
    assert setting.switch(True) == quick.QUICK_NEVER_ON and setting.switch(False) == quick.QUICK_ALREADY_OFF
    assert not (tmp_path / "q.json").exists()


async def test_by_voice_it_switches_saves_and_tells_claude():
    state = SelfState()
    assistant = make_assistant(ScriptedPartials(), self_state=state)
    assert state.features["quick listening"] is True
    assert await assistant._own_command("ARVEX, turn off quick listening.", None) == quick.QUICK_OFF
    assert state.features["quick listening"] is False
    assert "Off: quick listening" in state.lines()[-1]
    assert await assistant._own_command("Quick listening off.", None) == quick.QUICK_ALREADY_OFF
    restarted = make_assistant(ScriptedPartials(), self_state=SelfState())
    assert restarted.quick_listening.on is False and restarted.self_state.features["quick listening"] is False
    assert await restarted._own_command("Turn quick listening back on, please.", None) == quick.QUICK_ON
    assert await restarted._own_command("What is quick listening?", None) is None  # a question goes to Claude


async def test_by_voice_with_the_env_off_or_without_partials(monkeypatch):
    monkeypatch.setenv(quick.ENV, "off")
    assistant = make_assistant(ScriptedPartials(), self_state=SelfState())
    assert assistant.self_state.features["quick listening"] is False
    assert await assistant._own_command("Enable quick listening.", None) == quick.QUICK_NEVER_ON
    monkeypatch.delenv(quick.ENV)
    plain = make_assistant(FakeTranscriber([]), self_state=SelfState())  # no transcribe_partial
    assert plain.self_state.features["quick listening"] is False
    assert await plain._own_command("Enable quick listening.", None) == quick.QUICK_UNAVAILABLE


def test_claude_is_told_what_it_is_and_that_it_cant_switch_it():
    assert "Quick listening ends {user_name}'s turn" in SYSTEM_PROMPT
    assert 'tell him to say "turn off quick listening"' in SYSTEM_PROMPT


async def test_a_partial_is_a_cheap_decode_without_fixups(monkeypatch):
    install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber("small.en", device="cpu", fixups={"hello": "Hullo"})
    heard = await stt.transcribe_partial(np.zeros(16000, np.float32))
    options = stt._model.options
    assert heard.text == "Hello there." and heard.confidence is not None
    assert options["beam_size"] == 1 and options["without_timestamps"] is True and options["max_new_tokens"] == 48
    assert options["initial_prompt"] == "ARVEX, Arvian, Dilshan, Melbourne, Hisense."  # the same vocabulary prompt
    assert (await stt.transcribe(np.zeros(16000, np.float32))) == "Hullo there."  # the final one keeps fixups
    assert stt._model.options["beam_size"] == 5 and "max_new_tokens" not in stt._model.options


async def test_a_partial_that_only_repeats_the_vocabulary_is_blank(monkeypatch, caplog):
    install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber("small.en", device="cpu")
    monkeypatch.setattr(stt, "_decode", lambda audio, hint, words, partial=False: ("ARVEX, Arvian, Dilshan.", 0.9))
    assert tuple(await stt.transcribe_partial(np.zeros(16000, np.float32))) == ("", 0.0)
    assert caplog.text == ""
