"""#39: what the local model manager hears, with no I/O, and its allowlist."""

import pytest

from arvex.skills import discover
from arvex.skills._local_models_words import ALLOWED, canon, list_line, no_room_line, parse, refuse_line
from arvex.skills.local_models import LocalModelsSkill
from arvex.tools import Tier


def test_the_skill_is_found():
    assert LocalModelsSkill in discover()


@pytest.mark.parametrize("said, want", [
    ("ARVEX, which local models do you have?", ("list",)),
    ("What models do you have", ("list",)),
    ("list the local models", ("list",)),
    ("Download qwen 2.5 7b", ("pull", "qwen2.5:7b")),
    ("download Qwen 2.5, 7B please", ("pull", "qwen2.5:7b")),
    ("download kwen 2.5 3 billion", ("pull", "qwen2.5:3b")),
    ("fetch the model llama 3.2 3b", ("pull", "llama3.2:3b")),
    ("pull qwen2.5:3b", ("pull", "qwen2.5:3b")),
    ("Update the local brain.", ("update",)),
    ("update the backup model", ("update",)),
    ("Remove qwen 2.5 7b", ("remove", "qwen 2 5 7b")),
    ("delete the model mistral", ("remove", "mistral")),
])
def test_commands(said, want):
    assert parse(said) == want


@pytest.mark.parametrize("said", ["download mistral", "download qwen 3 32b", "install llama 3.1 70b model",
                                  "download the deepseek model"])
def test_a_model_off_the_list_is_refused_here_not_sent_to_claude(said):
    assert parse(said)[0] == "refuse"


@pytest.mark.parametrize("said", ["download the report", "delete the reminder", "remove my alarm",
                                  "which brain do you have", "which local model do you have", "update yourself",
                                  "install spotify", "download queen bohemian rhapsody",
                                  "pull up the model y specs", "delete my lama photos"])
def test_other_requests_are_left_alone(said):
    assert parse(said) is None


def test_canon_ignores_spelling_and_tags():
    assert canon("qwen2.5:7b") == canon("Quen 2.5 7 billion") == "qwen257b"
    assert canon("llama3.2:latest") == canon("lama 3.2")


def test_the_allowlist_is_the_three_from_the_spec():
    assert set(ALLOWED) == {"qwen2.5:3b", "qwen2.5:7b", "llama3.2:3b"}
    assert refuse_line() == "I can only fetch these: qwen 2.5 3b, qwen 2.5 7b and llama 3.2 3b."


def test_lines():
    assert list_line([("llama3.2:3b", 2_000_000_000), ("qwen2.5:3b", 1_930_000_000)], "qwen2.5:3b") == \
        "I have 2 local models: llama 3.2 3b, 2.0 GB; qwen 2.5 3b, 1.9 GB. My backup brain is qwen 2.5 3b."
    assert list_line([], None) == "Ollama has no models yet."
    assert no_room_line(4.7, 3_100_000_000, "C:") == \
        "That needs about 4.7 GB and there's 3.1 GB free on C:, so I didn't start."


@pytest.mark.parametrize("request_, tier", [(("list",), Tier.SAFE), (("refuse", "x"), Tier.SAFE),
                                            (("pull", "qwen2.5:3b"), Tier.CONFIRM), (("update",), Tier.CONFIRM),
                                            (("remove", "x"), Tier.CONFIRM)])
def test_tiers(request_, tier):
    skill = LocalModelsSkill()
    assert skill.tier_for(request_) is tier and skill.guest_ok is False
