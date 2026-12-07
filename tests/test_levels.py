"""The live levels feed for HQ's WATCH chart (#923): numbers only, never a face, loopback pages only."""

import asyncio
import json
import math

import numpy as np
import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from arvex.assistant import Assistant
from arvex.hub import UIHub
from arvex.levels import FRAME_KEYS, STATES, LevelFeed, chart_state
from arvex.server import create_app, is_allowed_levels_origin, is_allowed_origin

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)

FACE_HOST = "127.0.0.1:8765"
NUMBERS = ("t", "mic", "echo", "threshold", "room")
LIMIT = 5.0  # seconds: every await here has a time limit, so a stuck one fails its test, never hangs the run (#2067)


async def within(awaitable, seconds: float = LIMIT):
    return await asyncio.wait_for(awaitable, seconds)


class Ticks:
    """A fake clock for the feed: it reads once per frame built, so a frame's `t` is its number."""

    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> float:
        self.count += 1
        return float(self.count)


def tone(amplitude: float) -> np.ndarray:
    return np.full(480, amplitude, dtype=np.float32)


def assert_numbers_only(frame: dict) -> None:
    assert tuple(frame) == FRAME_KEYS
    for key in NUMBERS:
        assert type(frame[key]) is float and math.isfinite(frame[key]), key
    assert frame["state"] in STATES


class GoodWS:
    def __init__(self) -> None:
        self.closed = False
        self.sent: list[str] = []

    async def send_str(self, text: str) -> None:
        self.sent.append(text)


class StuckWS(GoodWS):
    """A watcher that never takes a frame: its socket buffer is full."""

    async def send_str(self, text: str) -> None:
        await asyncio.Event().wait()


class BrokenWS(GoodWS):
    async def send_str(self, text: str) -> None:
        raise ConnectionResetError("gone")


# ---- the frame ------------------------------------------------------------------------------------------------

def test_a_frame_has_exactly_the_six_keys_and_numbers_only():
    feed = LevelFeed(lambda: (0.01, 0.02, 0.004), lambda: "speaking", clock=lambda: 1793885600.12345)
    feed.note(tone(0.5))
    frame = feed.take()
    assert_numbers_only(frame)
    assert frame == {"t": 1793885600.123, "mic": 0.5, "echo": 0.01, "threshold": 0.02, "room": 0.004,
                     "state": "speaking"}
    assert json.loads(json.dumps(frame)) == frame


def test_mic_is_the_loudest_frame_since_the_last_one_and_then_starts_again():
    feed = LevelFeed()
    feed.note(tone(0.1))
    feed.note(tone(0.3))
    feed.note(tone(0.2))
    assert feed.take()["mic"] == 0.3
    assert feed.take()["mic"] == 0.0  # nothing heard (muted while thinking): 0, not the old peak


def test_states_map_to_the_charts_four():
    assert [chart_state(s) for s in ("idle", "listening", "thinking", "speaking", "sleeping", "notes", "odd", "")] \
        == ["idle", "listening", "thinking", "speaking", "idle", "listening", "idle", "idle"]


def test_bad_readings_never_end_the_feed(caplog):
    def broken():
        raise ValueError("no levels yet")

    feed = LevelFeed(broken)
    assert_numbers_only(feed.take())
    assert_numbers_only(feed.take())
    assert len([r for r in caplog.records if "live chart" in r.getMessage()]) == 1  # one line, not 20 a second
    feed = LevelFeed(lambda: (float("nan"), float("inf"), 0.01))
    frame = feed.take()
    assert (frame["echo"], frame["threshold"]) == (0.0, 0.0)  # NaN isn't JSON


# ---- sending --------------------------------------------------------------------------------------------------

async def test_a_stuck_watcher_is_dropped_and_never_holds_up_another():
    feed = LevelFeed(interval=0.01, send_timeout=0.05)
    stuck, good, dropped = StuckWS(), GoodWS(), []
    assert feed.add(stuck, lambda: dropped.append("stuck"))
    assert feed.add(good, lambda: dropped.append("good"))
    await wait_for(lambda: dropped == ["stuck"] and len(good.sent) >= 15)
    assert feed.active and dropped == ["stuck"]
    for text in good.sent:
        assert_numbers_only(json.loads(text))
    await within(feed.close())
    assert not feed.active


async def test_frames_are_dropped_not_queued_for_a_slow_watcher():
    ticks = Ticks()
    feed = LevelFeed(clock=ticks, interval=0.005, send_timeout=LIMIT)
    release = asyncio.Event()

    class SlowWS(GoodWS):
        async def send_str(self, text: str) -> None:
            await release.wait()
            self.sent.append(text)

    slow = SlowWS()
    feed.add(slow, lambda: None)
    await wait_for(lambda: ticks.count >= 20)  # 20 frames built while the first send waits
    built = ticks.count
    release.set()
    await wait_for(lambda: len(slow.sent) >= 2)
    first, second = (json.loads(text)["t"] for text in slow.sent[:2])
    assert first == 1 and second >= built  # then the newest frame, not frame 2 of a backlog of 20
    await within(feed.close())


async def test_a_watcher_whose_send_raises_something_odd_is_dropped_and_frees_its_place():
    class OddWS(GoodWS):
        async def send_str(self, text: str) -> None:
            raise ValueError("not a transport error")

    feed = LevelFeed(interval=0.01)
    dropped: list[str] = []
    assert feed.add(OddWS(), lambda: dropped.append("odd"))
    await wait_for(lambda: dropped == ["odd"] and not feed.active)  # the place is free again
    await within(feed.close())


async def test_close_never_hangs_when_a_send_swallows_the_cancel():
    """Before 3.12, wait_for drops a cancel that lands just as the send finishes: the sender must still stop."""
    sending = asyncio.Event()

    class SwallowWS(GoodWS):
        async def send_str(self, text: str) -> None:
            sending.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if self.sent:
                    raise  # only once: a sender that swallowed every cancel would hang the loop's teardown
                self.sent.append(text)  # finished anyway, as if the send had just completed

    feed = LevelFeed(interval=0.01, send_timeout=LIMIT)
    feed.add(SwallowWS(), lambda: None)
    await within(sending.wait())
    closing = asyncio.create_task(feed.close())
    try:
        await wait_for(closing.done)
    finally:
        closing.cancel()
    assert not feed.active


async def test_nothing_is_sent_to_a_closed_socket_or_after_an_error():
    feed = LevelFeed(interval=0.01)
    closed, broken, dropped = GoodWS(), BrokenWS(), []
    closed.closed = True
    feed.add(closed, lambda: dropped.append("closed"))
    feed.add(broken, lambda: dropped.append("broken"))
    await wait_for(lambda: sorted(dropped) == ["broken", "closed"])
    assert closed.sent == [] and not feed.active
    await asyncio.sleep(0.05)  # a short sleep only to check nothing more is sent: no event marks "nothing"
    assert closed.sent == []
    await within(feed.close())


async def test_the_feed_is_capped_and_a_watcher_that_leaves_frees_its_place():
    feed = LevelFeed(interval=0.01, max_watchers=2)
    a, b = GoodWS(), GoodWS()
    assert feed.add(a, lambda: None) and feed.add(b, lambda: None)
    assert feed.full and not feed.add(GoodWS(), lambda: None)
    await within(feed.remove(a))
    assert not feed.full and feed.add(GoodWS(), lambda: None)
    sent = len(a.sent)
    await asyncio.sleep(0.05)  # a short sleep only to check nothing more is sent: no event marks "nothing"
    assert len(a.sent) == sent  # nothing after it left
    await within(feed.close())


# ---- the server -----------------------------------------------------------------------------------------------

@pytest.fixture
async def client():
    hub = UIHub()
    feed = LevelFeed(lambda: (0.01, 0.02, 0.004), lambda: hub.state, interval=0.01)
    c = TestClient(TestServer(create_app(hub, levels=feed)))
    try:  # what `async with` does, but with a time limit on start and close; close also runs if start times out
        await within(c.start_server())
        c.hub, c.feed = hub, feed
        yield c
    finally:
        await within(c.close())


async def health_clients(client) -> int:
    return (await within((await within(client.get("/health"))).json()))["clients"]


async def test_levels_sends_numbers_only_and_follows_the_state(client):
    ws = await within(client.ws_connect("/levels"))
    assert_numbers_only(json.loads((await within(ws.receive())).data))
    await within(client.hub.set_state("thinking"))
    for _ in range(50):
        frame = json.loads((await within(ws.receive())).data)
        assert_numbers_only(frame)
        if frame["state"] == "thinking":
            break
    assert frame["state"] == "thinking"
    await within(ws.close())


async def test_a_levels_watcher_is_not_a_face(client, caplog):
    caplog.set_level("INFO")
    before = await health_clients(client)
    ws = await within(client.ws_connect("/levels"))
    await within(ws.receive())
    assert await health_clients(client) == before == 0
    assert not client.hub.clients
    await within(ws.close())
    await wait_for(lambda: not client.feed.active)
    assert not [r for r in caplog.records if r.getMessage().startswith(("Face connected", "Face disconnected"))]


async def test_messages_sent_to_levels_are_ignored(client):
    received = []
    client.hub.on_message(received.append)
    ws = await within(client.ws_connect("/levels"))
    await within(ws.send_str(json.dumps({"type": "trigger"})))
    await within(ws.send_str("not json"))
    await within(ws.send_bytes(b"\x00\x01"))
    for _ in range(3):
        assert_numbers_only(json.loads((await within(ws.receive())).data))
    assert received == [] and not ws.closed
    await within(ws.close())


async def test_an_oversized_message_closes_only_that_watcher(client):
    ws = await within(client.ws_connect("/levels"))
    await within(ws.send_str("x" * 5000))
    for _ in range(200):
        await within(ws.receive())
        if ws.closed:
            break
    assert ws.closed
    await wait_for(lambda: not client.feed.active)


async def test_a_dropped_watcher_is_cut_off_without_waiting_on_it(client):
    ws = await within(client.ws_connect("/levels"))
    await within(ws.receive())
    client.feed._watchers[0].drop()  # what the sender does when this watcher stops taking frames
    for _ in range(200):
        await within(ws.receive())
        if ws.closed:
            break
    assert ws.closed
    await wait_for(lambda: not client.feed.active)


async def test_a_fifth_watcher_is_turned_away(client):
    socks = [await within(client.ws_connect("/levels")) for _ in range(4)]
    with pytest.raises(WSServerHandshakeError) as err:
        await within(client.ws_connect("/levels"))
    assert err.value.status == 503
    await within(socks[0].close())
    await wait_for(lambda: not client.feed.full)
    socks[0] = await within(client.ws_connect("/levels"))
    for ws in socks:
        await within(ws.close())


@pytest.mark.parametrize(("origin", "ok"), [
    (None, True),  # not a browser: a test or curl on this PC
    ("http://127.0.0.1:{port}", True),  # the face itself
    ("http://127.0.0.1:8770", True),  # HQ on this PC
    ("http://localhost:8770", True),
    ("HTTP://LOCALHOST:8770", True),
    ("null", False),
    ("https://127.0.0.1:8770", False),
    ("http://127.0.0.1:8771", False),
    ("http://127.0.0.1:8770.evil.example", False),
    ("http://127.0.0.1:8770/hq", False),
    ("https://dilshan.example-tailnet.ts.net", False),
    ("http://evil.example", False),
])
async def test_levels_origins(client, origin, ok):
    headers = {} if origin is None else {"Origin": origin.format(port=client.server.port)}
    if ok:
        ws = await within(client.ws_connect("/levels", headers=headers))
        assert_numbers_only(json.loads((await within(ws.receive())).data))
        await within(ws.close())
    else:
        with pytest.raises(WSServerHandshakeError) as err:
            await within(client.ws_connect("/levels", headers=headers))
        assert err.value.status == 403


async def test_levels_keeps_the_loopback_host_check(client):
    resp = await within(client.get("/levels", headers={"Host": "evil.example:8765"}))
    assert resp.status == 403


async def test_the_face_socket_still_refuses_hq(client):
    with pytest.raises(WSServerHandshakeError) as err:
        await within(client.ws_connect("/ws", headers={"Origin": "http://127.0.0.1:8770"}))
    assert err.value.status == 403
    assert not is_allowed_origin("http://localhost:8770", FACE_HOST)
    assert is_allowed_levels_origin("http://localhost:8770", FACE_HOST)


async def test_without_a_feed_there_is_no_levels_route():
    async with TestClient(TestServer(create_app(UIHub()))) as c:
        assert (await within(c.get("/levels"))).status == 404


# ---- the assistant --------------------------------------------------------------------------------------------

async def test_the_mic_reaches_the_feed_only_while_someone_watches(running):  # noqa: F811
    hub, mic = RecordingHub(), FakeMic()
    assistant = running(Assistant(hub, FakeBrain(["Hi"]), FakeSynth(), FakeTranscriber([]), mic,
                                  segmenter_config=FAST_VAD))
    await wait_for(lambda: hub.states() == ["idle"])
    feed = assistant.levels
    noted = []
    real_note = feed.note
    feed.note = lambda frame: (noted.append(1), real_note(frame))
    counted = assistant._frame_count
    mic.tone(0.3, 0.05)  # 10 frames
    await wait_for(lambda: assistant._frame_count >= counted + 10)  # each counted frame has passed the feed's check
    assert noted == []  # nobody watching: nothing at all

    feed.send_timeout = 60.0  # the stuck watcher stays for the whole test: the mic must never wait on it
    stuck, good = StuckWS(), GoodWS()
    feed.add(stuck, lambda: None)
    feed.add(good, lambda: None)
    counted = assistant._frame_count
    mic.tone(0.3, 0.05)
    await wait_for(lambda: assistant._frame_count >= counted + 10)  # a watcher that never reads doesn't slow the mic
    assert len(noted) == 10
    rms = 0.05 / math.sqrt(2)  # the tone's
    await wait_for(lambda: any(abs(json.loads(text)["mic"] - rms) < 0.002 for text in good.sent))
    await within(feed.close())


def test_the_threshold_is_the_one_the_current_mode_judges_by():
    assistant = Assistant(RecordingHub(), FakeBrain([]), FakeSynth(), FakeTranscriber([]), FakeMic(),
                          segmenter_config=FAST_VAD)
    assistant._mode = "off"
    assert assistant._level_readings()[1] == 0.0
    for mode, judge in (("listen", assistant._listen_segmenter.threshold),
                        ("wake", assistant._wake_segmenter.threshold),
                        ("talk", assistant._wake_segmenter.threshold),
                        ("barge", assistant._barge.threshold)):
        assistant._mode = mode
        echo, threshold, room = assistant._level_readings()
        assert threshold == judge() > 0, mode
        assert echo == assistant._barge.echo_level() and room == assistant._noise.value
