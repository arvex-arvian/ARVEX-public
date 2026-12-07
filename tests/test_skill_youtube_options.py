"""Voice commands for a Short's options A to C (#1052). tmp_path and a fake hub: no network, mic or API key."""

import json

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.youtube_options import (
    SAID_ALREADY,
    SAID_GONE,
    SAID_NO_HOST,
    SAID_NO_OPTIONS,
    SAID_NO_SHORT,
    SAID_NOT_NOW,
    SAID_NOTE_LONG,
    SAID_NOTED,
    SAID_PREVIEW,
    SAID_UPLOADED,
    YoutubeOptionsSkill,
)
from arvex.tools import Tier
from arvex.youtube import preview
from arvex.youtube.review import Review
from arvex.youtube.upload import UPLOADED

from .test_youtube_review import FakeHub, make_short


@pytest.fixture
def skill(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_PHONE_HOST", "pc.tail1234.ts.net")
    now = {"t": 0.0}
    found = YoutubeOptionsSkill(root=tmp_path, monotonic=lambda: now["t"])
    found.now = now
    assert found.setup(SkillContext())
    return found


async def say(skill, text, ctx=None):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx or SkillContext(), request)


def test_found_automatically():
    assert any(c.__name__ == "YoutubeOptionsSkill" for c in discover())


@pytest.mark.parametrize("text, want", [
    ("ARVEX, read me the options", ("read",)), ("what are the options?", ("read",)),
    ("go with option B", ("pick", "B")), ("Pick option C.", ("pick", "C")), ("option a please", ("pick", "A")),
    ("go with option bee", ("pick", "B")),
    ("change the Short: make it funnier", ("change", "make it funnier")),
    ("Change the short, Make The Hook Louder!", ("change", "Make The Hook Louder!")),
    ("show me the preview", ("preview",)), ("open the Short preview", ("preview",)),
])
def test_phrases(skill, text, want):
    assert skill.match(text) == want


@pytest.mark.parametrize("text", ["read me the script", "what are my options for dinner", "change the channel",
                                  "change the short", "go with the flow", "use template T3", "option d"])
def test_other_requests_are_left_alone(skill, text):
    assert skill.match(text) is None


def test_short_forms_only_while_the_newest_short_waits_for_a_pick(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_PHONE_HOST", "")
    make_short(tmp_path, "2026-10-28-a", choice="A")
    picked = YoutubeOptionsSkill(root=tmp_path)
    picked.setup(SkillContext())
    assert picked.match("B please") is None and picked.match("pick B") is None
    make_short(tmp_path, "2026-10-29-b", choice=None)
    waiting = YoutubeOptionsSkill(root=tmp_path)
    waiting.setup(SkillContext())
    assert waiting.match("B please") == ("pick", "B") and waiting.match("pick C") == ("pick", "C")
    preview.choose(make_short(tmp_path, "2026-10-30-c", choice=None), "A")  # a pick clears the wait
    assert waiting.match("B please") is None


def test_a_pick_is_confirm_tier(skill):
    assert skill.tier_for(("pick", "B")) is Tier.CONFIRM
    assert skill.tier_for(("read",)) is Tier.SAFE and skill.tier_for(("change", "x")) is Tier.SAFE


async def test_read_me_the_options(skill, tmp_path):
    assert await say(skill, "read me the options") == SAID_NO_SHORT
    make_short(tmp_path, "2026-10-28-a", choice=None)
    said = await say(skill, "read me the options")
    assert said.startswith("Three openings, sir. A: clipboard history. Copy ten things at once. B: Clipboard history.")
    assert said.endswith("Which one?")


async def test_an_old_short_has_no_options(skill, tmp_path):
    make_short(tmp_path, "2026-10-28-a", choice="old")
    assert await say(skill, "read me the options") == SAID_NO_OPTIONS
    assert await say(skill, "go with option B") == SAID_NO_OPTIONS and skill.take_question() is None


async def test_a_pick_asks_once_and_a_yes_saves_it(skill, tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    assert await say(skill, "go with option B") == "Use option B for clipboard history?"
    question = skill.take_question()
    assert question is not None and skill.take_question() is None
    assert await question.answer(True) == "Option B it is. Say review the Short when you're ready."
    assert Review(folder).choice == "B" and not Review(folder).approved()
    assert await say(skill, "go with option B") == SAID_ALREADY.format(letter="B")


@pytest.mark.parametrize("late", [False, True])
async def test_a_no_or_a_late_yes_changes_nothing(skill, tmp_path, late):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    await say(skill, "pick option C")
    question = skill.take_question()
    skill.now["t"] = 500.0 if late else 0.0
    assert await question.answer(late) == SAID_NOT_NOW
    assert Review(folder).choice is None


async def test_a_new_short_between_question_and_yes_is_left_alone(skill, tmp_path):
    first = make_short(tmp_path, "2026-10-28-a", choice=None)
    await say(skill, "go with option C")
    question = skill.take_question()
    make_short(tmp_path, "2026-10-29-b", choice=None)
    assert await question.answer(True) == SAID_GONE and Review(first).choice is None


async def test_an_uploaded_short_keeps_its_pick(skill, tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    (folder.path / UPLOADED).write_text("{}", encoding="utf-8")
    await say(skill, "go with option C")
    assert await skill.take_question().answer(True) == SAID_UPLOADED and Review(folder).choice == "A"


async def test_a_pick_after_an_approval_says_it_must_be_reviewed_again(skill, tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()
    await say(skill, "go with option C")
    said = await skill.take_question().answer(True)
    assert "clears the earlier approval" in said and not Review(folder).approved()


async def test_a_change_note_is_kept_and_the_short_stays_a_draft(skill, tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    before = (folder.path / "script.json").read_text()
    assert await say(skill, "change the Short: make it funnier") == SAID_NOTED
    review = Review(folder)
    assert review.changes[-1]["note"] == "make it funnier" and review.changes[-1]["from"] == "voice"
    assert review.status == "draft" and (folder.path / "script.json").read_text() == before
    assert await say(skill, "change the short " + "x" * 501) == SAID_NOTE_LONG.format(max=500)


async def test_show_me_the_preview_puts_the_link_on_the_face(skill, tmp_path):
    make_short(tmp_path, "2026-10-28-a", choice="B")
    hub = FakeHub()
    assert await say(skill, "show me the preview", SkillContext(hub=hub)) == SAID_PREVIEW
    name, items = hub.lists[-1]
    assert name == "Short preview" and items[-1]["text"] == "https://pc.tail1234.ts.net/#short=2026-10-28-a"
    assert [row["done"] for row in items[:3]] == [False, True, False]
    assert json.dumps(items).count("#short=") == 1


async def test_a_storyboard_short_without_options_still_gets_its_preview_link(skill, tmp_path):
    make_short(tmp_path, "2026-10-28-a", choice="old")  # no options A to C, like a storyboard Short (#1064)
    hub = FakeHub()
    assert await say(skill, "show me the preview", SkillContext(hub=hub)) == SAID_PREVIEW
    assert hub.lists[-1][1] == [{"text": "https://pc.tail1234.ts.net/#short=2026-10-28-a", "done": False}]
    assert await say(skill, "read me the options") == SAID_NO_OPTIONS  # the rest still needs options


async def test_without_a_phone_host_it_says_how(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_PHONE_HOST", "")
    make_short(tmp_path, "2026-10-28-a")
    found = YoutubeOptionsSkill(root=tmp_path)
    found.setup(SkillContext())
    assert await say(found, "show me the preview", SkillContext(hub=FakeHub())) == SAID_NO_HOST
