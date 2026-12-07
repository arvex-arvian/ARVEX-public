"""The opt-in mishear log and the "fix that for good?" offer (#683). Fakes only: no microphone, speakers or API key."""

import json
import logging
import types

import pytest

from arvex.accent import word_pair
from arvex.assistant import Assistant, Event
from arvex.commands import memory_command
from arvex.heard import LEFT_ALONE, said_instead
from arvex.memory import SAID_WIPE_CANCELLED
from arvex.skills import SkillContext, find_skill
from arvex.skills import mishears as m
from arvex.skills.heard_check import HeardCheckSkill
from arvex.skills.mishears import MishearSkill
from arvex.skills.vocabulary import SAID_FIXUP
from arvex.stt import load_fixups

from .fakes import FakeBrain, FakeMic, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)

# --- reading a correction ---------------------------------------------------------------------


@pytest.mark.parametrize("text, meant", [
    ("No, open ARVEX settings", "open ARVEX settings"),
    ("no I said ARVEX", "ARVEX"),
    ("I said ARVEX", "ARVEX"),
    ("I meant Tolkien", "Tolkien"),
    ("I said ARVEX, not acex", "ARVEX"),
    ("No. I said open the Tolkien file", "open the Tolkien file"),
])
def test_said_instead(text, meant):
    assert said_instead(text) == meant


@pytest.mark.parametrize("text", ["no", "No.", "no, never mind", "no thanks", "no, yes", "open ARVEX", "I said", ""])
def test_not_a_correction(text):
    assert said_instead(text) is None


@pytest.mark.parametrize("heard, meant, pair", [
    ("open acex settings", "open ARVEX settings", ("acex", "ARVEX")),
    ("open acex settings", "ARVEX", ("acex", "ARVEX")),  # "I said ARVEX" after a whole sentence
    ("open tolkin file", "open the Tolkien file", ("tolkin", "the Tolkien")),
    ("acex", "ARVEX", ("acex", "ARVEX")),
])
def test_word_pair(heard, meant, pair):
    assert word_pair(heard, meant) == pair


@pytest.mark.parametrize("heard, meant", [
    ("open the file", "open the file"),  # nothing differs
    ("open the file", "close that window now please", ),  # a whole new sentence
    ("play some music at nine", "play ARVEX music at ten"),  # two separate differences
    ("what is the time", "what is a time"),  # a common word
    ("open it", "open ARVEX"),  # a common word
    ("set it to 5", "set it to 6"),  # a number
    ("go to uk", "go to us"),  # two letters
    ("open spot a fly", "open Spotify now please sir"),  # not one clear pair
    ("", "ARVEX"),
])
def test_no_word_pair(heard, meant):
    assert word_pair(heard, meant) is None


# --- the commands ------------------------------------------------------------------------------


def test_the_memory_wipe_does_not_take_forget_my_corrections():
    assert memory_command("forget my corrections") is None
    skill = MishearSkill()
    assert find_skill([skill], "forget my corrections") == (skill, "forget")


# --- the skill on its own ------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def notice_given(monkeypatch):
    """These tests are about the log and the offer: the one-time notice (#1065) is in test_skill_mishears_notice.py."""
    monkeypatch.setattr(m.MishearSkill, "_load_notice", lambda self: None)


def make(tmp_path, monkeypatch, env=None, transcriber=None):
    monkeypatch.delenv("ARVEX_MISHEAR_LOG", raising=False)
    if env:
        monkeypatch.setenv("ARVEX_MISHEAR_LOG", env)
    skill = MishearSkill()
    ctx = SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "arvex.db"))
    ctx.assistant = types.SimpleNamespace(transcriber=transcriber)
    assert skill.setup(ctx)
    return skill, ctx


class FakeTranscriber:
    def __init__(self):
        self.words = None

    def set_words(self, vocabulary, fixups):
        self.words = (vocabulary, fixups)


def lines(tmp_path):
    path = tmp_path / m.LOG_FILE
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


async def test_on_by_default_since_1065(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch)
    assert skill.on
    await skill.on_correction("open acex settings", "open ARVEX settings")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert skill.take_question() is not None and len(lines(tmp_path)) == 2
    blank, _ = make(tmp_path / "blank", monkeypatch, env=" ")
    assert blank.on  # a blank setting is the default, on


async def test_off_when_switched_off_nothing_is_written(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="off")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert skill.take_question() is None
    assert list(tmp_path.iterdir()) == []


async def test_the_env_default_turns_it_on_and_a_saved_choice_wins(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, env="on")
    assert skill.on
    assert await skill.run(ctx, "off") == m.SAID_OFF  # nothing noted, so the short line
    skill2, _ = make(tmp_path, monkeypatch, env="on")
    assert not skill2.on  # the saved "off" beats ARVEX_MISHEAR_LOG=on
    skill3, ctx3 = make(tmp_path, monkeypatch, env="off")
    assert not skill3.on and await skill3.run(ctx3, "on") == m.SAID_ON
    skill4, _ = make(tmp_path, monkeypatch, env="off")
    assert skill4.on  # and the saved "on" beats off


async def test_on_off_status_and_already(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, env="off")
    assert await skill.run(ctx, "off") == m.SAID_ALREADY_OFF
    assert await skill.run(ctx, "status") == m.SAID_STATUS_OFF
    assert await skill.run(ctx, "on") == m.SAID_ON
    assert await skill.run(ctx, "on") == m.SAID_ALREADY_ON
    assert await skill.run(ctx, "status") == m.SAID_STATUS_ON_NONE
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert await skill.run(ctx, "status") == "Yes, sir. I've noted one correction so far."
    assert await skill.run(ctx, "off") == m.SAID_OFF_KEPT
    assert await skill.run(ctx, "status") == "No, that's off. I still have one correction noted."
    assert len(lines(tmp_path)) == 1  # turning it off keeps the notes
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert len(lines(tmp_path)) == 1  # and nothing is added while it is off


async def test_a_line_is_text_only(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    (line,) = lines(tmp_path)
    assert set(line) == {"time", "heard", "meant"}
    assert line["heard"] == "open acex settings" and line["meant"] == "open ARVEX settings"


async def test_the_log_is_capped_and_drops_the_oldest(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    for n in range(m.KEEP + m.SLACK + 10):
        await skill.on_correction(f"play song {n} now", f"play tune {n} now")
    kept = lines(tmp_path)
    assert m.KEEP <= len(kept) < m.KEEP + m.SLACK
    assert kept[-1]["heard"] == f"play song {m.KEEP + m.SLACK + 9} now"
    assert kept[0]["heard"] != "play song 0 now"


async def test_a_save_failure_is_logged_without_words_and_does_not_raise(tmp_path, monkeypatch, caplog):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    skill.data = tmp_path / "nothing" / "blocked"
    (tmp_path / "nothing").write_text("a file, not a folder")
    caplog.set_level(logging.DEBUG)
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert "acex" not in caplog.text and "ARVEX" not in caplog.text
    assert skill.take_question() is None


async def test_the_app_log_never_has_the_words(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = make(tmp_path, monkeypatch, env="on")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    skill.take_question()
    await skill._fix(("acex", "ARVEX"))
    await skill.run(ctx, "status")
    assert "Mishear logged" in caplog.text
    assert "acex" not in caplog.text.lower() and "settings" not in caplog.text.lower()


async def offered(skill, heard="open acex settings", meant="open ARVEX settings", times=2):
    for _ in range(times):
        await skill.on_correction(heard, meant)
    return skill.take_question()


async def test_nothing_is_offered_the_first_time(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    assert await offered(skill, times=1) is None


async def test_the_second_time_it_offers_once_and_yes_writes_the_fixup(tmp_path, monkeypatch):
    transcriber = FakeTranscriber()
    skill, _ = make(tmp_path, monkeypatch, env="on", transcriber=transcriber)
    question = await offered(skill)
    assert question.line == "You've corrected acex to ARVEX twice. Shall I fix that for good?"
    assert await question.answer(True) == SAID_FIXUP.format(a="acex", b="ARVEX")
    assert load_fixups(tmp_path / "fixups.txt") == {"acex": "ARVEX"}
    assert transcriber.words[1] == {"acex": "ARVEX"}  # live in the running transcriber
    assert skill.take_question() is None
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert skill.take_question() is None  # already in fixups.txt


async def test_no_is_never_asked_again_even_after_a_restart(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    question = await offered(skill)
    assert await question.answer(False) == LEFT_ALONE
    assert not (tmp_path / "fixups.txt").exists()
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert skill.take_question() is None
    restarted, _ = make(tmp_path, monkeypatch)
    await restarted.on_correction("open acex settings", "open ARVEX settings")
    assert restarted.take_question() is None


async def test_the_offer_is_held_while_arvex_is_asking_something(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    await offered(skill, times=0)
    for _ in range(2):
        await skill.on_correction("open acex settings", "open ARVEX settings")
    assert skill.take_question(busy=True) is None
    assert skill.take_question() is not None  # the next turn that doesn't end in a question


async def test_a_failed_save_says_so_and_is_not_declined(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    question = await offered(skill)
    skill.data = tmp_path / "nothing" / "blocked"
    (tmp_path / "nothing").write_text("a file, not a folder")
    assert await question.answer(True) == m.SAID_SAVE_FAILED
    assert not skill._declined


@pytest.mark.parametrize("heard, meant", [
    ("what is the time", "what is a time"),  # a common word
    ("open spot a fly", "close that window now please"),  # a whole new sentence
])
async def test_never_offered_for_common_words_or_whole_sentences(tmp_path, monkeypatch, heard, meant):
    skill, _ = make(tmp_path, monkeypatch, env="on")
    assert await offered(skill, heard, meant, times=3) is None


async def test_forget_asks_first_and_off_keeps_the_notes(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, env="on")
    assert await skill.run(ctx, "forget") == m.SAID_NOTHING_NOTED
    assert skill.take_question() is None
    for _ in range(3):
        await skill.on_correction("open acex settings", "open ARVEX settings")
    skill.take_question()
    await skill.run(ctx, "off")
    assert len(lines(tmp_path)) == 3
    assert await skill.run(ctx, "forget") == "That deletes the three corrections I've noted. Shall I?"
    question = skill.take_question()
    assert question.line == "" and skill.take_question() is None
    assert await question.answer(False) == SAID_WIPE_CANCELLED
    assert len(lines(tmp_path)) == 3
    await skill.run(ctx, "forget")
    assert await skill.take_question().answer(True) == m.SAID_FORGOT
    assert not (tmp_path / m.LOG_FILE).exists() and not (tmp_path / m.DECLINED_FILE).exists()


async def test_forget_one_correction_is_singular_and_a_failed_delete_says_so(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, env="on")
    await skill.on_correction("open acex settings", "open ARVEX settings")
    assert await skill.run(ctx, "forget") == "That deletes the one correction I've noted. Shall I?"
    question = skill.take_question()
    (tmp_path / m.LOG_FILE).unlink()
    (tmp_path / m.LOG_FILE).mkdir()  # a folder where the file should be: unlink fails
    assert await question.answer(True) == m.SAID_DELETE_FAILED


# --- inside a turn ---------------------------------------------------------------------------------


def build(running, tmp_path, monkeypatch, answers=(), on=True):  # noqa: F811
    """An assistant with the mishear skill; later listens (follow-ups, answers) are scripted as (text, confidence)."""
    transcriber = FakeTranscriber()
    skill, ctx = make(tmp_path, monkeypatch, env="on" if on else "off", transcriber=transcriber)
    hub = RecordingHub()
    check = HeardCheckSkill()
    check.setup(ctx)
    brain = FakeBrain("It is half past nine.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0.1, skills=[check, skill],
                                  skill_context=ctx, transcriber=transcriber, mic=FakeMic()))
    script = list(answers)

    async def listen(timeout, follow_up=False, barge_in=False):
        text, confidence = script.pop(0) if script else ("", None)
        assistant._heard_confidence = confidence
        return text

    assistant._listen = listen
    return hub, assistant, skill, brain, transcriber, script


def said(hub):
    return [x["text"] for x in hub.of_type("transcript") if x["role"] == "assistant" and x["final"]]


async def say(hub, assistant, text, confidence, replies):
    await wait_for(lambda: hub.states()[:1] == ["idle"])
    before = len(said(hub))
    assistant.events.put_nowait(Event("wake", text, confidence))
    await wait_for(lambda: len(said(hub)) >= before + replies and hub.states()[-1] == "idle")


async def test_the_did_you_mean_correction_is_logged(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, *_ = build(running, tmp_path, monkeypatch, [("No, open ARVEX settings", 0.9)])
    await say(hub, assistant, "open acex settings", 0.3, 2)
    (line,) = lines(tmp_path)
    assert (line["heard"], line["meant"]) == ("open acex settings", "open ARVEX settings")
    assert brain.prompts == ["open ARVEX settings"]
    assert said(hub)[0] == "Did you mean: open acex settings?"


async def test_a_dropped_correction_and_a_plain_no_log_nothing(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, *_ = build(running, tmp_path, monkeypatch, [("No.", 0.9)])
    await say(hub, assistant, "open acex settings", 0.3, 2)
    hub2, assistant2, *_ = build(running, tmp_path, monkeypatch, [])  # silence
    await say(hub2, assistant2, "open acex settings", 0.3, 2)
    assert lines(tmp_path) == []


async def test_a_new_request_instead_of_a_yes_is_not_a_correction_unless_it_says_so(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, *_ = build(running, tmp_path, monkeypatch, [("what's the weather", 0.9)])
    await say(hub, assistant, "open acex settings", 0.3, 2)
    assert lines(tmp_path) == []


async def test_no_i_said_in_the_follow_up_is_logged_and_still_answered(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, *_ = build(running, tmp_path, monkeypatch,
                                             [("No, I said open ARVEX settings", 0.9)])
    await say(hub, assistant, "open acex settings", 0.9, 2)
    (line,) = lines(tmp_path)
    assert (line["heard"], line["meant"]) == ("open acex settings", "open ARVEX settings")
    assert brain.prompts == ["open acex settings", "No, I said open ARVEX settings"]  # Claude keeps its context


async def test_a_typed_turn_or_a_bare_no_in_the_follow_up_logs_nothing(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, *_ = build(running, tmp_path, monkeypatch, [("No, I said open ARVEX settings", 0.9)])
    await say(hub, assistant, "open acex settings", None, 2)  # typed: no confidence
    hub2, assistant2, *_ = build(running, tmp_path, monkeypatch, [("no", 0.9)])
    await say(hub2, assistant2, "open acex settings", 0.9, 1)
    assert lines(tmp_path) == []


async def test_off_means_a_correction_writes_nothing_in_a_turn(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, *_ = build(running, tmp_path, monkeypatch, [("No, I said open ARVEX settings", 0.9)], on=False)
    await say(hub, assistant, "open acex settings", 0.9, 2)
    assert not (tmp_path / m.LOG_FILE).exists()


async def test_the_voice_commands_never_call_claude(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, *_ = build(running, tmp_path, monkeypatch, on=False)
    await say(hub, assistant, "start learning from my corrections", 0.9, 1)
    await say(hub, assistant, "Are you learning from my corrections?", 0.9, 1)
    assert said(hub) == [m.SAID_ON, m.SAID_STATUS_ON_NONE]
    assert brain.prompts == [] and skill.on
    restarted, _ = make(tmp_path, monkeypatch)
    assert restarted.on  # kept after a restart


async def twice_then(running, tmp_path, monkeypatch, answer):  # noqa: F811
    """Two follow-up corrections, with `answer` to the offer after the second."""
    hub, assistant, skill, brain, transcriber, script = build(
        running, tmp_path, monkeypatch,
        [("No, I said open ARVEX settings", 0.9), ("", None), ("No, I said open ARVEX settings", 0.9), answer])
    await say(hub, assistant, "open acex settings", 0.9, 2)
    await say(hub, assistant, "open acex settings", 0.9, 2)
    return hub, assistant, skill, brain, transcriber


async def test_the_offer_comes_after_the_reply_and_yes_fixes_it_live(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, transcriber = await twice_then(running, tmp_path, monkeypatch, ("Yes.", 0.9))
    await wait_for(lambda: len(said(hub)) >= 6)
    assert said(hub)[-2:] == ["You've corrected acex to ARVEX twice. Shall I fix that for good?",
                              SAID_FIXUP.format(a="acex", b="ARVEX")]
    assert load_fixups(tmp_path / "fixups.txt") == {"acex": "ARVEX"}
    assert transcriber.words[1] == {"acex": "ARVEX"}


async def test_an_unclear_yes_silence_and_no_change_nothing_and_are_not_asked_again(running, tmp_path, monkeypatch):  # noqa: F811
    for answer in (("Yes.", 0.1), ("No.", 0.9), ("", None)):
        for f in tmp_path.iterdir():
            f.unlink()
        hub, assistant, skill, brain, transcriber = await twice_then(running, tmp_path, monkeypatch, answer)
        await wait_for(lambda hub=hub: len(said(hub)) >= 6)
        assert said(hub)[-1] == LEFT_ALONE
        assert not (tmp_path / "fixups.txt").exists() and transcriber.words is None
        assert skill._offered and skill.take_question() is None


async def test_a_new_request_as_the_answer_runs_and_declines(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, transcriber = await twice_then(running, tmp_path, monkeypatch,
                                                                 ("No, what's the weather", 0.9))
    await wait_for(lambda: brain.prompts[-1:] == ["what's the weather"])
    assert not (tmp_path / "fixups.txt").exists()
    assert json.loads((tmp_path / m.DECLINED_FILE).read_text()) == ["acex => arvex"]


async def test_a_failing_hook_never_breaks_the_turn(running, tmp_path, monkeypatch, caplog):  # noqa: F811
    hub, assistant, skill, brain, *_ = build(running, tmp_path, monkeypatch, [("No, I said open ARVEX settings", 0.9)])

    async def boom(heard, meant):
        raise OSError(f"disk full while saving {heard}")

    skill.on_correction = boom
    caplog.set_level(logging.DEBUG)
    await say(hub, assistant, "open acex settings", 0.9, 2)
    assert "acex" not in caplog.text and brain.prompts[-1] == "No, I said open ARVEX settings"
    assert "couldn't note a correction (OSError)" in caplog.text


async def test_forget_by_voice_asks_then_deletes(running, tmp_path, monkeypatch):  # noqa: F811
    hub, assistant, skill, brain, *_ = build(running, tmp_path, monkeypatch, [("Yes.", 0.9)])
    for _ in range(2):
        await skill.on_correction("open acex settings", "open ARVEX settings")
    skill.take_question()
    await say(hub, assistant, "Forget my corrections", 0.9, 2)
    assert said(hub) == ["That deletes the two corrections I've noted. Shall I?", m.SAID_FORGOT]
    assert not (tmp_path / m.LOG_FILE).exists() and brain.prompts == []


def test_stop_learning_from_me_is_the_off_switch():
    """#1065 asked for a "stop learning from me" switch."""
    from arvex.skills._mishears_words import mishear_command

    assert mishear_command("stop learning from me") == "off"
    assert mishear_command("ARVEX, stop learning from my corrections") == "off"
