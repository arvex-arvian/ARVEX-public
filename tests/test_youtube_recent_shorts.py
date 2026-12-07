"""Reading this week's Shorts without a new fetch (#1118): read_insights, the cache and the 24 h file."""

import asyncio
import json
import os
import time
from datetime import date

import pytest

from arvex.youtube.analytics import (
    ShortStats,
    SnapshotCache,
    YouTubeUnreachable,
    read_insights,
    recent_shorts,
    write_insights,
)

TODAY = date(2026, 11, 6)
UC = "UC" + "b" * 22


class Client:
    def __init__(self, error=None):
        self.calls, self.error = 0, error

    async def fetch_daily(self, start, end):
        self.calls += 1
        if self.error:
            raise self.error
        return []

    async def fetch_per_video(self, start, end):
        return [ShortStats("a", "Top one", 90, 20.0, 80.0), ShortStats("b", "Low one", 3, 4.0, 10.0)]

    async def signed_in(self):
        return UC, 10


def test_old_file_without_new_fields_still_loads(tmp_path):
    path = tmp_path / "insights.json"
    path.write_text(json.dumps({"version": 1, "generated": "2026-10-27", "period": {},
                                "best": [{"video_id": "a", "title": "t", "views": 5, "avg_view_seconds": 9.5}],
                                "worst": []}), encoding="utf-8")
    got = read_insights(path)
    assert got is not None and got.channel_id == "" and got.best[0].avg_view_percent == 0.0
    assert got.best[0].avg_view_seconds == 9.5


@pytest.mark.parametrize("text", [None, "not json", "[]", '{"generated": "nope"}', '{"generated": "2026-11-01", '
                                  '"best": [5]}'])
def test_missing_or_corrupt_file_is_none(tmp_path, text):
    path = tmp_path / "insights.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert read_insights(path) is None


def test_insights_round_trip_keeps_retention_and_channel(tmp_path):
    path = tmp_path / "insights.json"
    write_insights([ShortStats("a", "Top one", 90, 20.04, 80.04)], path, TODAY, UC)
    got = read_insights(path)
    assert got.channel_id == UC and got.generated == TODAY
    assert got.best[0] == ShortStats("a", "Top one", 90, 20.0, 80.0)


def test_a_fresh_file_means_no_network(tmp_path):
    path = tmp_path / "insights.json"
    write_insights([ShortStats("a", "Top one", 90, 20.0, 80.0)], path, TODAY, UC)
    client = Client()
    got = asyncio.run(recent_shorts(client, SnapshotCache(), path, TODAY))
    assert client.calls == 0 and got.best[0].title == "Top one"


def test_a_stale_file_is_fetched_once_and_rewritten(tmp_path):
    path = tmp_path / "insights.json"
    write_insights([ShortStats("z", "Old one", 1, 1.0, 1.0)], path, TODAY, UC)
    old = time.time() - 25 * 3600
    os.utime(path, (old, old))
    client, cache = Client(), SnapshotCache()

    async def go():
        first = await recent_shorts(client, cache, path, TODAY)
        second = await recent_shorts(client, cache, path, TODAY)  # the 10-minute cache now answers
        return first, second

    first, second = asyncio.run(go())
    assert client.calls == 1 and first.best[0].title == "Top one" == second.best[0].title
    assert read_insights(path).best[0].title == "Top one"


def test_a_fresh_file_from_before_channel_ids_is_not_trusted(tmp_path):
    path = tmp_path / "insights.json"
    write_insights([ShortStats("z", "Old one", 1, 1.0, 1.0)], path, TODAY, "")
    client = Client()
    got = asyncio.run(recent_shorts(client, SnapshotCache(), path, TODAY))
    assert client.calls == 1 and got.channel_id == UC


def test_a_failed_fetch_raises_a_youtube_error(tmp_path):
    with pytest.raises(YouTubeUnreachable):
        asyncio.run(recent_shorts(Client(YouTubeUnreachable("x")), SnapshotCache(), tmp_path / "i.json", TODAY))


def test_an_unwritable_file_does_not_stop_the_answer(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    got = asyncio.run(recent_shorts(Client(), SnapshotCache(), blocker / "insights.json", TODAY))
    assert got.best[0].title == "Top one"
