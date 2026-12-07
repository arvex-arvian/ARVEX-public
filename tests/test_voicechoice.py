"""Switching voice by speaking, the which-voice answer, and remembering the choice (#134)."""

import asyncio

import pytest

from arvex import config, main
from arvex.assistant import Assistant
from arvex.commands import voice_command, voice_question
from arvex.voiceclone import (
    SAVED_FILE,
    STARTUP_NOTICE,
    USING_CLONE,
    USING_STOCK,
    WHICH_CLONE,
    WHICH_STOCK,
    VoiceSelector,
    load_choice,
)

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for
from .test_voiceclone import FakeEngine, make, run_turn, settings_env, voice_dir  # noqa: F401  (fixtures)


@pytest.mark.parametrize("text", ["use the British voice", "ARVEX, switch to the British voice"])
def test_british_voice_phrases(text):
    assert voice_command(text) == "edge"


@pytest.mark.parametrize("text", ["which voice are you using?", "ARVEX, what voice is this?",
                                  "what voice are you using right now"])
def test_which_voice_questions(text):
    assert voice_question(text)


@pytest.mark.parametrize("text", ["what voices does edge have", "what is the best voice for audiobooks",
                                  "use my voice", "which voice is better for podcasts"])
def test_other_voice_questions_go_to_claude(text):
    assert not voice_question(text)


def saved(folder):
    return folder / SAVED_FILE


def test_successful_switch_is_saved_and_restored(voice_dir):  # noqa: F811
    clone, _ = make(FakeEngine(), voice_dir)
    selector = VoiceSelector(FakeSynth(), clone, saved_path=saved(voice_dir))
    assert selector.use("clone")
    assert load_choice(saved(voice_dir)) == "clone"
    assert VoiceSelector(FakeSynth(), clone, saved_path=saved(voice_dir)).engine == "clone"
    assert selector.use("edge")
    assert VoiceSelector(FakeSynth(), clone, "clone", saved(voice_dir)).engine == "edge"  # beats the env


def test_failed_switch_saves_nothing(tmp_path):
    clone, _ = make(FakeEngine(), tmp_path / "nowhere")
    path = tmp_path / "nowhere" / SAVED_FILE
    selector = VoiceSelector(FakeSynth(), clone, saved_path=path)
    assert not selector.use("clone")
    assert not path.exists()


def test_nothing_saved_uses_the_env_engine(voice_dir):  # noqa: F811
    clone, _ = make(FakeEngine(), voice_dir)
    assert VoiceSelector(FakeSynth(), clone, "clone", saved(voice_dir)).engine == "clone"
    assert VoiceSelector(FakeSynth(), clone, "edge", saved(voice_dir)).engine == "edge"


@pytest.mark.parametrize("content", ["{not json", "[]", '{"engine": "robot"}', '{"engine": 3}', ""])
def test_corrupt_saved_file_is_ignored(voice_dir, content):  # noqa: F811
    saved(voice_dir).write_text(content, encoding="utf-8")
    clone, _ = make(FakeEngine(), voice_dir)
    selector = VoiceSelector(FakeSynth(), clone, "clone", saved(voice_dir))
    assert selector.engine == "clone"  # falls back to the env setting
    assert selector.notice is None


def test_saved_clone_not_ready_starts_on_stock_and_keeps_the_choice(tmp_path):
    folder = tmp_path / "voice"
    folder.mkdir()
    saved(folder).write_text('{"engine": "clone"}', encoding="utf-8")
    clone, _ = make(FakeEngine(), folder)  # no recording
    selector = VoiceSelector(FakeSynth(), clone, "edge", saved(folder))
    assert selector.engine == "edge"
    assert selector.take_notice() == STARTUP_NOTICE
    assert selector.take_notice() is None
    assert load_choice(saved(folder)) == "clone"


def test_unwritable_save_does_not_break_switching(voice_dir):  # noqa: F811
    clone, _ = make(FakeEngine(), voice_dir)
    blocker = voice_dir / "file"
    blocker.write_text("x")
    selector = VoiceSelector(FakeSynth(), clone, saved_path=blocker / SAVED_FILE)  # its parent is a file
    assert selector.use("clone")
    assert selector.engine == "clone"


async def test_which_voice_is_answered_by_arvex(voice_dir):  # noqa: F811
    clone, _ = make(FakeEngine(), voice_dir)
    selector = VoiceSelector(FakeSynth(), clone, saved_path=saved(voice_dir))
    hub = RecordingHub()
    brain = FakeBrain()
    assistant = Assistant(hub, brain, selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        await run_turn(assistant, hub, "which voice are you using?", 1)
        await run_turn(assistant, hub, "ARVEX, use my voice", 2)
        await run_turn(assistant, hub, "what voice is this?", 3)
        await run_turn(assistant, hub, "use the British voice", 4)
        spoken = [m["text"] for m in hub.of_type("speak")]
        assert spoken == [WHICH_STOCK, USING_CLONE, WHICH_CLONE, USING_STOCK]
        assert brain.prompts == []
        assert load_choice(saved(voice_dir)) == "edge"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_main_saves_the_choice_in_the_voice_dir(settings_env):  # noqa: F811
    selector = main.build_synthesizer(config.Settings.from_env())
    assert selector.saved_path is not None
    assert selector.saved_path.name == SAVED_FILE
