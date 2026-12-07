"""Switch ARVEX's language by voice, kept across restarts (#67)."""

import asyncio
import logging

import pytest

from arvex import language
from arvex.language import AUTO, EN, SI, Language
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.language import LanguageSkill, language_command

PHRASES = [
    ("speak Sinhala", SI), ("switch to Sinhala", SI), ("Sinhala mode", SI), ("ARVEX, speak Sinhala.", SI),
    ("switch to Sinhalese", SI), ("Hey ARVEX, please speak in Sinhala from now on", SI),
    ("speak English", EN), ("switch to English", EN), ("English mode", EN),
    ("ARVEX, switch back to English", EN), ("could you switch to English", EN), ("back to English please", EN),
    ("auto language", AUTO), ("pick the language automatically", AUTO), ("detect my language", AUTO),
    ("ARVEX, pick the language automatically.", AUTO), ("automatic language", AUTO),
    ("what language are you on?", "status"), ("what language are you using?", "status"),
    ("ARVEX, what language are you on?", "status"), ("which language are you using", "status"),
]
NOT_COMMANDS = [
    "translate this to Sinhala", "what is English for kalaya", "how do you say hello in Sinhala",
    "is English hard to learn?", "Sinhala", "English", "speak", "what language is this song in?",
    "write the email in English", "can you speak Sinhala?", "ARVEX, do you speak Sinhala",
    "can you use English","speak Sinhala to my mother when she calls tomorrow morning", "",
]


@pytest.fixture(autouse=True)
def _no_language_in_env(monkeypatch):
    monkeypatch.delenv(language.ENV_NAME, raising=False)


@pytest.mark.parametrize("text,expected", PHRASES)
def test_phrases(text, expected):
    assert language_command(text) == expected


@pytest.mark.parametrize("text", NOT_COMMANDS)
def test_not_commands(text):
    assert language_command(text) is None


@pytest.mark.parametrize("text,expected", PHRASES)
def test_no_other_skill_takes_the_phrases_first(text, expected):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and isinstance(found[0], LanguageSkill) and found[1] == expected


@pytest.mark.parametrize("text", NOT_COMMANDS)
def test_the_negatives_never_reach_this_skill(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is None or not isinstance(found[0], LanguageSkill)


def run(skill, request):
    return asyncio.run(skill.run(SkillContext(), request))


def test_spoken_replies(tmp_path):
    skill = LanguageSkill(Language(tmp_path / "l.json"))
    assert run(skill, "status") == "I'm on English."
    assert run(skill, EN) == "Already on English."
    assert run(skill, SI) == "Sinhala it is. I will speak it as soon as my Sinhala voice is ready."
    assert run(skill, SI) == "Already on Sinhala."
    assert run(skill, "status") == "I'm on Sinhala, but I speak English until my Sinhala voice is ready."
    assert run(skill, AUTO) == "I will follow whichever language you use."
    assert run(skill, AUTO) == "Already on auto."
    assert run(skill, "status") == "I'm on auto: I follow whichever language you use."
    assert run(skill, EN) == "Back to English."


def test_saved_atomically_then_loaded_after_a_restart(tmp_path):
    path = tmp_path / "data" / "l.json"
    run(LanguageSkill(Language(path)), SI)
    assert path.read_text(encoding="utf-8") == '{"language": "si"}'
    assert not path.with_name("l.json.tmp").exists()
    assert Language(path).value == SI
    assert run(LanguageSkill(Language(path)), "status").startswith("I'm on Sinhala")


def test_missing_file_means_en(tmp_path):
    assert Language(tmp_path / "none.json").value == EN


@pytest.mark.parametrize("value", [SI, AUTO, "SI", " auto "])
def test_env_sets_the_default(tmp_path, monkeypatch, value):
    monkeypatch.setenv(language.ENV_NAME, value)
    assert Language(tmp_path / "none.json").value == value.strip().lower()


def test_saved_choice_beats_the_env(tmp_path, monkeypatch):
    path = tmp_path / "l.json"
    path.write_text('{"language": "en"}')
    monkeypatch.setenv(language.ENV_NAME, "si")
    assert Language(path).value == EN


@pytest.mark.parametrize("value", ["fr", "sinhala", "1"])
def test_bad_env_means_en_with_one_warning(tmp_path, monkeypatch, caplog, value):
    monkeypatch.setenv(language.ENV_NAME, value)
    with caplog.at_level(logging.WARNING, logger="arvex.language"):
        assert Language(tmp_path / "none.json").value == EN
    mine = [r for r in caplog.records if r.name == "arvex.language"]  # a thread left by another test may log too
    assert len(mine) == 1 and "ARVEX_LANGUAGE" in mine[0].getMessage()


@pytest.mark.parametrize("content", ["{not json", '{"language": "fr"}', '["si"]', "", '{"language": 3}', "{}"])
def test_bad_file_means_en_with_one_warning(tmp_path, monkeypatch, caplog, content):
    monkeypatch.setenv(language.ENV_NAME, "auto")
    path = tmp_path / "l.json"
    path.write_text(content)
    with caplog.at_level(logging.WARNING, logger="arvex.language"):
        assert Language(path).value == EN
    mine = [r for r in caplog.records if r.name == "arvex.language"]  # a thread left by another test may log too
    assert len(mine) == 1 and "l.json" in mine[0].getMessage()


def test_save_failure_is_said_and_the_choice_lasts_until_restart(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    setting = Language(blocker / "l.json")
    skill = LanguageSkill(setting)
    assert run(skill, SI) == "Switched, but only until I restart."
    assert setting.value == SI
    assert run(skill, "status").startswith("I'm on Sinhala")


def test_unknown_language_is_refused(tmp_path):
    with pytest.raises(ValueError):
        Language(tmp_path / "l.json").set("fr")


def test_current_is_the_setting_the_skill_changes(monkeypatch):
    monkeypatch.setenv(language.ENV_NAME, "auto")
    skill = LanguageSkill()
    assert skill.setup(SkillContext())
    assert skill.setting is language.current()
    assert skill.setting.path != language.PROJECT_ROOT / "data" / "language.json"  # tests use a temp file
    assert language.current().value == AUTO
    run(skill, SI)
    assert language.current().value == SI
    assert LanguageSkill in discover()
