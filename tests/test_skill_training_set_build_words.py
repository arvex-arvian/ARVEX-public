"""#37: what "build your training set" hears and says, that it stays off the network, and its place in the matcher."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import training_set
from arvex.skills import SkillContext, find_skill, load_skills, training_set_build
from arvex.skills import _persona_training_words as persona_words
from arvex.skills import _training_set_build_words as words
from arvex.skills.training_set_build import TrainingSetBuildSkill

from .test_skill_training_set_build import database

NETWORK = {"httpx", "aiohttp", "requests", "socket", "urllib", "anthropic", "http", "websockets"}


@pytest.mark.parametrize("module", [training_set_build, words, training_set])
def test_the_skill_imports_no_network_client(module):
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 0}
    assert not {name.split(".")[0] for name in names} & NETWORK


def test_owner_only_and_off_without_a_database():
    assert TrainingSetBuildSkill.guest_ok is False
    assert not TrainingSetBuildSkill().setup(SkillContext())
    assert not TrainingSetBuildSkill().setup(SkillContext(settings=SimpleNamespace(db_path=None), memory=object()))


def test_one_chat_and_none_left_out_read_naturally():
    assert words.built_line(1, 0) == "Done. I kept 1 chat and left none out."
    assert words.built_line(143, 52) == "Done. I kept 143 chats and left out 52."
    assert words.dry_line(1204, 0) == "I could use 1204 chats and would leave none out. I haven't changed anything."


BUILD = ["build your training set", "ARVEX, refresh your training set.", "update your training data",
         "Can you rebuild the training set now please?", "could you build your training data"]
COUNT = ["how many chats could you use for training?", "How many chats can you use for training"]
PERSONA = ["are you ready to train your persona?", "how many chats do you have for training?",
           "how's your training set?", "read me the training chats", "train your persona"]
NEITHER = ["what is a training set?", "how do I build your training set?",
           "when did you last build your training set?", "don't build your training set",
           "build a training set for my model"]


async def test_the_matcher_sends_each_phrase_to_the_right_skill(tmp_path):
    db, memory = database(tmp_path)
    try:  # every discovered skill, so the daily log (order 20) and the rest get their turn first
        skills = load_skills(SkillContext(settings=SimpleNamespace(db_path=db, user_name="Dilshan"), memory=memory))
        names = [s.name for s in skills]
        assert "training_set_build" in names and "persona_training" in names
        for phrases, want in ((BUILD, "training_set_build"), (COUNT, "training_set_build"),
                              (PERSONA, "persona_training")):
            for said in phrases:
                found = find_skill(skills, said)
                assert found is not None and found[0].name == want, (said, found and found[0].name)
        for said in NEITHER:
            found = find_skill(skills, said)
            assert found is None or found[0].name not in ("training_set_build", "persona_training"), said
        assert words.parse("how many chats do you have for training") is None
        assert persona_words.parse("build your training set") is None
    finally:
        memory.close()
