"""#38: the persona training status by voice, against temp training folders and a fake Ollama. Nothing trains."""

import json
import threading
from types import SimpleNamespace

from arvex.persona_check import MIN_EXAMPLES
from arvex.skills import SkillContext, persona_training
from arvex.skills import _local_models_api as api
from arvex.skills import _local_models_words as model_words
from arvex.skills import _persona_training_words as words
from arvex.skills.persona_training import PersonaTrainingSkill
from arvex.training_files import EVAL_FILE, OUT_DIR, TRAIN_FILE

from .local_models_fakes import ollama, ollama_down, tags  # noqa: F401

SECRET = "my bank PIN is 4321"


def chat(n: int) -> str:
    return json.dumps({"messages": [{"role": "system", "content": "ARVEX"},
                                    {"role": "user", "content": f"{SECRET} {n}"},
                                    {"role": "assistant", "content": f"Noted {n}."}]}) + "\n"


def make(tmp_path, train: int | None = None, evals: int = 5) -> tuple[PersonaTrainingSkill, SkillContext]:
    """A skill whose database sits in tmp_path; `train` chats are written to its training set (None: no set)."""
    if train is not None:
        folder = tmp_path / OUT_DIR
        folder.mkdir()
        (folder / TRAIN_FILE).write_text("".join(chat(n) for n in range(train)), encoding="utf-8")
        (folder / EVAL_FILE).write_text("".join(chat(n) for n in range(evals)), encoding="utf-8")
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db"))
    skill = PersonaTrainingSkill()
    assert skill.setup(ctx)
    return skill, ctx


async def ask(skill, ctx, said: str) -> str:
    request = skill.match(said)
    assert request is not None, said
    return await skill.run(ctx, request)


def test_the_script_and_the_skill_read_the_set_by_one_rule():
    from arvex import persona_check
    from scripts import train_persona

    assert train_persona.check_set is persona_check.check_set is persona_training.check_set


async def test_a_missing_set_says_to_build_it_first(tmp_path):
    skill, ctx = make(tmp_path)
    assert await ask(skill, ctx, "ARVEX, are you ready to train yourself?") == words.SAID_MISSING


async def test_too_few_chats_says_the_count_and_how_many_more(tmp_path):
    skill, ctx = make(tmp_path, 143)
    assert await ask(skill, ctx, "ARVEX, are you ready to train your persona?") == (
        "I have 143 chats for training and need 57 more. Keep the daily log on and I'll keep collecting.")


async def test_one_short_is_said_in_the_singular(tmp_path):
    skill, ctx = make(tmp_path, MIN_EXAMPLES - 1)
    assert "and need 1 more chat." in await ask(skill, ctx, "How many chats do you have for training?")


async def test_an_empty_set_is_too_few_not_missing(tmp_path):
    skill, ctx = make(tmp_path, 0, evals=0)
    assert (await ask(skill, ctx, "how's the training set")).startswith("I have 0 chats for training and need 200")


async def test_enough_chats_is_ready_and_reads_no_command_or_chat_aloud(tmp_path):
    skill, ctx = make(tmp_path, 312)
    line = await ask(skill, ctx, "How's your training set?")
    assert line.startswith("I have 312 chats, enough to train.") and "plan step" in line
    for never in ("python", "scripts", "--", ".py", "/", SECRET):
        assert never not in line


async def test_a_damaged_record_names_no_line_and_no_chat(tmp_path):
    skill, ctx = make(tmp_path, 312)
    with open(tmp_path / OUT_DIR / TRAIN_FILE, "a", encoding="utf-8") as f:
        f.write(f"{SECRET} not json\n")
    line = await ask(skill, ctx, "How's the training set?")
    assert line == words.SAID_DAMAGED and SECRET not in line and "line" not in line


async def test_a_record_with_wrong_roles_is_damaged_even_when_too_few(tmp_path):
    skill, ctx = make(tmp_path, 10)
    (tmp_path / OUT_DIR / EVAL_FILE).write_text(json.dumps({"messages": [{"role": "user"}]}) + "\n", encoding="utf-8")
    assert await ask(skill, ctx, "how close are you to training") == words.SAID_DAMAGED


async def test_a_set_that_isnt_utf8_is_said_plainly(tmp_path):
    skill, ctx = make(tmp_path, 300)
    (tmp_path / OUT_DIR / TRAIN_FILE).write_bytes(b"\xff\xfe\x00 broken")
    assert await ask(skill, ctx, "how's your training set") == words.SAID_UNREADABLE


async def test_a_slow_disk_still_answers_in_time(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, 300)
    monkeypatch.setattr(persona_training, "READ_TIMEOUT", 0.05)
    release = threading.Event()
    monkeypatch.setattr(persona_training, "check_set", lambda folder: release.wait(5))
    try:
        assert await ask(skill, ctx, "how's your training set") == words.SAID_UNREADABLE
    finally:
        release.set()


async def test_no_database_setting_says_the_set_is_missing():
    skill = PersonaTrainingSkill()
    ctx = SkillContext()
    assert skill.setup(ctx) and await ask(skill, ctx, "are you ready to train your model") == words.SAID_MISSING


async def test_the_model_is_installed(tmp_path, ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:3b", 1.9, "a"), ("arvex-persona:latest", 1.9, "b"))
    skill, ctx = make(tmp_path)
    assert await ask(skill, ctx, "Is your persona model installed?") == words.SAID_INSTALLED


async def test_the_model_is_not_installed(tmp_path, ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:3b", 1.9, "a"), ("arvex-personal:latest", 1.0, "c"))
    skill, ctx = make(tmp_path)
    assert await ask(skill, ctx, "do you have your persona model") == words.SAID_NOT_INSTALLED


async def test_ollama_down_uses_the_usual_words(tmp_path, ollama_down):  # noqa: F811
    skill, ctx = make(tmp_path)
    assert await ask(skill, ctx, "is arvex persona installed") == model_words.SAID_DOWN


async def test_ollama_answering_an_error_is_said(tmp_path, ollama):  # noqa: F811
    ollama.tags_status = 500
    skill, ctx = make(tmp_path)
    assert (await ask(skill, ctx, "is your persona model installed")).startswith("Ollama said: ")


async def test_refusals_start_nothing_and_touch_neither_disk_nor_ollama(tmp_path, monkeypatch):
    def never(*args):
        raise AssertionError("a refusal must not read anything")

    skill, ctx = make(tmp_path, 300)
    monkeypatch.setattr(persona_training, "check_set", never)
    monkeypatch.setattr(api, "list_models", never)
    assert await ask(skill, ctx, "Train your persona now.") == words.SAID_NO_START
    assert await ask(skill, ctx, "start persona training") == words.SAID_NO_START
    assert await ask(skill, ctx, "install the persona model") == words.SAID_NO_INSTALL
    assert await ask(skill, ctx, "Read me the training chats.") == words.SAID_COUNTS_ONLY
