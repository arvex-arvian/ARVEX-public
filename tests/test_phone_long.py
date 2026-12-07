"""The phone's long-video preview routes (#1114): pairing token, safe ids, Range, the 300 MB cap, and no POST route."""

import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.phone import NO_LONG, PhoneDevices, create_phone_app
from arvex.youtube import longedit, preview
from arvex.youtube.longvoice import ChapterTime, Timeline
from arvex.youtube.review import LONG as LONG_KIND
from arvex.youtube.review import Review

from .long_helpers import make_script, mp4_bytes
from .test_youtube_review_long import answer_all, make_long

LONG = "2026-11-02-free-ai-tools"


@pytest.fixture
async def office(tmp_path):
    root = tmp_path / "long"
    folder = make_long(root, LONG)
    timeline = Timeline(400.0, (ChapterTime(0, "title", "Intro", 0.0, 21.4),
                                ChapterTime(1, "tool", "Alpha", 21.4, 400.0)))
    (folder.path / "timeline.json").write_text(json.dumps(timeline.to_json()), encoding="utf-8")
    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(UIHub(), devices, long_root=root))) as client:
        client.token = devices.pair(devices.new_code(), "iPhone")
        client.folder, client.root = folder, root
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("path", [f"/api/long/{LONG}", f"/api/long/{LONG}/video"])
@pytest.mark.parametrize("token", [None, "not-a-paired-token"])
async def test_unpaired_gets_401_and_nothing_from_the_video(office, path, token):
    response = await office.get(path, headers=auth(token) if token else {})
    text = await response.text()
    assert response.status == 401 and "free-ai" not in text.lower() and "Alpha" not in text


async def test_the_preview_shows_chapters_description_captions_credits_and_the_ai_label(office):
    response = await office.get(f"/api/long/{LONG}", headers=auth(office.token))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    data = await response.json()
    assert data["id"] == LONG and data["topic"] == "10 free AI tools" and data["video"] is True
    assert data["chapters"] == [{"start": "0:00", "title": "Intro", "kind": "title"},
                                {"start": "0:21", "title": "Alpha", "kind": "tool"}]
    assert "Made with AI tools." in data["description"] and "hello" in data["captions"]
    assert data["ai_label"] and data["credits"] == [] and data["approved"] is False


async def test_the_preview_says_approved_once_the_spoken_review_approved_it(office):
    review = Review(office.folder, LONG_KIND)
    answer_all(review)
    assert review.approve()
    data = await (await office.get(f"/api/long/{LONG}", headers=auth(office.token))).json()
    assert data["approved"] is True


async def test_the_video_is_served_with_range_support_and_never_cached(office):
    path = office.folder.path / "long.mp4"
    full = path.read_bytes()
    response = await office.get(f"/api/long/{LONG}/video", headers=auth(office.token))
    assert response.status == 200 and response.headers["Content-Type"] == "video/mp4"
    assert response.headers["Cache-Control"] == "no-store" and await response.read() == full
    ranged = await office.get(f"/api/long/{LONG}/video", headers={**auth(office.token), "Range": "bytes=10-19"})
    assert ranged.status == 206 and await ranged.read() == full[10:20]
    assert ranged.headers["Content-Range"] == f"bytes 10-19/{len(full)}"


async def test_a_video_over_the_cap_is_404_not_streamed(office, monkeypatch):
    monkeypatch.setattr(preview, "LONG_VIDEO_MAX", 100)
    response = await office.get(f"/api/long/{LONG}/video", headers=auth(office.token))
    assert response.status == 404 and await response.text() == NO_LONG
    assert (await (await office.get(f"/api/long/{LONG}", headers=auth(office.token))).json())["video"] is False


async def test_the_cap_for_long_videos_is_300_mb_and_shorts_keep_theirs():
    assert longedit.LONG_VIDEO_MAX == 300 * 1024 * 1024 and preview.VIDEO_MAX == 60 * 1024 * 1024


@pytest.mark.parametrize("bad", ["..", "%2e%2e", "2026-11-02-nope", "x" * 300, "2026-11-02-free-ai-tools%2f..",
                                 "2026-11-02-a%5cb"])
async def test_bad_ids_all_get_the_same_404(office, bad):
    for suffix in ("", "/video"):
        response = await office.get(f"/api/long/{bad}{suffix}", headers=auth(office.token))
        assert response.status == 404 and (await response.text()) in (NO_LONG, "404: Not Found")


async def test_a_symlinked_video_is_404(office, tmp_path):
    secret = tmp_path / "secret.mp4"
    secret.write_bytes(mp4_bytes(400.0))
    video = office.folder.path / "long.mp4"
    video.unlink()
    try:
        video.symlink_to(secret)
    except OSError:
        pytest.skip("no symlinks here")
    response = await office.get(f"/api/long/{LONG}/video", headers=auth(office.token))
    assert response.status == 404


async def test_a_symlinked_folder_is_404(office, tmp_path):
    outside = make_long(tmp_path / "elsewhere", "2026-11-03-outside")
    link = office.root / "2026-11-03-outside"
    try:
        link.symlink_to(outside.path, target_is_directory=True)
    except OSError:
        pytest.skip("no symlinks here")
    assert (await office.get("/api/long/2026-11-03-outside", headers=auth(office.token))).status == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_there_is_no_route_that_changes_anything(office, method):
    for path in (f"/api/long/{LONG}", f"/api/long/{LONG}/video", f"/api/long/{LONG}/approve",
                 f"/api/long/{LONG}/choice"):
        response = await office.request(method, path, json={"approve": True}, headers=auth(office.token))
        assert response.status in (404, 405)


async def test_without_a_long_folder_configured_every_id_is_404(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(UIHub(), devices))) as client:
        token = devices.pair(devices.new_code(), "iPhone")
        assert (await client.get(f"/api/long/{LONG}", headers=auth(token))).status == 404


def test_the_push_text_holds_the_topic_and_a_hash_link_but_no_token_path_or_script_text():
    script = make_script()
    text = preview.long_push_text(script, LONG, "arvex.tail1234.ts.net")
    assert text == f"Nova long video ready: 10 free AI tools. Have a look. https://arvex.tail1234.ts.net/#long={LONG}"
    assert "/api/" not in text and "token" not in text.lower() and "?" not in text
    assert script["chapters"][1]["say"][:20] not in text


def test_the_push_has_no_link_without_a_usable_host_or_with_a_bad_id():
    script = make_script()
    assert preview.long_push_text(script, LONG, "") == "Nova long video ready: 10 free AI tools. Have a look."
    assert preview.long_push_link("evil host/../", LONG) == "" and preview.long_push_link("a.b.ts.net", "../x") == ""
