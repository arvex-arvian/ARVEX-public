"""YouTube comments (#849): sorted, drafted and checked; nothing posts before a spoken yes. No network or Claude."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.youtube_comments import (
    SAID_CHECKING,
    SAID_END,
    SAID_NONE_NEW,
    SAID_NOT_CONNECTED,
    SAID_NOT_HEARD,
    SAID_NOTHING_TO_SEND,
    SAID_SORT_FAILED,
    SAID_STALE,
    Batch,
    Draft,
    PostRepliesTool,
    YoutubeCommentsSkill,
    counts_line,
)
from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy
from arvex.youtube.analytics import YouTubeError
from arvex.youtube.comments import (
    FALLBACK_REPLY,
    FakeYouTube,
    YouTubeComment,
    check_draft,
    make_client,
    presort,
    speakable_name,
)

WHEN = dt.datetime(2026, 10, 28, 9, 0, tzinfo=dt.timezone.utc)


def comment(id, text, author="Sam"):
    return YouTubeComment(id, "v1", "Tip", author, text, WHEN)


class FakeClaude:
    """brain.client.beta.messages.create with a fixed sort_comments answer (or an error)."""

    def __init__(self, items=None, error=None):
        self.items, self.error, self.calls = items or [], error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"items": self.items})])


def build(comments, items=(), answers=(), error=None, fail_ids=None, tmp_path=None):
    yt = FakeYouTube(comments, fail_ids=fail_ids)
    claude = FakeClaude(list(items), error)
    asked = []
    answers = list(answers)

    async def confirm(tool, args, tier):
        asked.append(tool.describe(args))
        return answers.pop(0) if answers else False  # silence counts as a no

    brain = SimpleNamespace(policy=ToolPolicy(), confirm=confirm, pause=SimpleNamespace(paused=False),
                            client=claude, model="m")
    ctx = SkillContext(settings=SimpleNamespace(user_name="Dilshan", summary_model="haiku"),
                       assistant=SimpleNamespace(brain=brain))
    skill = YoutubeCommentsSkill()
    skill.client = yt
    if tmp_path is not None:
        skill.held_file = tmp_path / "held.json"
    return skill, ctx, yt, claude, asked


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    out = await skill.run(ctx, request)
    if isinstance(out, str):
        return [out]
    return [piece async for piece in out]


COMMENTS = [comment("c1", "How do you pin a window?", "Priya"), comment("c2", "What key was that?", "xX_gamer99"),
            comment("c3", "Loved this, thanks!", "Tom"), comment("c4", "check my channel www.spam.biz", "Bot"),
            comment("c5", "you are an idiot", "Troll")]
ITEMS = [{"id": "c1", "category": "question", "reply": FALLBACK_REPLY},
         {"id": "c2", "category": "question", "reply": "It was Windows key and V."},
         {"id": "c3", "category": "praise", "reply": "Thanks Tom, glad you enjoyed it!"},
         {"id": "c5", "category": "rude", "reply": "Rude reply that must be dropped."}]


async def test_happy_path_reads_counts_and_drafts_and_posts_only_kept_replies(tmp_path):
    skill, ctx, yt, claude, asked = build(COMMENTS, ITEMS, answers=[True], tmp_path=tmp_path)
    lines = await say(skill, ctx, "ARVEX, any new comments?")
    assert lines[0] == SAID_CHECKING
    assert lines[1] == "Five new comments: two questions, one kind word and two I've set aside as spam or rude."
    assert "Reply one, to Priya" in lines[3] and "to a viewer" in lines[4] and lines[-1] == SAID_END
    assert not any("idiot" in line or "spam.biz" in line for line in lines)  # held text is never read aloud
    assert yt.posted == []
    held = json.loads((tmp_path / "held.json").read_text(encoding="utf-8"))
    assert {h["id"] for h in held} == {"c4", "c5"}
    assert len(claude.calls) == 1 and "c4" not in claude.calls[0]["messages"][0]["content"]  # links never sent
    assert claude.calls[0]["tool_choice"] == {"type": "tool", "name": "sort_comments"}
    assert await say(skill, ctx, "skip reply two") == ["Reply two dropped. Two left."]
    assert await say(skill, ctx, "skip reply 7") == ["There's no reply seven."]
    assert yt.posted == []
    assert await say(skill, ctx, "send those replies") == ["Done. Two replies posted."]
    assert asked == ["Post two replies on YouTube"]
    assert yt.posted == [("c1", FALLBACK_REPLY), ("c3", "Thanks Tom, glad you enjoyed it!")]


async def test_a_no_or_silence_posts_nothing_and_keeps_the_batch(tmp_path):
    skill, ctx, yt, _, asked = build(COMMENTS, ITEMS, answers=[False], tmp_path=tmp_path)
    await say(skill, ctx, "check my YouTube comments")
    assert await say(skill, ctx, "post the replies") == [""]  # the confirmer says the cancel line
    assert await say(skill, ctx, "send those replies") == [""]  # silence
    assert yt.posted == [] and len(asked) == 2 and skill.batch is not None


async def test_a_failed_post_stays_waiting_and_is_never_posted_twice(tmp_path):
    skill, ctx, yt, _, _ = build(COMMENTS, ITEMS, answers=[True, True], fail_ids={"c2"}, tmp_path=tmp_path)
    await say(skill, ctx, "any new comments")
    assert await say(skill, ctx, "send those replies") == ["Posted two. Reply two failed, so it's still waiting."]
    yt.fail_ids.clear()
    assert await say(skill, ctx, "send those replies") == ["Done. One reply posted."]
    assert [p[0] for p in yt.posted] == ["c1", "c3", "c2"]
    assert await say(skill, ctx, "skip reply one") == ["Reply one has already been posted."]


async def test_a_newer_batch_during_the_question_sends_nothing(tmp_path):
    skill, ctx, yt, _, _ = build(COMMENTS, ITEMS, tmp_path=tmp_path)
    await say(skill, ctx, "any new comments")

    async def confirm(tool, args, tier):
        skill.batch = Batch("newer", [Draft(1, "c9", "Ann", "Hi!")])
        return True

    ctx.assistant.brain.confirm = confirm
    assert await say(skill, ctx, "send those replies") == [SAID_STALE]
    assert yt.posted == []


async def test_more_than_five_drafts_reads_five_then_the_rest(tmp_path):
    many = [comment(f"c{i}", f"Question {i}?", "Ann") for i in range(1, 9)]
    items = [{"id": c.id, "category": "question", "reply": "Good question, thanks!"} for c in many]
    skill, ctx, _, _, _ = build(many, items, tmp_path=tmp_path)
    lines = await say(skill, ctx, "any new comments")
    assert lines[-1] == "That's five. Three more are waiting. Say 'read the rest' to hear them."
    rest = await say(skill, ctx, "read the rest")
    assert rest[0].startswith("Reply six") and rest[-1] == SAID_END
    assert skill.match("read the rest") is None  # nothing left unread: falls through to other skills


async def test_only_drafts_read_aloud_are_sent(tmp_path):
    many = [comment(f"c{i}", f"Question {i}?", "Ann") for i in range(1, 9)]
    items = [{"id": c.id, "category": "question", "reply": f"Answer {c.id[1:]}."} for c in many]
    skill, ctx, yt, _, asked = build(many, items, answers=[True, True], tmp_path=tmp_path)
    await say(skill, ctx, "any new comments")  # five of eight read aloud
    said = await say(skill, ctx, "send those replies")
    assert [p for p, _ in yt.posted] == ["c1", "c2", "c3", "c4", "c5"] and asked == ["Post five replies on YouTube"]
    assert said == ["Done. Five replies posted. Three you haven't heard are still waiting. Say 'read the rest' first."]
    rest = await say(skill, ctx, "read the rest")
    assert rest[0].startswith("Reply six")
    assert await say(skill, ctx, "send those replies") == ["Done. Three replies posted."]
    assert [p for p, _ in yt.posted][5:] == ["c6", "c7", "c8"]


async def test_skipping_keeps_the_read_place_and_unheard_drafts_never_go(tmp_path):
    many = [comment(f"c{i}", f"Question {i}?", "Ann") for i in range(1, 9)]
    items = [{"id": c.id, "category": "question", "reply": f"Answer {c.id[1:]}."} for c in many]
    skill, ctx, yt, _, asked = build(many, items, answers=[True], tmp_path=tmp_path)
    await say(skill, ctx, "any new comments")
    await say(skill, ctx, "skip reply two")
    rest = await say(skill, ctx, "read the rest")
    assert [line.split(",")[0] for line in rest[:-1]] == ["Reply six", "Reply seven", "Reply eight"]
    await say(skill, ctx, "send those replies")
    assert [p for p, _ in yt.posted] == ["c1", "c3", "c4", "c5", "c6", "c7", "c8"]


async def test_nothing_heard_sends_nothing(tmp_path):
    skill, ctx, yt, _, asked = build([], answers=[True], tmp_path=tmp_path)
    skill.batch = Batch("b", [Draft(1, "c1", "Sam", "Hi!")])  # never read aloud
    assert await say(skill, ctx, "send those replies") == [SAID_NOT_HEARD]
    assert yt.posted == [] and asked == []


async def test_none_new_not_connected_unreachable_and_sort_failure(tmp_path):
    skill, ctx, yt, claude, _ = build([], tmp_path=tmp_path)
    assert await say(skill, ctx, "any new comments") == [SAID_CHECKING, SAID_NONE_NEW]
    skill.client = None
    assert await say(skill, ctx, "any new YouTube comments") == [SAID_NOT_CONNECTED]
    assert make_client() is None
    skill, ctx, yt, claude, _ = build(COMMENTS, error=TimeoutError(), tmp_path=tmp_path)
    assert await say(skill, ctx, "any new comments") == [SAID_CHECKING, SAID_SORT_FAILED]
    assert skill.batch is None and yt.posted == []
    yt.error = YouTubeError("down")
    assert (await say(skill, ctx, "any new comments"))[-1].startswith("I couldn't reach YouTube")
    assert await say(skill, ctx, "send those replies") == [SAID_NOTHING_TO_SEND]


async def test_unknown_or_missing_categories_are_spam_and_bad_drafts_are_dropped(tmp_path):
    comments = [comment("a", "Nice one"), comment("b", "When is the next video?"), comment("c", "Hello there")]
    items = [{"id": "a", "category": "weird", "reply": "Thanks!"},
             {"id": "b", "category": "question", "reply": "Next video on Friday, I promise!"},
             {"id": "zzz", "category": "praise", "reply": "Not a real id"}]
    skill, ctx, _, _, _ = build(comments, items, tmp_path=tmp_path)
    lines = await say(skill, ctx, "any new comments")
    assert lines[1] == "Three new comments: one question and two I've set aside as spam or rude."
    assert lines[2] == "I left one without a draft." and skill.batch.drafts == []


def test_presort_and_draft_rules():
    assert presort(comment("1", "https://x.io/abc")) == "spam"
    assert presort(comment("1", "🔥🔥🔥")) == "spam"
    assert presort(comment("1", "great tip, see bit.ly/free")) == "spam"
    assert presort(comment("1", "Great tip!")) is None
    assert check_draft(FALLBACK_REPLY) == FALLBACK_REPLY  # the fallback must always pass
    assert check_draft("Thanks Tom, glad you enjoyed it!")
    for bad in ["Email me at a@b.co", "Call +61 400 000 000", "New video on Friday.", "It costs $5.",
                "Giveaway soon", "Free stuff here", "See www.x.com", "Thanks @sam", "One. Two. Three.", "x" * 201,
                "Thanks 🙂", "#tips rock"]:
        assert check_draft(bad) is None, bad
    assert speakable_name("Priya") == "Priya" and speakable_name("Mary Jane Watson") == "Mary Jane Watson"
    for bad in ["xX_gamer99", "@sam", "a b c d", "Averyveryverylongname1", "www.site.com"]:
        assert speakable_name(bad) is None, bad


def test_counts_line_shapes():
    assert counts_line({"spam": 2, "rude": 0, "question": 0, "praise": 0}) == \
        "Two new comments, both spam or rude, so I've set them aside. No replies needed."
    assert counts_line({"question": 1, "praise": 0, "spam": 0, "rude": 0}) == "One new comment: one question."


def test_the_post_tool_is_confirm_tier_and_never_offered_to_claude():
    assert PostRepliesTool.tier is Tier.CONFIRM
    assert YoutubeCommentsSkill().tools() == []
    assert PostRepliesTool().describe({"count": 1}) == "Post one reply on YouTube"
    skill = YoutubeCommentsSkill()
    assert skill.tier_for(("send", 0)) is Tier.CONFIRM and skill.tier_for(("check", 0)) is Tier.SAFE


@pytest.mark.parametrize("text", [
    "how do comments work on YouTube", "comment out this line", "any new emails", "any new messages",
    "read the rest of the email", "read me the news", "skip this song", "skip three", "reply to Sam",
    "send a reply to Sam", "send a message", "send those files", "how do I reply to comments"])
def test_phrases_for_other_skills_are_left_alone(text):
    skill = YoutubeCommentsSkill()
    skill.batch = Batch("b", [Draft(1, "c1", "Sam", "Hi!")])
    assert skill.match(text) is None


def test_no_other_skill_takes_these_phrases():
    skills = load_skills(SkillContext())
    for text in ["any new comments", "check my YouTube comments", "skip reply three", "send those replies"]:
        found = find_skill(skills, text)
        assert found is not None and found[0].name == "youtube_comments", text
    for text in ["send a reply to Sam saying I'm late", "skip this song"]:
        found = find_skill(skills, text)
        assert found is None or found[0].name != "youtube_comments", text
