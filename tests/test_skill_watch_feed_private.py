"""Watch feed on PRIVATE (#1905): the same single feed, its own file, only with a push URL. No real process starts."""

from pathlib import Path

import pytest

from arvex.skills import SkillContext
from arvex.skills import watch_feed as wf

from .test_skill_watch_feed import FakeFeed, skill

URL = "https://dilshan.example-tailnet.ts.net/hq/api/feed/private"


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED", "1")  # conftest turns it off for every other test


def test_private_starts_its_own_feed_when_a_push_url_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "missing" / "events.json"))
    monkeypatch.setenv("ARVEX_WATCH_PUSH_URL", URL)
    monkeypatch.setattr(wf, "PRIVATE_OUT", tmp_path / "data" / "watch" / "events.json")
    outs = []

    def start(out):
        outs.append(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("{}")  # the running feed writes its file
        return FakeFeed()

    s = wf.WatchFeedSkill(start=start)
    assert s.setup(SkillContext()) and outs == [tmp_path / "data" / "watch" / "events.json"]
    s.tick()
    assert len(outs) == 1  # a fresh file and a running feed: never a second one


def test_private_is_off_without_a_push_url(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "missing" / "events.json"))
    monkeypatch.delenv("ARVEX_WATCH_PUSH_URL", raising=False)
    starts = []
    assert not skill(starts).setup(SkillContext()) and starts == []


def test_private_can_still_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED", "0")
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "missing" / "events.json"))
    monkeypatch.setenv("ARVEX_WATCH_PUSH_URL", URL)
    starts = []
    assert not skill(starts).setup(SkillContext()) and starts == []


def test_dilshan_keeps_its_own_file_even_with_a_push_url(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_FEED_OUT", str(tmp_path / "events.json"))
    monkeypatch.setenv("ARVEX_WATCH_PUSH_URL", URL)
    outs = []
    assert wf.WatchFeedSkill(start=lambda out: outs.append(out) or FakeFeed()).setup(SkillContext())
    assert outs == [tmp_path / "events.json"]


def test_the_private_command_is_tagged_private_and_skips_videos():
    cmd = wf.feed_command(wf.PRIVATE_OUT, wf.PROJECT_ROOT)
    assert cmd[cmd.index("--host") + 1] == "private" and "--no-videos" in cmd
    assert "--host" not in wf.feed_command(Path("C:/office/events.json"))
