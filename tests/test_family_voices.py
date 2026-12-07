"""Family voices (#254): levels in role.txt, the matcher finds who else spoke, owner-only commands, family tools."""

from types import SimpleNamespace

import numpy as np
import pytest

from arvex import commands
from arvex.guest import GUEST_TOOLS, guest_schemas
from arvex.skills import SkillContext, discover
from arvex.skills.family import FamilySkill, list_line
from arvex.tools import Tier
from arvex.voiceid import VoiceLockVerifier
from arvex.voiceroles import FAMILY, FAMILY_TOOLS, GUEST, OWNER, people, role_of, set_role, tools_for

DILSHAN = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
AMMA = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
THAMBI = np.array([0.0, 0.0, 1.0, 0.0], dtype=np.float32)
TV = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)


def enrol(voice_dir, name, vector, role=None):
    folder = voice_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / "embedding.npy", vector)
    if role:
        (folder / "role.txt").write_text(role, encoding="utf-8")


@pytest.fixture
def home(tmp_path):
    enrol(tmp_path, "dilshan", DILSHAN)
    enrol(tmp_path, "amma", AMMA, "family")
    enrol(tmp_path, "thambi", THAMBI)
    (tmp_path / "arvex").mkdir()  # ARVEX's own voiceprint folder is never a person
    np.save(tmp_path / "arvex" / "embedding.npy", TV)
    return tmp_path


class Embedder:
    def __init__(self, vector):
        self.vector = vector

    def embed(self, audio, sr=16000):
        return self.vector


def speech(seconds=2.0):
    t = np.arange(int(seconds * 16000)) / 16000
    return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


# --- levels -------------------------------------------------------------------------------------------------
def test_levels(home):
    assert role_of(home, "dilshan") == OWNER
    assert role_of(home, "amma") == FAMILY
    assert role_of(home, "thambi") == GUEST  # no role.txt: a guest
    assert role_of(home, None) is None
    (home / "thambi" / "role.txt").write_text("owner", encoding="utf-8")
    assert role_of(home, "thambi") == GUEST  # nobody else can be the owner
    assert people(home) == {"dilshan": OWNER, "amma": FAMILY, "thambi": GUEST}


def test_set_role_rules(home):
    set_role(home, "thambi", FAMILY)
    assert role_of(home, "thambi") == FAMILY
    with pytest.raises(ValueError):
        set_role(home, "dilshan", GUEST)
    with pytest.raises(ValueError):
        set_role(home, "nobody", FAMILY)
    with pytest.raises(ValueError):
        set_role(home, "amma", OWNER)


def test_family_gets_a_few_more_tools_than_a_guest():
    assert GUEST_TOOLS < FAMILY_TOOLS and {"pc_volume", "pc_media", "open_site"} <= FAMILY_TOOLS
    assert tools_for(FAMILY) == FAMILY_TOOLS and tools_for(GUEST) == GUEST_TOOLS and tools_for(None) == GUEST_TOOLS
    assert not FAMILY_TOOLS & {"email_send", "email_read", "message_me", "remember", "run_command", "shop"}
    schemas = [{"name": n, "input_schema": {"properties": {}}} for n in ("pc_volume", "email_send", "get_weather")]
    assert [s["name"] for s in guest_schemas(schemas, FAMILY_TOOLS)] == ["pc_volume", "get_weather"]
    assert [s["name"] for s in guest_schemas(schemas)] == ["get_weather"]


# --- who spoke ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("vector, verdict, speaker, role", [
    (DILSHAN, "match", None, None), (AMMA, "no_match", "amma", FAMILY), (THAMBI, "no_match", "thambi", GUEST),
    (TV, "no_match", None, None),  # ARVEX's own folder never counts as a person
])
async def test_the_lock_names_who_else_spoke(home, vector, verdict, speaker, role):
    result = await VoiceLockVerifier(home, Embedder(vector)).start(speech(), "wake").result()
    assert (result.verdict, result.speaker, result.role) == (verdict, speaker, role)


# --- the owner's commands -----------------------------------------------------------------------------------
def test_discovered():
    assert FamilySkill in discover()


@pytest.mark.parametrize("text, wanted", [
    ("Who's enrolled?", "list"), ("whose voices do you know", "list"),
    ("make amma family", ("family", "amma")), ("ARVEX, make Thambi a family member", ("family", "thambi")),
    ("make thambi a guest", ("guest", "thambi")), ("forget thambi's voice", ("remove", "thambi")),
])
def test_matches(text, wanted):
    assert FamilySkill().match(text) == wanted


@pytest.mark.parametrize("text", ["make me a coffee", "make a family tree", "forget it", "who is amma"])
def test_does_not_match(text):
    assert FamilySkill().match(text) is None


@pytest.mark.parametrize("text", ["who's enrolled", "make amma family", "forget thambi's voice"])
def test_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


def test_only_listing_is_safe_tier():
    skill = FamilySkill()
    assert skill.tier_for("list") is Tier.SAFE
    assert {skill.tier_for(r) for r in (("family", "a"), ("guest", "a"), ("remove", "a"))} == {Tier.CONFIRM}


async def test_owner_commands(home):
    skill, ctx = FamilySkill(), SkillContext(settings=SimpleNamespace(voice_dir=home))
    assert await skill.run(ctx, "list") == "I know three voices: Dilshan, the owner; Amma, family; Thambi, a guest."
    assert await skill.run(ctx, ("family", "thambi")) == "Done. Thambi is family now."
    assert await skill.run(ctx, ("guest", "dilshan")) == "That's you. You always have every permission."
    assert await skill.run(ctx, ("family", "ghost")) == "I don't know Ghost's voice yet. Enrol it first."
    assert await skill.run(ctx, ("remove", "thambi")) == "I've forgotten Thambi's voice."
    assert not (home / "thambi").exists()
    assert await skill.run(ctx, ("remove", "thambi")) == "I don't know Thambi's voice."
    assert list_line(home / "nobody") == "I don't know anyone's voice yet."
