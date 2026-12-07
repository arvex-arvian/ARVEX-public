"""Teaching words by voice (#678): the skill, the file edits and the words reaching the next decode."""

import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.vocabulary import (
    SAID_ADDED,
    SAID_ADDED_LATER,
    SAID_BUILTIN,
    SAID_FIXUP,
    SAID_FIXUP_REFUSED,
    SAID_FIXUP_REPLACED,
    SAID_FIXUP_SAME,
    SAID_FORGOT,
    SAID_KNOWN,
    SAID_MISSING,
    SAID_SAVE_FAILED,
    VocabularySkill,
)
from arvex.stt import MAX_PROMPT_CHARS, WhisperTranscriber, add_word, load_vocabulary

AUDIO = np.zeros(16000, np.float32)


def install_whisper(monkeypatch, with_hotwords=True):
    """A fake faster-whisper whose transcribe records its keyword arguments, with or without hotwords."""
    calls = []

    if with_hotwords:
        def transcribe(self, audio, language=None, beam_size=5, vad_filter=False, condition_on_previous_text=True,
                       initial_prompt=None, hotwords=None):
            calls.append({"initial_prompt": initial_prompt, "hotwords": hotwords})
            return iter([SimpleNamespace(text=" Drive to kottawa ")]), None
    else:
        def transcribe(self, audio, language=None, beam_size=5, vad_filter=False, condition_on_previous_text=True,
                       initial_prompt=None):
            calls.append({"initial_prompt": initial_prompt})
            return iter([SimpleNamespace(text=" Drive to kottawa ")]), None

    class WhisperModel:
        def __init__(self, name, device, compute_type):
            self.model = SimpleNamespace(device="cpu")

    WhisperModel.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    return calls


@pytest.fixture
def setup(tmp_path):
    stt = WhisperTranscriber("base.en")
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "data" / "arvex.db"),
                       assistant=SimpleNamespace(transcriber=stt))
    skill = VocabularySkill()
    assert skill.setup(ctx)
    return skill, ctx, stt, tmp_path / "data"


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


def test_the_skill_is_found_and_stays_off_without_a_data_folder():
    assert VocabularySkill in discover()
    assert VocabularySkill().setup(SkillContext()) is False


@pytest.mark.parametrize("text,expected", [
    ("remember the word Kottawa", ("add", "Kottawa")),
    ("ARVEX, learn the word Kottawa.", ("add", "Kottawa")),
    ("Please remember the name Dehiwala Mount Lavinia", ("add", "Dehiwala Mount Lavinia")),
    ("forget the word Kottawa", ("forget", "Kottawa")),
    ("unlearn the name Kottawa", ("forget", "Kottawa")),
    ("when I say acex I mean ARVEX", ("fixup", "acex", "ARVEX")),
    ("If I say ar vian, I mean Arvian.", ("fixup", "ar vian", "Arvian")),
])
def test_phrases_it_takes(setup, text, expected):
    assert setup[0].match(text) == expected


@pytest.mark.parametrize("text", [
    "remember that Kottawa is near Colombo",
    "I can't remember the word for it",
    "do you remember the word I taught you?",
    "what does the word Kottawa mean?",
    "how do you spell Kottawa?",
    "forget that",
    "forget everything",
    "remember the word",
    "remember the word one two three four",
    "when I say acex, do you mean ARVEX?",
    "when I say goodnight, turn off the lights",
    "remember the word Kottawa?",
])
def test_phrases_it_leaves_to_claude_and_memory(setup, text):
    assert setup[0].match(text) is None


async def test_add_writes_the_word_and_the_next_decode_hears_it(setup, monkeypatch):
    calls = install_whisper(monkeypatch)
    skill, ctx, stt, data = setup
    await stt.transcribe(AUDIO)
    assert "Kottawa" not in calls[-1]["initial_prompt"]
    assert await say(skill, ctx, "remember the word Kottawa") == SAID_ADDED.format(w="Kottawa")
    assert (data / "vocabulary.txt").read_text(encoding="utf-8") == "Kottawa\n"
    await stt.transcribe(AUDIO)
    assert "Kottawa" in calls[-1]["initial_prompt"] and "Kottawa" in calls[-1]["hotwords"]
    assert calls[-1]["initial_prompt"] == calls[-1]["hotwords"] + "."


async def test_the_wake_check_gets_only_its_hint(setup, monkeypatch):
    calls = install_whisper(monkeypatch)
    skill, ctx, stt, _ = setup
    await say(skill, ctx, "remember the word Kottawa")
    await stt.transcribe(AUDIO, hint="ARVEX")
    assert calls[-1] == {"initial_prompt": "ARVEX", "hotwords": None}


async def test_an_old_faster_whisper_without_hotwords_still_works(setup, monkeypatch, caplog):
    calls = install_whisper(monkeypatch, with_hotwords=False)
    skill, ctx, stt, _ = setup
    await say(skill, ctx, "remember the word Kottawa")
    with caplog.at_level("INFO", logger="arvex.stt"):
        assert await stt.transcribe(AUDIO) == "Drive to kottawa"
    assert "hotwords" not in calls[-1] and "Kottawa" in calls[-1]["initial_prompt"]
    assert sum("no hotwords" in r.message for r in caplog.records) == 1


async def test_a_newly_added_word_still_fits_when_the_list_is_long(setup, monkeypatch):
    calls = install_whisper(monkeypatch)
    skill, ctx, stt, data = setup
    for i in range(80):
        add_word(data / "vocabulary.txt", f"Longword{i:03d}")
    stt.set_words(load_vocabulary(data / "vocabulary.txt"), {})
    await say(skill, ctx, "remember the word Kottawa")
    await stt.transcribe(AUDIO)
    prompt = calls[-1]["initial_prompt"]
    assert len(prompt) <= MAX_PROMPT_CHARS and "Kottawa" in prompt and prompt.startswith("ARVEX, Arvian")


async def test_adding_a_known_word_writes_nothing(setup):
    skill, ctx, _, data = setup
    assert await say(skill, ctx, "remember the word dilshan") == SAID_KNOWN.format(w="dilshan")
    assert not (data / "vocabulary.txt").exists()
    await say(skill, ctx, "remember the word Kottawa")
    before = (data / "vocabulary.txt").read_text(encoding="utf-8")
    assert await say(skill, ctx, "learn the word kottawa") == SAID_KNOWN.format(w="kottawa")
    assert (data / "vocabulary.txt").read_text(encoding="utf-8") == before


async def test_forget_removes_only_that_line_and_keeps_comments(setup, monkeypatch):
    calls = install_whisper(monkeypatch)
    skill, ctx, stt, data = setup
    file = data / "vocabulary.txt"
    file.parent.mkdir()
    file.write_text("# my words\nKottawa\n\n# Kottawa is a town\nWattala\n", encoding="utf-8")
    stt.set_words(load_vocabulary(file), {})
    assert await say(skill, ctx, "forget the word kottawa") == SAID_FORGOT.format(w="kottawa")
    assert file.read_text(encoding="utf-8") == "# my words\n\n# Kottawa is a town\nWattala\n"
    await stt.transcribe(AUDIO)
    assert "Kottawa" not in calls[-1]["initial_prompt"] and "Wattala" in calls[-1]["initial_prompt"]


async def test_forget_a_missing_word_and_a_built_in(setup):
    skill, ctx, _, data = setup
    assert await say(skill, ctx, "forget the word Kottawa") == SAID_MISSING.format(w="Kottawa")
    assert await say(skill, ctx, "forget the word Dilshan") == SAID_BUILTIN.format(w="Dilshan")
    assert await say(skill, ctx, "forget the word arvex") == SAID_BUILTIN.format(w="arvex")
    assert not (data / "vocabulary.txt").exists()


async def test_a_fixup_by_voice_applies_to_the_next_decode_and_is_replaced_not_repeated(setup, monkeypatch):
    install_whisper(monkeypatch)
    skill, ctx, stt, data = setup
    file = data / "fixups.txt"
    file.parent.mkdir()
    file.write_text("# mine\nother => Another\n", encoding="utf-8")
    assert await say(skill, ctx, "when I say kottawa I mean Kottawa Town") == SAID_FIXUP.format(
        a="kottawa", b="Kottawa Town")
    assert await stt.transcribe(AUDIO) == "Drive to Kottawa Town"
    assert await say(skill, ctx, "when I say Kottawa I mean Kotte") == SAID_FIXUP_REPLACED.format(
        a="Kottawa", b="Kotte")
    assert file.read_text(encoding="utf-8") == "# mine\nother => Another\nKottawa => Kotte\n"
    assert await stt.transcribe(AUDIO) == "Drive to Kotte"


async def test_fixups_that_would_rewrite_every_sentence_are_refused(setup):
    skill, ctx, _, data = setup
    assert await say(skill, ctx, "when I say the I mean ARVEX") == SAID_FIXUP_REFUSED
    assert await say(skill, ctx, "when I say ab I mean ARVEX") == SAID_FIXUP_REFUSED
    assert await say(skill, ctx, "when I say acex I mean acex") == SAID_FIXUP_SAME
    assert not (data / "fixups.txt").exists()


async def test_without_a_transcriber_the_file_is_still_written(tmp_path):
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db"),
                       assistant=SimpleNamespace(transcriber=None))
    skill = VocabularySkill()
    skill.setup(ctx)
    assert await say(skill, ctx, "remember the word Kottawa") == SAID_ADDED_LATER.format(w="Kottawa")
    assert (tmp_path / "vocabulary.txt").read_text(encoding="utf-8") == "Kottawa\n"


async def test_a_file_that_cannot_be_written_is_said_and_the_old_file_stays(setup, monkeypatch):
    skill, ctx, _, data = setup
    await say(skill, ctx, "remember the word Kottawa")

    def locked(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr("arvex.stt.os.replace", locked)
    assert await say(skill, ctx, "remember the word Wattala") == SAID_SAVE_FAILED
    assert (data / "vocabulary.txt").read_text(encoding="utf-8") == "Kottawa\n"


async def test_a_decode_in_flight_keeps_the_words_it_started_with(monkeypatch):
    stt = WhisperTranscriber("base.en", vocabulary=["ARVEX"], fixups={"a": "b"})
    before = stt._words
    stt.set_words(["ARVEX", "Kottawa"], {"c": "d"})
    assert before.vocabulary == ("ARVEX",) and before.fixups == {"a": "b"}  # the old snapshot is untouched
    assert stt.vocabulary == ["ARVEX", "Kottawa"] and stt.fixups == {"c": "d"}


def test_the_phrases_reach_this_skill_and_not_memory(tmp_path):
    from arvex.skills import load_skills

    skills = load_skills(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "a.db")))  # never the repo folder
    found = find_skill(skills, "remember the word Kottawa")
    assert found is not None and found[0].name == "vocabulary"
    assert find_skill(skills, "remember that my sister lives in Kottawa") is None
