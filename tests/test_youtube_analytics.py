"""YouTube numbers (#848): the pure maths, the report files and the Google client with a fake `get`."""

import asyncio
import json
from datetime import date, timedelta

import pytest

from arvex.vault.types import SecretStr
from arvex.youtube.analytics import (
    ALLOWED_PREFIXES,
    DayStats,
    GoogleAnalyticsClient,
    ShortStats,
    YouTubeError,
    YouTubeNotConnected,
    YouTubeUnreachable,
    build_snapshot,
    partner_progress,
    rank_shorts,
    shorts_views_90d,
    week_summary,
    write_insights,
    write_report,
)

TODAY = date(2026, 10, 27)
TOKEN = "ya29.SECRET-TOKEN-VALUE"


def days_120() -> list[DayStats]:
    """120 days ending yesterday. Views differ a lot between days so a mean of daily averages would be wrong."""
    out = []
    for i in range(1, 121):
        views = 1000 if i == 3 else 10 + i
        out.append(DayStats(TODAY - timedelta(days=i), views, 5, views * (3.0 if i == 3 else 0.5), 2, i % 2))
    return out


def test_week_summary_totals():
    s = week_summary(days_120(), TODAY)
    week = [d for d in days_120() if d.day >= TODAY - timedelta(days=7)]
    assert (s.start, s.end) == (date(2026, 10, 20), date(2026, 10, 26))
    assert len(week) == 7
    assert s.views == sum(d.views for d in week)
    assert s.minutes_watched == pytest.approx(sum(d.minutes_watched for d in week))
    assert s.avg_view_seconds == pytest.approx(s.minutes_watched * 60 / s.views)
    mean_of_daily = sum(d.minutes_watched * 60 / d.views for d in week) / 7
    assert s.avg_view_seconds != pytest.approx(mean_of_daily)
    assert s.subs_net == sum(2 - d.subs_lost for d in week)


def test_week_summary_with_no_views():
    s = week_summary([], TODAY)
    assert (s.views, s.avg_view_seconds, s.subs_net) == (0, 0.0, 0)


def test_90_day_window_includes_day_90_and_leaves_out_day_91():
    day90 = DayStats(TODAY - timedelta(days=90), 0, 7, 0, 0, 0)
    day91 = DayStats(TODAY - timedelta(days=91), 0, 1000, 0, 0, 0)
    today_row = DayStats(TODAY, 0, 500, 0, 0, 0)
    yesterday = DayStats(TODAY - timedelta(days=1), 0, 3, 0, 0, 0)
    assert shorts_views_90d([day90, day91, today_row, yesterday], TODAY) == 10
    assert shorts_views_90d(days_120(), TODAY) == 90 * 5


def test_partner_progress_caps_at_100():
    p = partner_progress(212, 140_000)
    assert (p.subscribers.value, p.subscribers.target) == (212, 1_000)
    assert p.subscribers.pct == pytest.approx(21.2)
    assert p.shorts_views.pct == pytest.approx(1.4)
    p = partner_progress(5_000, 30_000_000)
    assert p.subscribers.pct == 100.0 and p.shorts_views.pct == 100.0


def short(vid, views, avg=10.0):
    return ShortStats(vid, f"t{vid}", views, avg)


def test_rank_ties_broken_by_average_view_length():
    best, worst = rank_shorts([short("a", 100, 5), short("b", 100, 20), short("c", 100, 10), short("d", 1, 1)])
    assert [s.video_id for s in best] == ["b", "c", "a"]
    assert [s.video_id for s in worst] == ["d", "a", "c"]


def test_rank_with_few_shorts():
    assert rank_shorts([]) == ([], [])
    best, worst = rank_shorts([short("a", 5), short("b", 9)])
    assert [s.video_id for s in best] == ["b", "a"] and [s.video_id for s in worst] == ["a", "b"]


def test_insights_file(tmp_path):
    path = tmp_path / "data" / "youtube" / "insights.json"
    write_insights([short("a", 5, 12.34), short("b", 9)], path, TODAY)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["generated"] == "2026-10-27"
    assert data["period"] == {"start": "2026-10-20", "end": "2026-10-26"}
    assert data["best"][0] == {"video_id": "b", "title": "tb", "views": 9, "avg_view_seconds": 10.0,
                               "avg_view_percent": 0.0}
    assert data["worst"][0]["video_id"] == "a" and data["worst"][0]["avg_view_seconds"] == 12.3
    assert not list(path.parent.glob("*.tmp"))


def test_report_is_dated_offline_and_escaped(tmp_path):
    snap = build_snapshot(days_120(), [ShortStats("a", "<script>alert(1)</script>", 50, 9.0)], 212, TODAY)
    path = write_report(snap, tmp_path)
    assert path.name == "2026-10-27-channel-report.html"
    assert (tmp_path / "2026-10-27-channel-report.md").exists()
    page = path.read_text(encoding="utf-8")
    assert "<script" not in page and "&lt;script&gt;" in page
    assert "http://" not in page.replace("http://www.w3.org", "") and "https://" not in page
    assert "<svg" in page and "212 of 1,000" in page


def test_markdown_report_keeps_titles_inert(tmp_path):
    title = "[x](http://evil)\n<img src=x> `code`"
    write_report(build_snapshot(days_120(), [ShortStats("a", title, 50, 9.0)], 212, TODAY), tmp_path)
    md = (tmp_path / "2026-10-27-channel-report.md").read_text(encoding="utf-8")
    assert "- `[x](http://evil) <img src=x> 'code'`: 50 views" in md


def test_report_with_no_shorts(tmp_path):
    path = write_report(build_snapshot([], [], 0, TODAY), tmp_path)
    assert "No Shorts yet." in path.read_text(encoding="utf-8")
    assert "No Shorts yet." in (tmp_path / "2026-10-27-channel-report.md").read_text(encoding="utf-8")


# ---- the Google client with a fake `get` ----

class FakeGet:
    def __init__(self, status=200, fail: Exception | None = None):
        self.urls: list[str] = []
        self.status, self.fail = status, fail

    async def __call__(self, url, params, token):
        self.urls.append(url)
        assert token.get_secret_value() == TOKEN
        if self.fail:
            raise self.fail
        if "videos" in url:
            return self.status, {"items": [{"id": "v1", "snippet": {"title": "Excel trick"}}]}
        if "channels" in url:
            return self.status, {"items": [{"id": "UC" + "n" * 22, "statistics": {"subscriberCount": "212"}}]}
        if params["dimensions"] == "day":
            return self.status, {"rows": [["2026-10-26", 100, 50.5, 3, 1]]}
        if params["dimensions"] == "day,creatorContentType":
            return self.status, {"rows": [["2026-10-26", "SHORTS", 60], ["2026-10-26", "VIDEO_ON_DEMAND", 40]]}
        return self.status, {"rows": [["v1", 80, 21.5, 82.0], ["v2", 5, 3.0, 40.0]]}


async def _token():
    return SecretStr(TOKEN)


def test_client_parses_and_only_calls_google_hosts():
    get = FakeGet()
    client = GoogleAnalyticsClient(_token, get=get)

    async def go():
        return (await client.fetch_daily(TODAY - timedelta(days=90), TODAY - timedelta(days=1)),
                await client.fetch_per_video(TODAY - timedelta(days=7), TODAY - timedelta(days=1)),
                await client.subscriber_count())

    daily, per_video, subs = asyncio.run(go())
    assert daily == [DayStats(date(2026, 10, 26), 100, 60, 50.5, 3, 1)]
    assert per_video[0] == ShortStats("v1", "Excel trick", 80, 21.5, 82.0) and per_video[1].title == ""
    assert subs == 212
    assert get.urls and all(u.startswith(ALLOWED_PREFIXES) for u in get.urls)


def test_signed_in_returns_the_channel_id_with_the_subscribers_in_one_call():
    get = FakeGet()
    assert asyncio.run(GoogleAnalyticsClient(_token, get=get).signed_in()) == ("UC" + "n" * 22, 212)
    assert len(get.urls) == 1


@pytest.mark.parametrize("status, error", [(401, YouTubeNotConnected), (500, YouTubeUnreachable),
                                           (403, YouTubeUnreachable)])
def test_client_maps_status_codes(status, error):
    client = GoogleAnalyticsClient(_token, get=FakeGet(status=status))
    with pytest.raises(error):
        asyncio.run(client.subscriber_count())


@pytest.mark.parametrize("exc", [OSError(f"connect to https://x?access_token={TOKEN}"), RuntimeError(TOKEN)])
def test_client_errors_never_carry_the_token(exc):
    client = GoogleAnalyticsClient(_token, get=FakeGet(fail=exc))
    with pytest.raises(YouTubeUnreachable) as info:
        asyncio.run(client.subscriber_count())
    assert TOKEN not in str(info.value) and info.value.__cause__ is None


@pytest.mark.parametrize("bad", [["2026-10-26", 1], ["not-a-date", 1, 2.0, 3, 4], ["2026-10-26", None, 1.0, 1, 1]])
def test_client_malformed_rows_become_unreachable(bad):
    class Bad(FakeGet):
        async def __call__(self, url, params, token):
            if params.get("dimensions") == "day":
                return 200, {"rows": [bad]}
            return await super().__call__(url, params, token)

    client = GoogleAnalyticsClient(_token, get=Bad())
    with pytest.raises(YouTubeUnreachable):
        asyncio.run(client.fetch_daily(TODAY - timedelta(days=7), TODAY - timedelta(days=1)))


def test_client_malformed_video_rows_become_unreachable():
    class Bad(FakeGet):
        async def __call__(self, url, params, token):
            if params.get("dimensions") == "video":
                return 200, {"rows": [["v1", "many", 2.0, 50.0]]}
            return await super().__call__(url, params, token)

    with pytest.raises(YouTubeUnreachable):
        asyncio.run(GoogleAnalyticsClient(_token, get=Bad()).fetch_per_video(TODAY, TODAY))


def test_client_times_out(monkeypatch):
    monkeypatch.setattr("arvex.youtube.analytics.CALL_TIMEOUT", 0.01)

    async def slow(url, params, token):
        await asyncio.sleep(1)

    with pytest.raises(YouTubeUnreachable):
        asyncio.run(GoogleAnalyticsClient(_token, get=slow).subscriber_count())


def test_client_refuses_other_hosts():
    client = GoogleAnalyticsClient(_token, get=FakeGet())
    with pytest.raises(YouTubeError):
        asyncio.run(client._call("https://evil.example/x", {}))
