"""'How's the channel doing?' and friends (#848), with a fake analytics client. No network, no Google account."""

import asyncio
import dataclasses
import logging
from datetime import date, timedelta

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills import youtube_stats as ys
from arvex.skills.youtube_stats import YouTubeStatsSkill, spoken_best, spoken_count, spoken_status
from arvex.youtube.analytics import (
    DayStats,
    ShortStats,
    YouTubeNotConnected,
    YouTubeUnreachable,
    build_snapshot,
)

TODAY = date(2026, 10, 28)  # fixed, so a run crossing midnight can't split the test from the skill (#885)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(ys, "today", lambda: TODAY)


class FakeClient:
    def __init__(self, daily=None, shorts=None, subs=212, error: Exception | None = None):
        self.daily = daily if daily is not None else [
            DayStats(TODAY - timedelta(days=i), 1700, 1000, 1700 * 21 / 60, 3, 1) for i in range(1, 8)]
        self.shorts = shorts if shorts is not None else [
            ShortStats("a", "Excel trick in 20 seconds", 3400, 21.0), ShortStats("b", "Other", 100, 8.0)]
        self.subs, self.error, self.calls = subs, error, 0

    async def fetch_daily(self, start, end):
        self.calls += 1
        if self.error:
            raise self.error
        return self.daily

    async def fetch_per_video(self, start, end):
        return self.shorts

    async def signed_in(self):
        return "", self.subs


def make(tmp_path, **kw) -> tuple[YouTubeStatsSkill, FakeClient]:
    skill, client = YouTubeStatsSkill(), FakeClient(**kw)
    skill.client = client
    skill.report_folder, skill.insights_file = tmp_path / "report", tmp_path / "data" / "insights.json"
    return skill, client


def run(skill, text):
    request = skill.match(text)
    assert request, text
    return asyncio.run(skill.run(SkillContext(), request))


@pytest.mark.parametrize("text, cmd", [
    ("ARVEX, how's the channel doing?", "status"), ("how is my YouTube channel doing", "status"),
    ("how's YouTube doing?", "status"), ("YouTube stats", "status"), ("channel stats", "status"),
    ("youtube numbers", "status"),
    ("which Short did best this week?", "best"), ("what Short did best", "best"),
    ("what was my best Short this week", "best"), ("best Short", "best"), ("top short this week", "best"),
    ("make the YouTube report", "report"), ("write me the channel report", "report"),
    ("ARVEX, create the YouTube report please", "report"),
])
def test_matches(text, cmd):
    assert YouTubeStatsSkill().match(text) == cmd


@pytest.mark.parametrize("text", [
    "make a YouTube Short about cats", "ARVEX, make a YouTube Short about Excel", "how do YouTube channels grow",
    "how's the weather channel doing", "which Short should I make next", "what's the best length for a Short",
    "open YouTube", "play my best Short", "how many subscribers does MrBeast have",
    "report this YouTube video", "is YouTube connected", "hello", "",
])
def test_near_misses_go_elsewhere(text):
    assert YouTubeStatsSkill().match(text) is None


def test_skill_is_discovered():
    assert YouTubeStatsSkill in discover()


@pytest.mark.parametrize("n, said", [
    (0, "0"), (1, "1"), (840, "840"), (3400, "3,400"), (3449, "about 3,400"), (9_960, "about 10 thousand"),
    (12_000, "12 thousand"), (12_400, "about 12 thousand"), (140_000, "140 thousand"),
    (999_600, "about 1 million"), (1_200_000, "about 1.2 million"), (10_000_000, "about 10 million"),
    (2_340_000, "about 2.3 million"),
])
def test_spoken_count(n, said):
    assert spoken_count(n) == said


def snap(days=None, shorts=(), subs=212, shorts_90=140_000):
    days = days if days is not None else [DayStats(TODAY - timedelta(days=i), 1700, 0, 0.0, 2, 0) for i in range(1, 8)]
    days = days + [DayStats(TODAY - timedelta(days=60), 0, shorts_90, 0.0, 0, 0)]
    return build_snapshot(days, list(shorts), subs, TODAY)


def test_status_line_normal():
    said = spoken_status(snap())
    assert said == ("In the last 7 days you had about 12 thousand views and 14 new subscribers. For the Partner "
                    "Program you're at 212 of 1,000 subscribers, and 140 thousand of the 10 million Shorts views.")
    assert said.count(". ") + 1 <= 2


def test_status_line_quiet_and_losing_weeks():
    quiet = snap(days=[], subs=97, shorts_90=9_800)
    assert spoken_status(quiet).startswith("In the last 7 days you had 0 views and no new subscribers. For the")
    losing = [DayStats(TODAY - timedelta(days=1), 640, 0, 0.0, 0, 3)]
    said = spoken_status(snap(days=losing, subs=97, shorts_90=9_800))
    assert said.startswith("In the last 7 days you had 640 views and you lost 3 subscribers.")
    assert "97 of 1,000 subscribers, and about 9,800 of the 10 million" in said or "9,800 of the 10 million" in said


def test_status_line_when_targets_are_met():
    one = spoken_status(snap(subs=1_200, shorts_90=2_300_000))
    assert one.endswith("you've passed 1,000 subscribers, and you're at about 2.3 million "
                        "of the 10 million Shorts views.")
    both = spoken_status(snap(subs=1_200, shorts_90=10_500_000))
    assert both.endswith(ys.SAID_BOTH_MET)
    assert "999 of 1,000" in spoken_status(snap(subs=999))
    just_under = spoken_status(snap(subs=5, shorts_90=9_999_000))
    assert "just under 10 million" in just_under and "about 10 million" not in just_under


def test_best_line_variants():
    longest = [ShortStats("a", "Excel trick", 3420, 21.0), ShortStats("b", "Other", 100, 8.0)]
    assert spoken_best(longest) == (
        'Your best Short this week was "Excel trick", with about 3,400 views. People watched it for 21 seconds '
        "on average, the longest of the week, which probably helped.")
    not_longest = [ShortStats("a", "Excel trick", 3400, 14.0), ShortStats("b", "Other", 100, 30.0)]
    said = spoken_best(not_longest)
    assert said.endswith("People watched about 14 seconds of it on average.") and "probably" not in said
    assert spoken_best([ShortStats("a", "Solo", 800, 9.0)]) == 'Your only Short this week was "Solo", with 800 views.'
    assert spoken_best([ShortStats("a", "x", 0, 0.0), ShortStats("b", "y", 0, 0.0)]) == ys.SAID_NO_VIEWS
    assert spoken_best([]) == ys.SAID_NO_SHORTS


def test_best_line_cleans_the_title():
    title = "Fast Excel 🔥 tip #shorts #excel https://x.co/a one two three four five six seven eight"
    messy = ShortStats("a", title, 5, 1)
    said = spoken_best([messy, ShortStats("b", "z", 1, 1)])
    assert '"Fast Excel tip one two three four five six seven"' in said
    assert "#" not in said and "http" not in said
    assert "an untitled Short" in spoken_best([ShortStats("a", "#shorts 🔥", 5, 1), ShortStats("b", "z", 1, 1)])


def test_status_best_and_cache(tmp_path):
    skill, client = make(tmp_path)
    assert run(skill, "how's the channel doing").startswith("In the last 7 days")
    assert run(skill, "which short did best").startswith('Your best Short this week was "Excel trick in 20 seconds"')
    assert client.calls == 1
    skill.cache.clear()
    run(skill, "youtube stats")
    assert client.calls == 2


def test_cache_expires(tmp_path, monkeypatch):
    skill, client = make(tmp_path)
    run(skill, "youtube stats")
    skill.cache._snap = dataclasses.replace(skill.cache._snap, fetched_at=-1e9)
    run(skill, "youtube stats")
    assert client.calls == 2


def test_report_saves_files_and_insights(tmp_path):
    skill, _ = make(tmp_path)
    said = run(skill, "make the youtube report")
    assert said == ys.SAID_REPORT_SAVED and "/" not in said and "html" not in said
    assert (skill.report_folder / f"{TODAY.isoformat()}-channel-report.html").exists()
    assert skill.insights_file.exists()


class _OtherDay(date):
    """The system clock on a different day from TODAY, as when a run crosses midnight."""

    @classmethod
    def today(cls):
        return cls(2026, 10, 29)


def test_report_uses_the_patched_today_not_the_system_clock(tmp_path, monkeypatch):
    monkeypatch.setattr(ys, "date", _OtherDay)
    skill, _ = make(tmp_path)
    assert run(skill, "make the youtube report") == ys.SAID_REPORT_SAVED
    assert sorted(p.name for p in skill.report_folder.iterdir()) == [
        "2026-10-28-channel-report.html", "2026-10-28-channel-report.md"]
    assert skill.cache._snap.today == TODAY


def test_today_follows_the_system_clock_in_production(monkeypatch):
    monkeypatch.undo()  # drop the fixed_today patch: this is the real seam
    monkeypatch.setattr(ys, "date", _OtherDay)
    assert ys.today() == date(2026, 10, 29)


def test_report_write_failure_is_spoken(tmp_path):
    skill, _ = make(tmp_path)
    blocker = tmp_path / "report"
    blocker.write_text("a file where the folder should be")
    assert run(skill, "make the youtube report") == ys.SAID_REPORT_FAILED


def test_insights_write_failure_does_not_stop_the_answer(tmp_path):
    skill, _ = make(tmp_path)
    (tmp_path / "data").write_text("a file")
    assert run(skill, "youtube stats").startswith("In the last 7 days")


def test_not_connected_is_said_in_full_once(tmp_path):
    skill, _ = make(tmp_path, error=YouTubeNotConnected("x"))
    assert run(skill, "how's the channel doing") == ys.SAID_NOT_CONNECTED
    assert run(skill, "which short did best") == ys.SAID_STILL_NOT_CONNECTED
    assert run(skill, "make the youtube report") == ys.SAID_STILL_NOT_CONNECTED
    assert not skill.report_folder.exists()


def test_default_client_is_not_connected_without_sign_in(tmp_path):
    skill = YouTubeStatsSkill()
    assert asyncio.run(skill.run(SkillContext(), "status")) == ys.SAID_NOT_CONNECTED


def test_unreachable(tmp_path):
    skill, _ = make(tmp_path, error=YouTubeUnreachable("down"))
    assert run(skill, "youtube stats") == ys.SAID_UNREACHABLE
    skill, _ = make(tmp_path, error=asyncio.TimeoutError())
    assert run(skill, "youtube stats") == ys.SAID_UNREACHABLE


def test_slow_fetch_gets_the_unreachable_line(tmp_path, monkeypatch):
    monkeypatch.setattr(ys, "FETCH_TIMEOUT", 0.01)
    skill, client = make(tmp_path)

    async def slow(start, end):
        await asyncio.sleep(1)

    client.fetch_daily = slow
    assert run(skill, "youtube stats") == ys.SAID_UNREACHABLE


def test_nothing_secret_in_log_or_files(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "ya29.SECRET"
    skill, _ = make(tmp_path, error=YouTubeUnreachable(secret))
    said = run(skill, "youtube stats")
    assert secret not in said and secret not in caplog.text
    assert "youtube_stats: status YouTubeUnreachable in" in caplog.text
    assert "Excel" not in caplog.text
