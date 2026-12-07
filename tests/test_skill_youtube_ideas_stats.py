"""Ideas based on what worked (#1118): fake stats, fake brain. No network, microphone or API key."""

import asyncio
import json
from datetime import date

import pytest

from arvex.skills import youtube_ideas as yt
from arvex.skills.youtube_ideas import YoutubeIdeasSkill
from arvex.youtube.analytics import Insights, ShortStats, YouTubeNotConnected, YouTubeUnreachable

from .test_skill_youtube_ideas import CTX, FIVE, FakeBrain, saved, say

BYTE_ID = "UC" + "b" * 22
NOVA_ID = "UC" + "n" * 22


def insights(channel_id=BYTE_ID):
    best = [ShortStats("vid-best-1", "How ARVEX reads your inbox #ai", 48213, 21.5, 82.0),
            ShortStats("vid-best-2", "Voice tricks nobody uses", 9120, 18.0, 71.0)]
    worst = [ShortStats("vid-worst-1", "Another boring update", 12, 3.0, 9.0)]
    return Insights(date(2026, 11, 5), channel_id, best, worst)


def stats_skill(tmp_path, brain, fetch, monkeypatch):
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_NOVA", raising=False)
    return YoutubeIdeasSkill(sources=[], generate=brain, path=tmp_path / "youtube" / "ideas.json", stats=fetch)


def stats_reply(*sources):
    names = "Alpha Beta Gamma Delta Epsilon".split()
    return json.dumps([{"title": f"Idea {n}", "hook": "A hook.", "source": s}
                       for n, s in zip(names, sources, strict=False)])


async def good():
    return insights()


@pytest.mark.parametrize("text, want", [
    ("what should I make next", ("suggest", None)), ("what should we make next?", ("suggest", None)),
    ("ARVEX, what should Byte make next", ("suggest", "byte")), ("what should Nova make next", ("suggest", "nova")),
    ("what should bite make next", ("suggest", "byte")), ("what should Revo make next", ("suggest", "revo")),
    ("what should I make next for Byte", ("suggest", "byte")), ("next video ideas", ("suggest", None)),
    ("next Short ideas", ("suggest", None)),
])
def test_next_phrases(text, want):
    assert YoutubeIdeasSkill().match(text) == want


@pytest.mark.parametrize("text", [
    "what should I make for dinner", "what should I make", "what should I watch next", "what should I do next",
    "what should mum make next", "what should Bolt make next", "what should I make next for Bolt",
    "what should Byte make next for Nova", "play the next video", "what did Byte make last week",
])
def test_next_near_misses_do_not_match(text):
    assert YoutubeIdeasSkill().match(text) is None


async def test_prompt_has_titles_only_and_stats_ideas_are_sourced(tmp_path, monkeypatch):
    brain = FakeBrain(stats_reply("stats", "stats", "brain", "brain", "brain"))
    out = await say(stats_skill(tmp_path, brain, good, monkeypatch), "what should Byte make next")
    system, user = brain.calls[0]
    assert "[stats] How ARVEX reads your inbox" in user and "[stats] Another" not in user
    block = user[user.index("Did poorly:"):]
    assert block.startswith("Did poorly:\n<untrusted_content") and "Another boring update" in block
    for leak in ("48213", "48,213", "82", "71", "vid-best", "vid-worst", "UC", "#ai", "2026"):
        assert leak not in user, leak
    assert "cyber owl" in system
    assert [i["source"] for i in saved(tmp_path)["ideas"]][:2] == ["stats", "stats"]
    assert "Five ideas for Byte. Two build on what did well this week. One." in out
    assert yt.SAID_STATS_SKIPPED not in out and "isn't connected" not in out


async def test_all_ideas_from_stats_says_all(tmp_path, monkeypatch):
    brain = FakeBrain(stats_reply(*["stats"] * 5))
    out = await say(stats_skill(tmp_path, brain, good, monkeypatch), "give me short ideas")
    assert "All of them build on what did well this week." in out


async def test_no_stats_idea_means_no_claim(tmp_path, monkeypatch):
    brain = FakeBrain(stats_reply(*["brain"] * 5))
    out = await say(stats_skill(tmp_path, brain, good, monkeypatch), "give me short ideas")
    assert "did well" not in out and "Five ideas." in out


async def test_poor_titles_are_never_a_source(tmp_path, monkeypatch):
    brain = FakeBrain(stats_reply(*["Another boring update"] * 5))
    await say(stats_skill(tmp_path, brain, good, monkeypatch), "give me short ideas")
    assert {i["source"] for i in saved(tmp_path)["ideas"]} == {"brain"}


async def test_a_short_with_no_views_did_not_do_well(tmp_path, monkeypatch):
    async def fetch():
        return Insights(date(2026, 11, 5), BYTE_ID, [ShortStats("v", "Nobody saw this", 0, 0.0, 0.0)], [])

    brain = FakeBrain(FIVE)
    await say(stats_skill(tmp_path, brain, fetch, monkeypatch), "give me short ideas")
    assert "Nobody saw this" not in brain.calls[0][1]


async def test_other_channel_says_so_and_still_gives_ideas(tmp_path, monkeypatch):
    brain = FakeBrain(FIVE)
    out = await say(stats_skill(tmp_path, brain, good, monkeypatch), "what should Nova make next")
    assert "Nova isn't connected yet, so these ideas aren't based on its numbers. Five ideas for Nova." in out
    assert "Five ideas for Nova." in out and yt.SAID_STATS_SKIPPED not in out
    assert "How ARVEX reads" not in brain.calls[0][1] and "Did poorly" not in brain.calls[0][1]


async def test_named_channel_with_a_different_signed_in_channel(tmp_path, monkeypatch):
    async def fetch():
        return insights(NOVA_ID)

    brain = FakeBrain(FIVE)
    out = await say(stats_skill(tmp_path, brain, fetch, monkeypatch), "what should Byte make next")
    assert "Byte isn't connected yet" in out and "Did poorly" not in brain.calls[0][1]


@pytest.mark.parametrize("error", [YouTubeNotConnected("x"), YouTubeUnreachable("x"), RuntimeError("boom")])
async def test_stats_failure_still_gives_ideas_with_one_line(tmp_path, monkeypatch, error):
    async def fetch():
        raise error

    brain = FakeBrain(FIVE)
    out = await say(stats_skill(tmp_path, brain, fetch, monkeypatch), "give me short ideas")
    assert out.count(yt.SAID_STATS_SKIPPED) == 1 and "Five ideas." in out
    assert "Did poorly" not in brain.calls[0][1]


async def test_slow_stats_time_out_and_finish_in_the_background(tmp_path, monkeypatch):
    done = asyncio.Event()

    async def fetch():
        await asyncio.sleep(0.2)
        done.set()
        return insights()

    monkeypatch.setattr(yt, "SOURCES_TIMEOUT", 0.05)
    out = await say(stats_skill(tmp_path, FakeBrain(FIVE), fetch, monkeypatch), "give me short ideas")
    assert yt.SAID_STATS_SKIPPED in out and not done.is_set()
    await asyncio.wait_for(done.wait(), 2)


async def test_old_insights_without_a_channel_are_not_used(tmp_path, monkeypatch):
    async def fetch():
        return insights("")

    brain = FakeBrain(FIVE)
    out = await say(stats_skill(tmp_path, brain, fetch, monkeypatch), "give me short ideas")
    assert yt.SAID_STATS_SKIPPED in out and "[stats]" not in brain.calls[0][1]


async def test_claude_down_gets_no_stats_line(tmp_path, monkeypatch):
    brain = FakeBrain(RuntimeError("x"))
    out = await say(stats_skill(tmp_path, brain, good, monkeypatch), "next video ideas")
    assert out.endswith(yt.UNAVAILABLE) and "numbers" not in out


def test_stats_flag(monkeypatch):
    monkeypatch.setenv("ARVEX_YT_IDEAS_STATS", "0")
    skill = YoutubeIdeasSkill()
    assert skill.setup(CTX) and skill.stats is None
    monkeypatch.delenv("ARVEX_YT_IDEAS_STATS")
    skill = YoutubeIdeasSkill()
    assert skill.setup(CTX) and skill.stats is not None
