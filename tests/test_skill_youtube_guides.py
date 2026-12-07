"""GUIDE comments and the guide switch by voice (#1123): fixed drafts, no Claude call, one reply per viewer per
video, sent only through the "send those replies" yes. No network, Claude or YouTube."""

import datetime as dt
import json

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.guide_funnel import GuideFunnelSkill
from arvex.skills.youtube_comments import SAID_CHECKING, SAID_NO_GUIDES, SAID_NOT_HEARD
from arvex.youtube import slots
from arvex.youtube.analytics import YouTubeUnreachable
from arvex.youtube.comments import YouTubeComment

from .test_skill_youtube_comments import build, say

URL_NOVA = "https://dilshan.gumroad.com/l/ai-pack"
URL_BYTE = "https://dilshan.payhip.com/b/devops"
WHEN = dt.datetime(2026, 11, 5, 9, 0, tzinfo=dt.timezone.utc)


def c(id, text, video="vN", author="Sam", author_id=""):
    return YouTubeComment(id, video, "Tip", author, text, WHEN, author_id or f"UC-{author}")


def setup_root(tmp_path, nova=(URL_NOVA, True), byte=(URL_BYTE, True), revo=("", True)):
    """A Shorts root whose uploads say vN is Nova's, vB Byte's and vR Revo's, and the guide settings."""
    root = tmp_path / "shorts"
    root.mkdir()
    lines = [{"video_id": "vN", "channel": "nova"}, {"video_id": "vB", "channel": "byte"},
             {"video_id": "vR", "channel": "revo"}]
    (root / "uploaded.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    settings = slots.load(root)
    for channel, (url, on) in {"nova": nova, "byte": byte, "revo": revo}.items():
        settings.guides[channel] = slots.Guide(url, on)
    slots.save(root, settings)
    return root


def skill_for(tmp_path, comments, items=(), answers=(), **guides):
    root = setup_root(tmp_path, **guides)
    skill, ctx, yt, claude, asked = build(comments, items, answers=answers, tmp_path=tmp_path)
    skill.shorts_root, skill.guide_file = root, tmp_path / "guide-replied.json"
    return skill, ctx, yt, claude, asked


def held(tmp_path):
    path = tmp_path / "held.json"
    return {h["id"] for h in json.loads(path.read_text())} if path.exists() else set()


async def test_guide_requests_are_counted_per_channel_and_sent_only_after_the_yes(tmp_path):
    comments = [c("g1", "GUIDE", "vN", "Ana"), c("g2", "guide!", "vN", "Ben"), c("g3", "Guide 🙏", "vB", "Cy"),
                c("q1", "How do I start?", "vN", "Dee")]
    skill, ctx, yt, claude, asked = skill_for(tmp_path, comments, answers=[True])
    lines = await say(skill, ctx, "any guide requests?")
    assert lines == [SAID_CHECKING, "3 guide requests: 2 on Nova, 1 on Byte. Say 'send those replies' to post them."]
    assert claude.calls == [] and yt.posted == []  # no Claude call, nothing sent yet
    assert await say(skill, ctx, "send those replies") == ["Done. Three replies posted."]
    assert asked == ["Post three replies on YouTube"]  # the CONFIRM yes, as for any reply
    assert yt.posted == [("g1", f"Here you go: {URL_NOVA} Enjoy!"), ("g2", f"Here you go: {URL_NOVA} Enjoy!"),
                         ("g3", f"Here you go: {URL_BYTE} Enjoy!")]
    assert json.loads((tmp_path / "guide-replied.json").read_text()) == [["vN", "UC-Ana"], ["vN", "UC-Ben"],
                                                                         ["vB", "UC-Cy"]]
    assert "q1" not in held(tmp_path)  # the question is left for "any new comments"


async def test_a_no_sends_nothing_and_remembers_nobody(tmp_path):
    skill, ctx, yt, _, asked = skill_for(tmp_path, [c("g1", "GUIDE")], answers=[False])
    await say(skill, ctx, "any guide requests")
    assert await say(skill, ctx, "send those replies") == [""]
    assert asked and yt.posted == [] and not (tmp_path / "guide-replied.json").exists()


async def test_no_guide_requests(tmp_path):
    skill, ctx, yt, claude, _ = skill_for(tmp_path, [c("q1", "Nice one")])
    assert await say(skill, ctx, "any guide requests") == [SAID_CHECKING, SAID_NO_GUIDES]
    assert claude.calls == [] and yt.calls == ["list_new"]


async def test_youtube_trouble_is_said_and_nothing_changes(tmp_path):
    skill, ctx, yt, _, _ = skill_for(tmp_path, [])
    yt.error = YouTubeUnreachable("down")
    lines = await say(skill, ctx, "any guide requests")
    assert lines[-1].startswith("I couldn't reach YouTube") and skill.batch is None


@pytest.mark.parametrize("revo", [("", True), (URL_NOVA, False)])
async def test_a_channel_with_no_link_or_the_funnel_off_holds_the_comment_with_no_draft(tmp_path, revo):
    skill, ctx, yt, _, _ = skill_for(tmp_path, [c("g1", "GUIDE", "vR"), c("g2", "GUIDE", "unknown-video")],
                                     revo=revo)
    assert (await say(skill, ctx, "any guide requests"))[-1] == SAID_NO_GUIDES
    assert held(tmp_path) == {"g1", "g2"} and skill.batch is None


async def test_one_guide_reply_per_viewer_per_video(tmp_path):
    comments = [c("g1", "GUIDE", "vN", "Ana"), c("g2", "guide pls!", "vN", "Ana"), c("g3", "GUIDE", "vB", "Ana")]
    skill, ctx, yt, _, _ = skill_for(tmp_path, comments, answers=[True])
    lines = await say(skill, ctx, "any guide requests")
    assert lines[-1].startswith("2 guide requests: 1 on Nova, 1 on Byte.")  # "guide pls!" is no request at all
    await say(skill, ctx, "send those replies")
    assert [p[0] for p in yt.posted] == ["g1", "g3"]
    # a later GUIDE from Ana on the same Nova video is skipped and held; another viewer still gets one
    yt.comments = [c("g4", "GUIDE", "vN", "Ana"), c("g5", "GUIDE", "vN", "Bo")]
    assert (await say(skill, ctx, "any guide requests"))[-1].startswith("1 guide request: 1 on Nova.")
    assert "g4" in held(tmp_path)


async def test_two_guide_comments_from_one_viewer_in_one_batch_get_one_draft(tmp_path):
    skill, ctx, _, _, _ = skill_for(tmp_path, [c("g1", "GUIDE", "vN", "Ana"), c("g2", "GUIDE!!", "vN", "Ana")])
    assert (await say(skill, ctx, "any guide requests"))[-1].startswith("1 guide request: 1 on Nova.")
    assert [d.parent_id for d in skill.batch.drafts] == ["g1"] and held(tmp_path) == {"g2"}


async def test_any_new_comments_drafts_guides_without_claude_and_never_reads_the_link(tmp_path):
    comments = [c("q1", "How do I start?", "vN", "Dee"), c("g1", "GUIDE", "vB", "Ana"), c("g2", "GUIDE", "vR", "Bo")]
    items = [{"id": "q1", "category": "question", "reply": "Start with the first step in the video."}]
    skill, ctx, yt, claude, _ = skill_for(tmp_path, comments, items, answers=[True])
    lines = await say(skill, ctx, "any new comments")
    assert lines[1] == "Three new comments: one question and two guide requests."
    assert "guide request with no reply" in lines[2]  # Revo has no link
    assert "Reply two, to Ana: the Byte guide link." in lines
    assert not any("http" in line for line in lines)
    sent = claude.calls[0]["messages"][0]["content"]
    assert "q1" in sent and "g1" not in sent and "g2" not in sent  # GUIDE comments never go to Claude
    assert held(tmp_path) == {"g2"}
    assert await say(skill, ctx, "send those replies") == ["Done. Two replies posted."]
    assert yt.posted[1] == ("g1", f"Here you go: {URL_BYTE} Enjoy!")


async def test_all_guide_comments_make_no_claude_call(tmp_path):
    skill, ctx, _, claude, _ = skill_for(tmp_path, [c("g1", "GUIDE", "vN")])
    lines = await say(skill, ctx, "any new comments")
    assert lines[1] == "One new comment: one guide request." and claude.calls == []


async def test_unheard_guide_drafts_from_a_full_check_are_not_sent(tmp_path):
    comments = [c(f"q{n}", f"Question {n}?", "vN", f"P{n}") for n in range(5)] + [c("g1", "GUIDE", "vN")]
    items = [{"id": f"q{n}", "category": "question", "reply": "Good question, thanks!"} for n in range(5)]
    skill, ctx, yt, _, _ = skill_for(tmp_path, comments, items, answers=[True])
    await say(skill, ctx, "any new comments")
    assert skill.batch.drafts[-1].guide == "nova" and not skill.batch.drafts[-1].read
    await say(skill, ctx, "send those replies")
    assert "g1" not in [p[0] for p in yt.posted]


async def test_a_failed_guide_post_is_not_remembered(tmp_path):
    skill, ctx, yt, _, _ = skill_for(tmp_path, [c("g1", "GUIDE")], answers=[True])
    yt.fail_ids = {"g1"}
    await say(skill, ctx, "any guide requests")
    await say(skill, ctx, "send those replies")
    assert yt.posted == [] and not (tmp_path / "guide-replied.json").exists()


async def test_no_guide_requests_leaves_the_earlier_batch_as_it_was(tmp_path):
    items = [{"id": "q1", "category": "question", "reply": "Good question, thanks!"}]
    skill, ctx, yt, _, _ = skill_for(tmp_path, [c("q1", "Question?")], items)
    await say(skill, ctx, "any new comments")
    batch = skill.batch
    yt.comments = []
    assert (await say(skill, ctx, "any guide requests"))[-1] == SAID_NO_GUIDES
    assert skill.batch is batch and [d.parent_id for d in batch.drafts] == ["q1"]


async def test_send_before_anything_was_heard_still_refuses(tmp_path):
    skill, ctx, yt, _, asked = skill_for(tmp_path, [c("g1", "GUIDE")])
    await say(skill, ctx, "any guide requests")
    skill.batch.drafts[0].read = False
    assert await say(skill, ctx, "send those replies") == [SAID_NOT_HEARD] and asked == [] and yt.posted == []


def test_the_send_tool_is_still_never_offered_to_claude():
    found = find_skill(load_skills(SkillContext()), "any guide requests")
    assert found is not None and found[0].tools() == []


# ---- the guide switch and the link question ----

def switch_skill(tmp_path, **guides):
    return GuideFunnelSkill(setup_root(tmp_path, **guides))


async def ask(skill, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(SkillContext(), request)


async def test_turn_the_guide_comment_off_and_on_survives_a_restart(tmp_path):
    skill = switch_skill(tmp_path)
    said = await ask(skill, "turn the guide comment off for Byte")
    assert said == "Done, sir. Byte's pinned comment leaves the guide out from the next Short."
    assert slots.load(skill.root).guide("byte") == slots.Guide(URL_BYTE, False)
    restarted = GuideFunnelSkill(skill.root)  # a new skill reads the file again
    assert await ask(restarted, "turn the guide comment off for bite") == "Byte's guide comment is already off, sir."
    said = await ask(restarted, "turn Byte's guide comment on")
    assert said == "Done, sir. Byte's pinned comment offers the guide from the next Short."
    assert slots.load(skill.root).guide("byte").link == URL_BYTE


async def test_turning_on_a_channel_with_no_link_says_so(tmp_path):
    skill = switch_skill(tmp_path, byte=("", False))
    said = await ask(skill, "turn the guide comment on for Byte")
    assert said == "Byte has no guide link yet, sir. Add it in the Shorts settings."
    assert slots.load(skill.root).guide("byte") == slots.Guide("", True)
    assert await ask(skill, "turn the guide on for byte") == said  # already on, still no link


async def test_a_failed_save_keeps_the_old_state(tmp_path, monkeypatch):
    skill = switch_skill(tmp_path)

    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(slots, "save", broken)
    assert await ask(skill, "turn the guide comment off for Nova") == \
        "I couldn't save that, sir. Nova's guide comment stays on."


async def test_unknown_channel(tmp_path):
    skill = switch_skill(tmp_path)
    assert await ask(skill, "turn the guide comment off for Zed") == "I run Nova, Byte and Revo."
    assert await ask(skill, "what's Zed's guide link?") == "I run Nova, Byte and Revo."


@pytest.mark.parametrize("guides, want", [
    ({}, "Nova's guide is set."),
    ({"nova": ("", True)}, "Nova's guide is not set. Add the link in the Shorts settings."),
    ({"nova": (URL_NOVA, False)}, "Nova's guide is set, but its guide comment is off.")])
async def test_whats_the_guide_link_never_reads_the_url(tmp_path, guides, want):
    skill = switch_skill(tmp_path, **guides)
    said = await ask(skill, "what's Nova's guide link?")
    assert said == want and "http" not in said and "gumroad" not in said


def test_the_guide_phrases_find_these_skills_only():
    skills = load_skills(SkillContext())
    for text, name in [("turn the guide comment off for Byte", "guide_funnel"),
                       ("ARVEX, turn the guide comment on for Nova please", "guide_funnel"),
                       ("what's Nova's guide link?", "guide_funnel"), ("is Revo's guide link set", "guide_funnel"),
                       ("any guide requests?", "youtube_comments"),
                       ("do I have any guide requests", "youtube_comments")]:
        found = find_skill(skills, text)
        assert found is not None and found[0].name == name, text
    assert GuideFunnelSkill().match("turn the lights off") is None
    assert GuideFunnelSkill().match("write a guide for Nova") is None
    assert GuideFunnelSkill().match("what's the guide?") is None  # an ordinary question stays with Claude
