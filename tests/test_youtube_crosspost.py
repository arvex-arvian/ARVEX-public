"""The Reel and TikTok cross-post pack (#1122): tmp_path and fake clocks. No network, sign-in or upload."""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arvex.autopilot import jobs as autopilot_jobs
from arvex.skills import SkillContext, discover, find_skill, load_skills, run_skill
from arvex.skills.youtube_crosspost import (
    SAID_KEPT,
    SAID_NOTHING,
    SAID_POST_YOURSELF,
    SAID_SAVE_FAILED,
    SAID_UNKNOWN,
    YoutubeCrosspostSkill,
)
from arvex.youtube import channels, character, crosspost, postcheck
from arvex.youtube.review import VIDEO, Review

from .test_youtube_postcheck import job_for
from .test_youtube_review import make_short, voice_short

QUESTION = "Which prompt trick will you try first?"
NOW = datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc)  # 25 hours after the test Shorts went public
DOCS = Path(__file__).resolve().parents[1] / "docs" / "VOICE_COMMANDS.md"


def live_short(root, name="2026-11-03-nova-prompts", channel="nova", title="Three prompt tricks",
               hook="Your prompts are too vague", topic="prompt tricks", question=QUESTION, result="ok",
               public=True, approve=True):
    """An uploaded Short: approved (or not), with a saved post-upload check of `result`."""
    folder = make_short(root, name, hook=hook, topic=topic)
    script = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    script["channel"] = channel
    if question is not None:
        script["question"] = question
    (folder.path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    voice_short(folder)
    (folder.path / VIDEO).write_bytes(b"\x00" * 1000)
    past = (folder.path / VIDEO).stat().st_mtime - 60
    os.utime(folder.path / "words.json", (past - 1, past - 1))
    os.utime(folder.path / VIDEO, (past, past))
    if approve:
        review = Review(folder)
        for item in review.owner_items():
            review.answer(item.id, True)
        assert review.approve()
    (folder.path / "uploaded.json").write_text(json.dumps(
        {"video_id": "vid1", "publish_at": "2026-11-04T08:00+00:00", "channel": channel,
         "title": f"{title} #Shorts", "description": "Made with AI."}), encoding="utf-8")
    items = [{"id": "visibility", "ok": public, "note": ""}, {"id": "ai_label", "ok": True, "note": ""}]
    (folder.path / postcheck.FILE).write_text(json.dumps({"result": result, "items": items}), encoding="utf-8")
    return folder


def pack_of(folder):
    return json.loads((folder.path / crosspost.PACK_JSON).read_text(encoding="utf-8"))


# ---- the pack ----

def test_a_live_approved_short_gets_both_sections_with_the_right_account_and_file(tmp_path):
    folder = live_short(tmp_path)
    assert crosspost.write(folder)
    pack = pack_of(folder)
    assert pack["video"] == "short.mp4" and pack["title"] == "Three prompt tricks"
    assert pack["platforms"]["instagram"] == {"account": "@aiin30seconds.ai", "posted": False}
    assert pack["platforms"]["tiktok"] == {"account": "@aiin30seconds.ai", "posted": False}
    md = (folder.path / crosspost.PACK_MD).read_text(encoding="utf-8")
    instagram, tiktok = md.split("## Instagram Reel")[1].split("## TikTok")
    for section in (instagram, tiktok):
        assert "@aiin30seconds.ai" in section and "`short.mp4`" in section and pack["caption"] in section
    assert "Nothing here is posted by ARVEX" in md


@pytest.mark.parametrize("channel, handle", [("byte", "@cloudcyber30"), ("revo", "@enginein30")])
def test_each_channel_uses_its_own_handle(tmp_path, channel, handle):
    folder = live_short(tmp_path, channel=channel)
    assert crosspost.write(folder)
    assert {p["account"] for p in pack_of(folder)["platforms"].values()} == {handle}


@pytest.mark.parametrize("kw", [
    {"approve": False},  # never approved
    {"public": False, "result": "failed"},  # private
    {"result": "failed"},  # public, but another check failed
    {"result": "unreached"},  # not checked yet
    {"public": False},  # a saved "ok" that didn't see it public
    {"channel": "other"},  # not one of our channels
])
def test_no_pack_unless_approved_and_checked_public(tmp_path, kw):
    folder = live_short(tmp_path, **kw)
    assert not crosspost.write(folder)
    assert not (folder.path / crosspost.PACK_JSON).exists() and not (folder.path / crosspost.PACK_MD).exists()


def test_no_pack_without_a_post_check_or_after_the_video_changed(tmp_path):
    folder = live_short(tmp_path)
    (folder.path / postcheck.FILE).unlink()
    assert not crosspost.write(folder)
    other = live_short(tmp_path, "2026-11-04-nova-other", hook="Stop typing long prompts", topic="short prompts")
    (other.path / VIDEO).write_bytes(b"\x01" * 1000)  # edited after approval
    assert not crosspost.write(other)


def test_caption_order_three_hashtags_and_length(tmp_path):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    phrase, tags, ai_line, question = pack_of(folder)["caption"].split("\n\n")
    assert phrase == "prompt tricks" and question == QUESTION
    assert tags.split() == list(channels.by_id("nova").hashtags) and len(tags.split()) == 3
    assert ai_line == f"Nova is an AI character. {character.AI_LINE}"


def test_a_long_script_with_hashtags_still_gives_three_tags_and_fits(tmp_path):
    channel = channels.by_id("byte")
    script = {"topic": "#scam " * 2000, "question": "#why " * 2000 + "?"}
    text = crosspost.caption(script, channel, "x")
    assert len(text) <= crosspost.CAPTION_MAX and text.count("#") == 3
    assert text.split("\n\n")[1] == " ".join(channel.hashtags)


def test_no_question_or_topic_falls_back(tmp_path):
    text = crosspost.caption({}, channels.by_id("revo"), "Why turbos whistle")
    phrase, _, _, question = text.split("\n\n")
    assert phrase == "Why turbos whistle" and question == crosspost.DEFAULT_QUESTION


def test_the_ai_label_steps_are_the_shared_ones(tmp_path, monkeypatch):
    monkeypatch.setitem(character.AI_LABEL_STEPS, "TikTok", ["A changed step."])
    folder = live_short(tmp_path)
    crosspost.write(folder)
    pack = pack_of(folder)
    assert pack["ai_label"] == {"Instagram": character.AI_LABEL_STEPS["Instagram"], "TikTok": ["A changed step."]}
    assert "1. A changed step." in (folder.path / crosspost.PACK_MD).read_text(encoding="utf-8")
    assert any("@aiin30seconds.ai" in c for c in pack["checklist"])
    assert [c.split(":")[0] for c in pack["checklist"]] == ["Signed in to the right account", "AI label turned on.",
                                                           "Caption pasted.", "Post is live."]


def test_writing_twice_gives_the_same_files(tmp_path):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    first = [(folder.path / n).read_bytes() for n in (crosspost.PACK_JSON, crosspost.PACK_MD)]
    assert crosspost.write(folder)
    assert [(folder.path / n).read_bytes() for n in (crosspost.PACK_JSON, crosspost.PACK_MD)] == first


def test_a_pack_marked_posted_is_never_rewritten(tmp_path, monkeypatch):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    assert crosspost.mark(folder.path, ("instagram",)) == ("tiktok",)
    before = [(folder.path / n).read_bytes() for n in (crosspost.PACK_JSON, crosspost.PACK_MD)]
    monkeypatch.setitem(character.AI_LABEL_STEPS, "TikTok", ["A changed step."])
    assert crosspost.write(folder)
    assert [(folder.path / n).read_bytes() for n in (crosspost.PACK_JSON, crosspost.PACK_MD)] == before
    assert "## Instagram Reel (posted)" in before[1].decode()


def test_an_unposted_pack_follows_a_change(tmp_path, monkeypatch):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    monkeypatch.setitem(character.AI_LABEL_STEPS, "TikTok", ["A changed step."])
    crosspost.write(folder)
    assert pack_of(folder)["ai_label"]["TikTok"] == ["A changed step."]


def test_an_unposted_pack_is_removed_once_the_short_is_edited(tmp_path):
    folder = live_short(tmp_path)
    assert crosspost.write(folder) and len(crosspost.refresh(tmp_path, NOW)) == 1
    (folder.path / VIDEO).write_bytes(b"\x01" * 1000)  # edited after approval, re-approval pending
    results = [postcheck.Result(folder.path.name, "nova", "t", datetime.now(), "ok", ())]
    assert crosspost.write_for(tmp_path, results) == 0
    assert not (folder.path / crosspost.PACK_JSON).exists() and not (folder.path / crosspost.PACK_MD).exists()
    assert crosspost.refresh(tmp_path, NOW) == []


def test_a_posted_pack_is_kept_when_the_short_is_edited(tmp_path):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    crosspost.mark(folder.path, ("tiktok",))
    (folder.path / VIDEO).write_bytes(b"\x01" * 1000)
    assert crosspost.write(folder)
    assert pack_of(folder)["platforms"]["tiktok"]["posted"] is True


def test_an_unreadable_pack_is_not_removed(tmp_path):
    folder = live_short(tmp_path)
    crosspost.write(folder)
    broken = (folder.path / crosspost.PACK_JSON).read_text(encoding="utf-8").replace('"posted": false', '"posted": tr')
    (folder.path / crosspost.PACK_JSON).write_text(broken, encoding="utf-8")  # a hand edit that broke the JSON
    (folder.path / VIDEO).write_bytes(b"\x01" * 1000)  # and the Short isn't ready any more
    assert not crosspost.write(folder)
    assert (folder.path / crosspost.PACK_JSON).read_text(encoding="utf-8") == broken
    assert (folder.path / crosspost.PACK_MD).exists()


def test_only_recent_shorts_are_offered(tmp_path):
    live_short(tmp_path)
    public = datetime(2026, 11, 4, 8, 0, tzinfo=timezone.utc)  # the publish_at in live_short's uploaded.json
    assert len(crosspost.refresh(tmp_path, public + crosspost.RECENT)) == 1
    old = public + crosspost.RECENT + timedelta(minutes=1)
    assert crosspost.refresh(tmp_path, old) == []
    fresh = live_short(tmp_path, "2026-11-04-nova-new", hook="Stop typing long prompts", topic="short prompts")
    assert crosspost.refresh(tmp_path, old) == []  # an old Short gets no new pack either
    assert not (fresh.path / crosspost.PACK_JSON).exists()


def test_mark_with_no_pack_says_so(tmp_path):
    folder = live_short(tmp_path, approve=False)
    assert crosspost.mark(folder.path, ("tiktok",)) is None


def test_write_for_writes_only_shorts_that_passed(tmp_path):
    good = live_short(tmp_path)
    bad = live_short(tmp_path, "2026-11-04-byte-x", channel="byte", hook="Lock your phone now", topic="phone lock")
    results = [postcheck.Result(good.path.name, "nova", "t", datetime.now(), "ok", ()),
               postcheck.Result(bad.path.name, "byte", "t", datetime.now(), "failed", ())]
    assert crosspost.write_for(tmp_path, results) == 1
    assert (good.path / crosspost.PACK_JSON).exists() and not (bad.path / crosspost.PACK_JSON).exists()


def test_write_for_survives_a_folder_it_cannot_write(tmp_path, monkeypatch):
    good = live_short(tmp_path)

    def fail(*_a, **_k):
        raise PermissionError("locked")

    monkeypatch.setattr(crosspost, "_write_atomic", fail)
    results = [postcheck.Result(good.path.name, "nova", "t", datetime.now(), "ok", ())]
    assert crosspost.write_for(tmp_path, results) == 0


async def test_the_post_check_job_writes_the_pack(tmp_path, monkeypatch):
    folder = live_short(tmp_path)
    ok = postcheck.Result(folder.path.name, "nova", "t", datetime.now(), "ok", ())

    async def check_due(root, client, now):
        return [ok]

    monkeypatch.setattr(postcheck, "check_due", check_due)
    jobs = job_for(tmp_path, object(), None, monkeypatch)
    assert await jobs.post_check() == "post check: 1 OK"
    assert pack_of(folder)["channel"] == "nova"


async def test_a_pack_failure_never_stops_the_post_check_job(tmp_path, monkeypatch):
    async def check_due(root, client, now):
        return []

    def broken(*_a):
        raise RuntimeError("boom")

    monkeypatch.setattr(postcheck, "check_due", check_due)
    monkeypatch.setattr(autopilot_jobs.crosspost, "write_for", broken)
    jobs = job_for(tmp_path, object(), None, monkeypatch)
    assert await jobs.post_check() == "post check: nothing to check yet"


def test_asking_again_does_not_recheck_a_short_that_has_a_pack(tmp_path, monkeypatch):
    live_short(tmp_path)
    assert len(crosspost.refresh(tmp_path, NOW)) == 1
    checked = []
    monkeypatch.setattr(crosspost, "ready", lambda folder: checked.append(folder) or None)
    assert [w.title for w in crosspost.refresh(tmp_path, NOW)] == ["Three prompt tricks"]
    assert checked == []


def test_every_channel_has_a_handle_and_three_hashtags():
    for channel in channels.CHANNELS:
        assert channel.handle.startswith("@")
        assert len(channel.hashtags) == 3 and all(t.startswith("#") and " " not in t for t in channel.hashtags)
    assert {c.id: c.handle for c in channels.CHANNELS} == {
        "nova": "@aiin30seconds.ai", "byte": "@cloudcyber30", "revo": "@enginein30"}


# ---- by voice ----

class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 5, 9, 0)

    def __call__(self):
        return self.now


def skill_for(tmp_path):
    clock = Clock()
    return YoutubeCrosspostSkill(root=tmp_path, clock=clock), clock


def say(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), request)]

    (line,) = asyncio.run(go())
    return line


def test_found_automatically():
    assert YoutubeCrosspostSkill in discover()


@pytest.mark.parametrize("text", ["what needs cross-posting?", "anything to cross post?",
                                  "Nova's Short is on Instagram", "Byte's Short is on TikTok",
                                  "Revo's Short is cross-posted", "post it to TikTok", "post the Reel",
                                  "upload it to Instagram"])
def test_no_other_skill_takes_the_phrases(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "youtube_crosspost", text


def test_nothing_to_cross_post(tmp_path):
    skill, _ = skill_for(tmp_path)
    assert say(skill, "What needs cross-posting?") == SAID_NOTHING
    live_short(tmp_path, approve=False)
    assert say(skill, "ARVEX, anything to cross post?") == SAID_NOTHING


def test_the_list_names_channel_and_title_and_writes_the_packs(tmp_path):
    nova = live_short(tmp_path)
    live_short(tmp_path, "2026-11-04-revo-turbo", channel="revo", title="Why turbos whistle",
               hook="That whistle is your turbo", topic="turbo whistle")
    skill, _ = skill_for(tmp_path)
    assert say(skill, "what needs cross-posting?") == (
        "2 to cross-post: Nova's 'Three prompt tricks' and Revo's 'Why turbos whistle'.")
    assert pack_of(nova)["channel"] == "nova"


def test_marking_is_kept_across_restarts(tmp_path):
    folder = live_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    assert say(skill, "Nova's Short is on Instagram") == (
        "Ticked off, sir. Nova's 'Three prompt tricks' is on Instagram. TikTok is still to do.")
    again, _ = skill_for(tmp_path)  # a new start
    assert pack_of(folder)["platforms"]["instagram"]["posted"] is True
    assert say(again, "what needs cross posting") == "1 to cross-post: Nova's 'Three prompt tricks'."
    assert say(again, "Nova's short is on TikTok") == "Ticked off, sir. Nova's 'Three prompt tricks' is cross-posted."
    assert say(again, "what needs cross posting") == SAID_NOTHING


def test_cross_posted_marks_both(tmp_path):
    folder = live_short(tmp_path, channel="byte")
    skill, _ = skill_for(tmp_path)
    assert "is cross-posted" in say(skill, "Byte's Short is cross-posted")
    assert all(p["posted"] for p in pack_of(folder)["platforms"].values())


def test_nothing_waiting_for_that_channel(tmp_path):
    live_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    assert say(skill, "Revo's Short is on TikTok") == "Nothing of Revo's is waiting to go on TikTok, sir."


def test_two_waiting_asks_which_title(tmp_path):
    first = live_short(tmp_path)
    second = live_short(tmp_path, "2026-11-05-nova-agents", title="Agents in one minute", hook="Agents do the work",
                        topic="ai agents")
    skill, _ = skill_for(tmp_path)
    assert say(skill, "Nova's Short is on TikTok") == "Which one, sir? 'Three prompt tricks' or 'Agents in one minute'."
    assert skill.match("the weather") is None
    assert say(skill, "agents in one minute") == (
        "Ticked off, sir. Nova's 'Agents in one minute' is on TikTok. Instagram is still to do.")
    assert pack_of(second)["platforms"]["tiktok"]["posted"] is True
    assert pack_of(first)["platforms"]["tiktok"]["posted"] is False
    assert skill.match("three prompt tricks") is None  # the question is answered


def test_which_title_can_be_cancelled_and_times_out(tmp_path):
    live_short(tmp_path)
    live_short(tmp_path, "2026-11-05-nova-agents", title="Agents in one minute", hook="Agents do the work",
               topic="ai agents")
    skill, clock = skill_for(tmp_path)
    say(skill, "Nova's Short is on Instagram")
    assert say(skill, "never mind") == SAID_KEPT
    say(skill, "Nova's Short is on Instagram")
    clock.now += timedelta(minutes=3)
    assert skill.match("agents in one minute") is None


def test_unknown_channel_and_refusals(tmp_path):
    folder = live_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    crosspost.write(folder)
    before = (folder.path / crosspost.PACK_JSON).read_bytes()
    assert say(skill, "Zed's Short is on TikTok") == SAID_UNKNOWN
    for text in ("post it to TikTok", "post the Reel", "upload it to Instagram", "cross-post it"):
        assert say(skill, text) == SAID_POST_YOURSELF
    assert (folder.path / crosspost.PACK_JSON).read_bytes() == before


def test_a_save_failure_is_said(tmp_path, monkeypatch):
    live_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    crosspost.refresh(tmp_path, NOW)

    def fail(*_a, **_k):
        raise PermissionError("locked")

    monkeypatch.setattr(crosspost, "_write_atomic", fail)
    assert say(skill, "Nova's Short is on TikTok") == SAID_SAVE_FAILED


@pytest.mark.parametrize("text", ["post the Short now", "what is cross posting", "the Short is on TikTok",
                                  "tell me about TikTok", "my short is on tiktok"])
def test_other_phrases_are_not_taken(tmp_path, text):
    skill, _ = skill_for(tmp_path)
    assert skill.match(text) is None


def test_the_voice_commands_are_documented():
    text = DOCS.read_text(encoding="utf-8")
    for phrase in ("what needs cross-posting?", "Nova's Short is on Instagram", "post it to TikTok"):
        assert phrase in text
