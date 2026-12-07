"""'How are my channels doing?' (#1119), with a fake analytics client and temporary week plans.
No network, no Google account, no .env."""

import asyncio
import logging
from datetime import date, timedelta

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills import youtube_stats as ys
from arvex.skills.channels_roundup import ChannelsRoundupSkill, roundup
from arvex.skills.youtube_stats import YouTubeStatsSkill
from arvex.youtube import week
from arvex.youtube.analytics import (
    DayStats,
    ShortStats,
    YouTubeNotConnected,
    YouTubeUnreachable,
    build_snapshot,
)
from arvex.youtube.week import Needs

TODAY = date(2026, 11, 4)  # a Wednesday; its week starts Monday 2 Nov
NOVA_ID = "UC" + "n" * 22
BYTE_ID = "UC" + "b" * 22


@pytest.fixture(autouse=True)
def fixed_world(monkeypatch):
    monkeypatch.setattr(ys, "today", lambda: TODAY)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_NOVA", NOVA_ID)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_REVO", raising=False)


class FakeClient:
    def __init__(self, channel_id=NOVA_ID, title="Excel trick in 20 seconds", error: Exception | None = None):
        self.daily = [DayStats(TODAY - timedelta(days=i), 170, 100, 170 * 21 / 60, 2, 1) for i in range(1, 8)]
        self.shorts = [ShortStats("a", title, 340, 21.0), ShortStats("b", "Other", 10, 8.0)]
        self.channel_id, self.error, self.calls = channel_id, error, 0

    async def fetch_daily(self, start, end):
        self.calls += 1
        if self.error:
            raise self.error
        return self.daily

    async def fetch_per_video(self, start, end):
        return self.shorts

    async def signed_in(self):
        return self.channel_id, 212


def make(tmp_path, **kw) -> tuple[ChannelsRoundupSkill, FakeClient]:
    skill, client = ChannelsRoundupSkill(), FakeClient(**kw)
    skill.client, skill.shorts_root = client, tmp_path / "shorts"
    return skill, client


def run(skill, text):
    request = skill.match(text)
    assert request, text
    return asyncio.run(skill.run(SkillContext(), request))


def words_in(text: str) -> int:
    return len(text.split())


@pytest.mark.parametrize("text, cmd", [
    ("how are my channels doing", "all"), ("ARVEX, how are the channels doing?", "all"),
    ("channel round-up", "all"), ("channel roundup", "all"), ("channels round up please", "all"),
    ("how is Byte doing?", "byte"), ("how's Nova doing", "nova"), ("how is revo doing", "revo"),
    ("how is bite doing", "byte"), ("how's my Nova channel doing", "nova"),
])
def test_matches(text, cmd):
    assert ChannelsRoundupSkill().match(text) == cmd


@pytest.mark.parametrize("text", [
    "how's the channel doing?", "how is my YouTube channel doing", "YouTube stats", "how is Zed doing",
    "how is the weather doing", "how are my shares doing", "hello", "",
])
def test_other_phrases_are_not_taken(text):
    assert ChannelsRoundupSkill().match(text) is None


def test_the_single_channel_question_still_goes_to_youtube_stats():
    text = "how's the channel doing?"
    assert YouTubeStatsSkill().match(text) == "status" and ChannelsRoundupSkill().match(text) is None
    assert YouTubeStatsSkill().match("how are my channels doing") is None


def test_skill_is_discovered():
    assert ChannelsRoundupSkill in discover()


# ---- the spoken text ----

def snap_for(channel_id=NOVA_ID, title="Excel trick in 20 seconds"):
    days = [DayStats(TODAY - timedelta(days=i), 170, 100, 0.0, 2, 1) for i in range(1, 8)]
    return build_snapshot(days, [ShortStats("a", title, 340, 21.0)], 212, TODAY, channel_id=channel_id)


def test_roundup_reads_the_signed_in_channel_and_marks_the_others():
    needs = {"nova": Needs(2, 0), "byte": Needs(0, 1), "revo": Needs()}
    assert roundup(snap_for(), needs) == (
        "Nova: about 1,200 views and 7 new subscribers. Best Short: Excel trick in 20 seconds. "
        "2 Shorts wait for your OK. Byte is not connected yet. 1 Short failed. Revo is not connected yet.")


def test_roundup_says_nothing_needs_you_once_at_the_end():
    said = roundup(snap_for(), {})
    assert said.endswith("Revo is not connected yet. Nothing needs you.") and said.count("Nothing needs you") == 1


def test_roundup_one_channel_only():
    assert roundup(snap_for(), {"byte": Needs(1, 0)}, "byte") == "Byte is not connected yet. 1 Short waits for your OK."
    nova = roundup(snap_for(), {}, "nova")
    assert nova.startswith("Nova: about 1,200 views") and "Byte" not in nova


def test_a_signed_in_channel_that_matches_no_id_leaves_every_channel_not_connected():
    said = roundup(snap_for(channel_id="UC" + "x" * 22), {})
    assert said == "Nova is not connected yet. Byte is not connected yet. Revo is not connected yet. Nothing needs you."


def test_with_no_ids_in_env_nothing_is_read_out_as_a_match(monkeypatch):
    for name in ("NOVA", "BYTE"):
        monkeypatch.delenv(f"YOUTUBE_CHANNEL_ID_{name}")
    assert "views" not in roundup(snap_for(channel_id=""), {})


def test_long_titles_keep_three_channels_under_60_words(monkeypatch):
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_REVO", "UC" + "r" * 22)
    title = "One two three four five six seven eight nine ten eleven twelve #tips https://x.example/very/long"
    needs = {c: Needs(12, 3) for c in ("nova", "byte", "revo")}
    said = roundup(snap_for(title=title), needs)
    assert "Best Short: One two three four five six." in said and "seven" not in said
    assert words_in(said) < 60


def test_worst_case_three_channels_with_stats_under_60_words(monkeypatch):
    # only one channel can have stats per sign-in, so the worst case is it plus two not-connected lines and needs
    needs = {c: Needs(12, 3) for c in ("nova", "byte", "revo")}
    assert words_in(roundup(snap_for(title="word " * 30), needs)) < 60


def test_a_lost_subscriber_week_is_said_plainly():
    days = [DayStats(TODAY - timedelta(days=i), 0, 0, 0.0, 0, 1) for i in range(1, 8)]
    snap = build_snapshot(days, [], 5, TODAY, channel_id=NOVA_ID)
    assert roundup(snap, {}, "nova").startswith("Nova: 0 views and you lost 7 subscribers.")
    assert "Best Short" not in roundup(snap, {}, "nova")


# ---- the skill ----

def test_all_three_channels_by_voice(tmp_path):
    skill, _ = make(tmp_path)
    said = run(skill, "how are my channels doing")
    assert said.startswith("Nova: about 1,200 views and 7 new subscribers.") and "Byte is not connected yet." in said
    assert said.endswith("Nothing needs you.")


def test_not_connected_says_so_and_still_gives_local_items(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, error=YouTubeNotConnected("x"))
    monkeypatch.setattr(week, "needs_you", lambda root, monday: {"byte": Needs(1, 0)})
    assert run(skill, "channel round-up") == "YouTube isn't connected yet. Byte: 1 Short waits for your OK."


def test_unreachable_says_the_usual_line_then_local_items(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, error=YouTubeUnreachable("x"))
    assert run(skill, "channel round-up") == ys.SAID_UNREACHABLE
    monkeypatch.setattr(week, "needs_you", lambda root, monday: {"revo": Needs(0, 2)})
    assert run(skill, "channel round-up") == f"{ys.SAID_UNREACHABLE} Revo: 2 Shorts failed."


def test_a_timeout_is_unreachable(tmp_path, monkeypatch):
    skill, _ = make(tmp_path)
    monkeypatch.setattr(ys, "FETCH_TIMEOUT", 0.01)  # the skill reads ys.FETCH_TIMEOUT at call time; keep it so

    async def slow(start, end):
        await asyncio.sleep(1)

    skill.client.fetch_daily = slow
    assert run(skill, "how are my channels doing") == ys.SAID_UNREACHABLE


def test_stats_and_roundup_share_one_fetch(tmp_path):
    skill, client = make(tmp_path)
    stats = YouTubeStatsSkill()
    stats.client = client
    stats.report_folder, stats.insights_file = tmp_path / "r", tmp_path / "i.json"
    asyncio.run(stats.run(SkillContext(), "status"))
    run(skill, "how are my channels doing")
    run(skill, "how is nova doing")
    assert client.calls == 1


def test_insights_are_written_after_a_roundup_fetched_the_snapshot(tmp_path):
    skill, client = make(tmp_path)
    stats = YouTubeStatsSkill()
    stats.client = client
    stats.report_folder, stats.insights_file = tmp_path / "r", tmp_path / "data" / "i.json"
    run(skill, "how are my channels doing")
    asyncio.run(stats.run(SkillContext(), "status"))
    assert client.calls == 1
    assert stats.insights_file.exists()


def test_a_failing_needs_read_still_gives_the_stats(tmp_path, monkeypatch):
    skill, _ = make(tmp_path)

    def boom(root, monday):
        raise OSError("locked")

    monkeypatch.setattr(week, "needs_you", boom)
    said = run(skill, "how are my channels doing")
    assert said.startswith("Nova:") and "Byte is not connected yet." in said


def test_the_log_has_only_command_outcome_and_time(tmp_path, caplog):
    skill, _ = make(tmp_path, title="Secret Title")
    with caplog.at_level(logging.INFO):
        run(skill, "how are my channels doing")
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "channels_roundup: all ok in" in text
    assert "Secret" not in text and NOVA_ID not in text and "1,200" not in text


# ---- week.needs_you ----

def plan_with(tmp_path, monday, items):
    root = tmp_path / "shorts"
    plan = week.WeekPlan(monday, items)
    week.save(root, plan)
    return root


def test_needs_you_counts_unapproved_made_and_failed_shorts(tmp_path, monkeypatch):
    monday, last = date(2026, 11, 2), date(2026, 10, 26)
    item = lambda ch, n, status, folder="": week.Item(ch, n, "2026-11-03", None, "T2", status=status, folder=folder)  # noqa: E731
    root = plan_with(tmp_path, monday, [
        item("nova", 1, week.MADE, "ok"), item("nova", 2, week.MADE, "pending"),
        item("byte", 1, week.FAILED), item("byte", 2, week.SKIPPED), item("revo", 1, week.PLANNED)])
    week.save(root, week.WeekPlan(last, [item("nova", 1, week.MADE, "old"), item("revo", 2, week.FAILED)]))

    class FakeReview:
        def __init__(self, folder):
            self.name = folder.path.name

        def approved(self):
            return self.name == "ok"

    monkeypatch.setattr("arvex.youtube.review.Review", FakeReview)
    assert week.needs_you(root, monday) == {
        "nova": Needs(2, 0), "byte": Needs(0, 1), "revo": Needs(0, 1)}


def test_needs_you_never_raises(tmp_path):
    assert week.needs_you(tmp_path / "nowhere", date(2026, 11, 2)) == {
        "nova": Needs(), "byte": Needs(), "revo": Needs()}
    root = tmp_path / "shorts"
    path = week.plan_path(root, date(2026, 11, 2))
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert week.needs_you(root, date(2026, 11, 2))["nova"] == Needs()


def test_a_made_short_with_a_missing_folder_is_waiting(tmp_path):
    root = plan_with(tmp_path, date(2026, 11, 2), [
        week.Item("nova", 1, "2026-11-03", None, "T2", status=week.MADE, folder="gone")])
    assert week.needs_you(root, date(2026, 11, 2))["nova"] == Needs(1, 0)
