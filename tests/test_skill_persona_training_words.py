"""#38: which words reach the persona training status, which go on to Claude or other skills, and the order."""

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills._persona_training_words import parse, ready_line, too_few_line

HEARD = [
    ("ARVEX, are you ready to train your persona?", "ready"),
    ("are you ready to train your model", "ready"),
    ("Are you ready to train yourself?", "ready"),
    ("How's your training set?", "ready"),
    ("how’s the training set", "ready"),
    ("how is the training set", "ready"),
    ("How many chats do you have for training?", "ready"),
    ("how close are you to training", "ready"),
    ("how close are you to training your persona", "ready"),
    ("Is your persona model installed?", "model"),
    ("is ARVEX persona installed", "model"),
    ("is arvex-persona installed", "model"),
    ("do you have your persona model", "model"),
    ("Train your persona now.", "start"),
    ("train your persona", "start"),
    ("start training", "start"),
    ("start persona training", "start"),
    ("install your persona model", "install"),
    ("install the persona model", "install"),
    ("download your persona model", "install"),
    ("read me the training chats", "read"),
    ("show me the training chats", "read"),
]

NOT_OURS = [
    "what's your persona",
    "tell me about your training",
    "are you ready",
    "is the model installed",
    "how's training going at the gym",
    "train the dog",
    "which local models do you have",
    "download qwen 2.5 7b",
    "how many chats do you have",
]


@pytest.mark.parametrize(("said", "kind"), HEARD)
def test_heard(said, kind):
    assert parse(said) == kind


@pytest.mark.parametrize("said", NOT_OURS)
def test_not_ours(said):
    assert parse(said) is None


@pytest.mark.parametrize(("said", "kind"), HEARD)
def test_no_other_skill_takes_our_words_first(said, kind):
    found = find_skill(load_skills(SkillContext()), said)
    assert found is not None and found[0].name == "persona_training" and found[1] == kind


def test_the_local_model_manager_keeps_its_own_words():
    found = find_skill(load_skills(SkillContext()), "which local models do you have")
    assert found is not None and found[0].name == "local_models"


def test_the_lines_count_without_commands():
    assert too_few_line(1, 199).startswith("I have 1 chat for training and need 199 more.")
    assert "python" not in ready_line(250) and "--plan" not in ready_line(250)
