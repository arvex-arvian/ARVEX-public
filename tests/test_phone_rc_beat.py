"""The phone server's laptop heartbeat route (#1121): PRIVATE posts its beat with its own token."""

import json
from datetime import datetime, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.phone import PhoneDevices, create_phone_app
from arvex.skills import SkillContext
from arvex.skills.laptop_ready import LaptopReadySkill
from arvex.watch.rc_warm import Beat, BeatInbox, beat_dict, read_beats, save_setting

TOKEN = "sentinel-rc-token"
HOST = {"Host": "dilshan.example.ts.net"}


def body(laptop="PRIVATE", **change):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return json.dumps({**beat_dict(Beat(laptop, now, "alive", 0, now)), **change})


def auth(token=TOKEN):
    return {**HOST, "Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture
def inbox(tmp_path):
    return BeatInbox.with_token(tmp_path / "rc_beats.json", tmp_path / "rc_keepwarm.json", TOKEN)


async def client_for(tmp_path, inbox):
    app = create_phone_app(UIHub(), PhoneDevices(tmp_path / "phones.json"), beats=inbox)
    return TestClient(TestServer(app))


async def test_a_good_beat_is_kept_and_answered_with_the_switch(tmp_path, inbox):
    async with await client_for(tmp_path, inbox) as client:
        reply = await client.post("/api/rc/beat", data=body(), headers=auth())
        assert reply.status == 200 and await reply.json() == {"keepwarm": "on"}
        assert reply.headers["Cache-Control"] == "no-store"
    assert list(read_beats(inbox.beats_path)) == ["PRIVATE"]


async def test_the_switch_off_reaches_private(tmp_path, inbox):
    save_setting(inbox.setting_path, False)
    async with await client_for(tmp_path, inbox) as client:
        reply = await client.post("/api/rc/beat", data=body(), headers=auth())
        assert await reply.json() == {"keepwarm": "off"}


async def test_a_parked_beat_from_private_is_said_as_not_answering(tmp_path, inbox):
    async with await client_for(tmp_path, inbox) as client:  # #1835: PRIVATE's refresh failed twice
        reply = await client.post("/api/rc/beat", data=body(status="parked", fails=2), headers=auth())
        assert reply.status == 200
    said = await LaptopReadySkill(tmp_path).run(SkillContext(), "PRIVATE")
    assert said.startswith("PRIVATE is not answering")


async def test_a_v1_beat_from_a_laptop_not_updated_yet_is_still_taken(tmp_path, inbox):
    v1 = {k: v for k, v in json.loads(body()).items() if k != "answered_at"}
    async with await client_for(tmp_path, inbox) as client:
        reply = await client.post("/api/rc/beat", data=json.dumps({**v1, "v": 1}), headers=auth())
        assert reply.status == 200
    assert read_beats(inbox.beats_path)["PRIVATE"].status == "alive"


async def test_without_a_token_set_the_route_isnt_there(tmp_path):
    off = BeatInbox.with_token(tmp_path / "b.json", tmp_path / "s.json", "")
    async with await client_for(tmp_path, off) as client:
        assert (await client.post("/api/rc/beat", data=body(), headers=auth(""))).status == 404


@pytest.mark.parametrize("headers", [auth("wrong"), HOST, {**HOST, "Authorization": TOKEN}])
async def test_a_wrong_or_missing_token_is_refused(tmp_path, inbox, headers):
    async with await client_for(tmp_path, inbox) as client:
        assert (await client.post("/api/rc/beat", data=body(), headers=headers)).status == 401
    assert not inbox.beats_path.exists()


async def test_a_paired_phone_token_is_not_a_beat_token(tmp_path, inbox):
    devices = PhoneDevices(tmp_path / "phones.json")
    phone_token = devices.pair(devices.new_code(), "iPhone")
    app = create_phone_app(UIHub(), devices, beats=inbox)
    async with TestClient(TestServer(app)) as client:
        assert (await client.post("/api/rc/beat", data=body(), headers=auth(phone_token))).status == 401


@pytest.mark.parametrize("payload", [body("DILSHAN"), body(extra="x"), body(status="hacked"), body(at="later"),
                                     "not json", "[]"])
async def test_anything_but_privates_whole_beat_is_a_400(tmp_path, inbox, payload):
    async with await client_for(tmp_path, inbox) as client:
        assert (await client.post("/api/rc/beat", data=payload, headers=auth())).status == 400
    assert not inbox.beats_path.exists()


async def test_a_big_body_is_refused(tmp_path, inbox):
    async with await client_for(tmp_path, inbox) as client:
        assert (await client.post("/api/rc/beat", data="x" * 2048, headers=auth())).status == 413


async def test_a_big_chunked_body_is_refused_without_reading_it_all(tmp_path, inbox):
    async def chunks():
        for _ in range(4):
            yield b"x" * 512

    async with await client_for(tmp_path, inbox) as client:  # no Content-Length, so only the read cap stops it
        assert (await client.post("/api/rc/beat", data=chunks(), headers=auth())).status == 413
    assert not inbox.beats_path.exists()


async def test_a_good_chunked_beat_is_taken(tmp_path, inbox):
    async def chunks():
        raw = body().encode()
        yield raw[:20]
        yield raw[20:]

    async with await client_for(tmp_path, inbox) as client:
        assert (await client.post("/api/rc/beat", data=chunks(), headers=auth())).status == 200


async def test_a_second_beat_inside_ten_seconds_is_too_soon(tmp_path, inbox):
    async with await client_for(tmp_path, inbox) as client:
        assert (await client.post("/api/rc/beat", data=body(), headers=auth())).status == 200
        assert (await client.post("/api/rc/beat", data=body(), headers=auth())).status == 429


async def test_a_stranger_host_or_a_web_page_is_refused(tmp_path, inbox):
    async with await client_for(tmp_path, inbox) as client:
        bad_host = {**auth(), "Host": "evil.example.com"}
        assert (await client.post("/api/rc/beat", data=body(), headers=bad_host)).status == 403
        page = {**auth(), "Origin": "https://evil.example.com"}
        assert (await client.post("/api/rc/beat", data=body(), headers=page)).status == 403


async def test_a_save_that_fails_is_a_500_and_says_nothing_more(tmp_path, inbox):
    inbox.beats_path.mkdir()  # a folder where the file should be
    async with await client_for(tmp_path, inbox) as client:
        reply = await client.post("/api/rc/beat", data=body(), headers=auth())
        assert reply.status == 500 and await reply.json() == {"ok": False}
        inbox.beats_path.rmdir()
        assert (await client.post("/api/rc/beat", data=body(), headers=auth())).status == 200  # the gap wasn't used
