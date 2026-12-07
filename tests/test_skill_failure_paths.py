"""The YouTube skills when YouTube is down, slow or empty (#1401). The real Google client runs against a fake `get`,
so the same error mapping as on the PC is used. No network, no Google account, no API key."""

import asyncio
import re
import time
from datetime import date, timedelta

import pytest

from arvex.skills import SKILL_FAILED, SKILL_TIMEOUT, run_skill
from arvex.skills import channels_roundup as cr
from arvex.skills import youtube_ideas as yt
from arvex.skills import youtube_stats as ys
from arvex.skills.channels_roundup import ChannelsRoundupSkill
from arvex.skills.youtube_ideas import YoutubeIdeasSkill
from arvex.skills.youtube_stats import YouTubeStatsSkill
from arvex.vault.types import SecretStr
from arvex.youtube import week
from arvex.youtube.analytics import GoogleAnalyticsClient, Insights, SnapshotCache, build_snapshot, recent_shorts
from arvex.youtube.week import Needs

from .test_skill_youtube_ideas import CTX, FIVE, FakeBrain
from .test_skill_youtube_stats import FakeClient

TODAY = date(2026, 11, 4)
NOVA_ID = "UC" + "n" * 22
BYTE_ID = "UC" + "b" * 22
TOKEN = "ya29.SECRET-TOKEN"
LEAKY = f"https://youtubeanalytics.googleapis.com/v2/reports?ids=channel==MINE&access_token={TOKEN}"
MODES = ("down", "error", "slow", "empty")  # down: no connection; error: YouTube answers 503; slow: never answers
REAL_FETCH_TIMEOUT, REAL_SOURCES_TIMEOUT = ys.FETCH_TIMEOUT, yt.SOURCES_TIMEOUT  # read before any test patches them


@pytest.fixture(autouse=True)
def fixed_world(monkeypatch):
    monkeypatch.setattr(ys, "today", lambda: TODAY)
    monkeypatch.setattr(ys, "FETCH_TIMEOUT", 0.05)
    monkeypatch.setattr(yt, "SOURCES_TIMEOUT", 0.05)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_NOVA", NOVA_ID)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_REVO", raising=False)
    monkeypatch.setattr(week, "needs_you", lambda root, monday: {})


async def token() -> SecretStr:
    return SecretStr(TOKEN)


def client(mode: str) -> GoogleAnalyticsClient:
    async def get(url, params, tok):
        if mode == "down":
            raise ConnectionError(f"connection refused by {LEAKY}")
        if mode == "error":
            return 503, {"error": {"message": f"backend error for {TOKEN}"}}
        if mode == "slow":
            await asyncio.Event().wait()
        return 200, {}

    return GoogleAnalyticsClient(token, get=get)


def stats_skill(mode, tmp_path) -> YouTubeStatsSkill:
    skill = YouTubeStatsSkill()
    skill.client, skill.cache = client(mode), SnapshotCache()
    skill.report_folder, skill.insights_file = tmp_path / "report", tmp_path / "data" / "insights.json"
    return skill


def roundup_skill(mode, tmp_path) -> ChannelsRoundupSkill:
    skill = ChannelsRoundupSkill()
    skill.client, skill.cache, skill.shorts_root = client(mode), SnapshotCache(), tmp_path / "shorts"
    return skill


def ideas_skill(mode, tmp_path) -> YoutubeIdeasSkill:
    google, cache = client(mode), SnapshotCache()
    return YoutubeIdeasSkill(sources=[], generate=FakeBrain(FIVE), path=tmp_path / "youtube" / "ideas.json",
                             stats=lambda: recent_shorts(google, cache, tmp_path / "insights.json", TODAY))


SKILLS = {
    "youtube_stats": (stats_skill, "how's the channel doing"),
    "channels_roundup": (roundup_skill, "how are my channels doing"),
    "youtube_ideas": (ideas_skill, "give me short ideas"),
}
EXPECTED = {  # what each skill says, by mode; "slow" and "down" sound the same on purpose (design note on #1401)
    "youtube_stats": {"down": ys.SAID_UNREACHABLE, "slow": ys.SAID_UNREACHABLE, "empty": ys.SAID_NO_DATA},
    "channels_roundup": {"down": ys.SAID_UNREACHABLE, "slow": ys.SAID_UNREACHABLE,
                         "empty": f"{cr.SAID_NO_NUMBERS} {cr.SAID_NOTHING_NEEDS_YOU}"},
    "youtube_ideas": {"down": yt.SAID_STATS_SKIPPED, "slow": yt.SAID_STATS_SKIPPED, "empty": yt.SAID_STATS_EMPTY},
}


async def ask(skill, text: str) -> list[str]:
    request = skill.match(text)
    assert request is not None, text
    try:
        return [p async for p in run_skill(skill, CTX, request)]
    finally:
        for task in list(getattr(skill, "_background", ())):  # a stats fetch that never answers
            task.cancel()


def assert_safe(pieces: list[str]) -> None:
    """Something is said, never the generic failure, and nothing from the failure itself reaches the speaker."""
    assert pieces and all(p.strip() for p in pieces)
    said = " ".join(pieces)
    assert SKILL_FAILED not in said
    for leak in (TOKEN, "ya29", "http", "www.", "?", "refused", "backend error", "Error", "ConnectionError"):
        assert leak not in said, leak


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", SKILLS)
async def test_each_skill_answers_for_itself(name, mode, tmp_path):
    make, text = SKILLS[name]
    started = time.monotonic()
    pieces = await ask(make(mode, tmp_path), text)
    assert time.monotonic() - started < 5  # its own short timeout, never the 30 s SKILL_TIMEOUT
    assert_safe(pieces)
    line = EXPECTED[name]["down" if mode == "error" else mode]
    said = " ".join(pieces)
    if name == "youtube_ideas":
        assert pieces[0] in yt.FILLERS  # heard at once, so a slow YouTube is never silence
        assert said.count(line) == 1 and "Five ideas." in said  # the ideas still come without the numbers
    else:
        assert said == line
    assert "YouTube" in line and len(line.split()) <= 15 and "\n" not in line


def test_the_real_timeouts_answer_within_ten_seconds():
    assert REAL_FETCH_TIMEOUT < 10 and REAL_SOURCES_TIMEOUT < 10
    assert max(REAL_FETCH_TIMEOUT, REAL_SOURCES_TIMEOUT) < SKILL_TIMEOUT


# ---- empty: nothing to report, and no number from a missing field ----

@pytest.mark.parametrize("text, line", [
    ("how's the channel doing", ys.SAID_NO_DATA), ("which short did best", ys.SAID_NO_DATA),
    ("make the youtube report", ys.SAID_NO_DATA_REPORT),
])
async def test_empty_stats_quote_no_numbers_and_write_no_report(text, line, tmp_path):
    skill = stats_skill("empty", tmp_path)
    said = " ".join(await ask(skill, text))
    assert said == line and not re.search(r"\d", said)
    assert not skill.report_folder.exists()


async def test_a_real_channel_with_real_zeros_still_gets_its_numbers(tmp_path):
    skill = stats_skill("empty", tmp_path)
    await skill.cache.get(skill.client, TODAY)  # fill the cache, then make it a real, quiet channel
    skill.cache._snap = build_snapshot([], [], 0, TODAY, fetched_at=skill.cache._snap.fetched_at, channel_id=NOVA_ID)
    said = " ".join(await ask(skill, "youtube stats"))
    assert said.startswith("In the last 7 days you had 0 views") and "0 of 1,000 subscribers" in said
    rs = roundup_skill("empty", tmp_path)
    rs.cache = skill.cache
    assert " ".join(await ask(rs, "how is nova doing")).startswith("Nova: 0 views")


async def test_empty_roundup_still_gives_what_waits_on_you(tmp_path, monkeypatch):
    monkeypatch.setattr(week, "needs_you", lambda root, monday: {"nova": Needs(1, 0)})
    said = " ".join(await ask(roundup_skill("empty", tmp_path), "channel round-up"))
    assert said == f"{cr.SAID_NO_NUMBERS} Nova: 1 Short waits for your OK."
    assert "not connected" not in said and cr.SAID_NOTHING_NEEDS_YOU not in said


async def test_empty_roundup_for_one_channel(tmp_path):
    said = " ".join(await ask(roundup_skill("empty", tmp_path), "how is byte doing"))
    assert said == f"{cr.SAID_NO_NUMBERS} {cr.SAID_NOTHING_NEEDS_YOU}"


@pytest.mark.parametrize("text", ["give me short ideas", "what should Byte make next"])
async def test_empty_stats_for_ideas_say_so_not_couldnt_get_or_not_connected(text, tmp_path):
    brain = FakeBrain(FIVE)
    skill = ideas_skill("empty", tmp_path)
    skill.generate = brain
    said = " ".join(await ask(skill, text))
    assert said.count(yt.SAID_STATS_EMPTY) == 1
    assert yt.SAID_STATS_SKIPPED not in said and "isn't connected" not in said
    assert "[stats]" not in brain.calls[0][1] and "Did poorly" not in brain.calls[0][1]


async def test_fresh_insights_for_the_right_channel_with_no_shorts_say_empty(tmp_path, monkeypatch):
    async def fetch():
        return Insights(TODAY - timedelta(days=1), BYTE_ID, [], [])

    skill = YoutubeIdeasSkill(sources=[], generate=FakeBrain(FIVE), path=tmp_path / "ideas.json", stats=fetch)
    said = " ".join(await ask(skill, "what should Byte make next"))
    assert yt.SAID_STATS_EMPTY in said and "Five ideas for Byte." in said


# ---- down: what is known locally still comes through ----

@pytest.mark.parametrize("mode", ["down", "slow"])
async def test_roundup_down_still_gives_what_waits_on_you(mode, tmp_path, monkeypatch):
    monkeypatch.setattr(week, "needs_you", lambda root, monday: {"nova": Needs(1, 0)})
    said = " ".join(await ask(roundup_skill(mode, tmp_path), "how are my channels doing"))
    assert said == f"{ys.SAID_UNREACHABLE} Nova: 1 Short waits for your OK."


@pytest.mark.parametrize("mode", ["down", "slow"])
async def test_stats_down_says_the_same_for_every_command_and_writes_nothing(mode, tmp_path):
    skill = stats_skill(mode, tmp_path)
    for text in ("which short did best", "make the youtube report"):
        assert await ask(skill, text) == [ys.SAID_UNREACHABLE]
    assert not skill.report_folder.exists()


# ---- slow but working: the fetch carries on, so the next ask gets the numbers ----

class LateClient(FakeClient):
    """Nova's real numbers, but only after the (patched) fetch timeout has given up."""

    async def fetch_per_video(self, start, end):
        await asyncio.sleep(0.2)
        return await super().fetch_per_video(start, end)

    async def signed_in(self):
        return NOVA_ID, self.subs


@pytest.mark.parametrize("make, text, heard", [
    (stats_skill, "how's the channel doing", "In the last 7 days you had"),
    (roundup_skill, "how is nova doing", "Nova: "),
])
async def test_a_slow_fetch_still_fills_the_cache_for_the_next_ask(make, text, heard, tmp_path):
    skill = make("slow", tmp_path)
    skill.client = LateClient()
    request = skill.match(text)
    assert await skill.run(CTX, request) == ys.SAID_UNREACHABLE
    await asyncio.gather(*skill._background)  # the fetch carried on instead of being cancelled
    said = await skill.run(CTX, request)
    assert said.startswith(heard) and ys.SAID_UNREACHABLE not in said
    assert skill.client.calls == 1  # the second ask read the cache
