import asyncio

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from arvex import __version__
from arvex.hub import UIHub
from arvex.server import create_app, is_allowed_origin, is_loopback_host


@pytest.fixture
async def client():
    hub = UIHub()
    async with TestClient(TestServer(create_app(hub))) as c:
        c.hub = hub
        yield c


async def test_serves_face_and_health(client):
    page = await client.get("/")
    assert page.status == 200
    assert "ARVEX" in await page.text()
    health = await (await client.get("/health")).json()
    assert health == {"ok": True, "state": "idle", "clients": 0, "sand": None, "notes": {"active": False}}


async def test_health_carries_the_tv_board_for_a_side_screen(client):
    from arvex.vault.redact import REDACTOR

    tv = {"screen": 3, "v": 1, "alerts": [{"type": "alert", "id": "a1", "title": "CI failed", "text": "red",
                                            "at": 1, "urgent": False, "hold_s": 20}],
          "last": {"title": "CI failed", "at": 1}, "jobs": [], "running": 0}
    client.hub.tv = tv
    assert (await (await client.get("/health")).json())["tv"] == tv
    REDACTOR.learn("hunter2pass")
    try:
        client.hub.tv = {**tv, "last": {"title": "hunter2pass", "at": 1}}
        assert "hunter2pass" not in await (await client.get("/health")).text()
    finally:
        REDACTOR.clear()
    client.hub.tv = None
    assert "tv" not in await (await client.get("/health")).json()


async def test_notes_reach_a_new_face_and_health(client):
    await client.hub.set_notes(True, paused=True, started_at=1700000000.0, elapsed_s=90.0)
    expected = {"active": True, "paused": True, "started_at": 1700000000.0, "elapsed_s": 90.0}
    assert (await (await client.get("/health")).json())["notes"] == expected
    ws = await client.ws_connect("/ws")
    assert (await ws.receive_json())["notes"] == expected  # a reloaded face shows the sign straight away
    await client.hub.set_notes(False)
    assert await ws.receive_json() == {"type": "notes", "active": False}
    assert (await (await client.get("/health")).json())["notes"] == {"active": False}
    await ws.close()


async def test_websocket_state_and_audio_round_trip(client):
    hub = client.hub
    received = []
    hub.on_message(received.append)

    ws = await client.ws_connect("/ws")
    hello = await ws.receive_json()
    assert hello.pop("build").startswith(__version__)  # the face reloads itself when this changes
    assert hello == {"type": "state", "state": "idle", "detail": "", "face": "contour", "paused": False,
                     "notes": {"active": False}, "guide": None}

    await hub.set_state("listening")
    assert (await ws.receive_json())["state"] == "listening"

    play = asyncio.create_task(hub.play(b"mp3-bytes", "Hello", timeout=5))
    speak = await ws.receive_json()
    assert speak["type"] == "speak" and speak["text"] == "Hello"
    audio = await client.get(speak["url"])
    assert await audio.read() == b"mp3-bytes"
    assert audio.headers["Content-Type"] == "audio/mpeg"
    await ws.send_json({"type": "played", "id": speak["id"]})
    assert await play is True
    assert (await client.get(speak["url"])).status == 404  # clip is released after playing

    await ws.send_json({"type": "trigger"})
    await ws.send_str("not json")
    await ws.close()
    for _ in range(50):
        if not hub.clients:
            break
        await asyncio.sleep(0.01)
    assert received == [{"type": "trigger"}]
    assert not hub.clients


async def test_backup_voice_clips_are_served_as_wav(client):
    import numpy as np

    from arvex.tts import to_wav

    hub = client.hub
    ws = await client.ws_connect("/ws")
    await ws.receive_json()
    play = asyncio.create_task(hub.play(to_wav(np.zeros(100), 24000), "Hi", timeout=5))
    speak = await ws.receive_json()
    audio = await client.get(speak["url"])
    assert audio.headers["Content-Type"] == "audio/wav"
    await ws.send_json({"type": "played", "id": speak["id"]})
    assert await play is True
    await ws.close()


async def test_play_without_browser_returns_false():
    hub = UIHub()
    assert await hub.play(b"x", timeout=0.1) is False


async def test_set_state_rejects_unknown_state():
    with pytest.raises(ValueError):
        await UIHub().set_state("dancing")


async def test_play_returns_false_when_stopped_or_disconnected(client):
    hub = client.hub
    ws = await client.ws_connect("/ws")
    await ws.receive_json()

    play = asyncio.create_task(hub.play(b"a", timeout=5))
    assert (await ws.receive_json())["type"] == "speak"
    await hub.stop_audio()
    assert await play is False

    play = asyncio.create_task(hub.play(b"b", timeout=5))
    assert (await ws.receive_json())["type"] == "stop_audio"
    assert (await ws.receive_json())["type"] == "speak"
    await ws.close()
    assert await play is False


async def test_clip_ids_are_not_guessable(client):
    hub = client.hub
    ws = await client.ws_connect("/ws")
    await ws.receive_json()
    play = asyncio.create_task(hub.play(b"a", timeout=5))
    speak = await ws.receive_json()
    assert len(speak["id"]) >= 16 and speak["id"] != "1"
    await hub.stop_audio()
    await play
    await ws.close()


async def test_websocket_rejects_foreign_origin(client):
    port = client.server.port
    with pytest.raises(WSServerHandshakeError) as err:
        await client.ws_connect("/ws", headers={"Origin": "https://evil.example"})
    assert err.value.status == 403
    with pytest.raises(WSServerHandshakeError):
        await client.ws_connect("/ws", headers={"Origin": f"http://127.0.0.1:{port + 1}"})
    ws = await client.ws_connect("/ws", headers={"Origin": f"http://127.0.0.1:{port}"})
    assert (await ws.receive_json())["type"] == "state"
    await ws.close()


async def test_rejects_foreign_host_header(client):
    resp = await client.get("/health", headers={"Host": "evil.example:8765"})
    assert resp.status == 403
    resp = await client.get("/health", headers={"Host": f"localhost:{client.server.port}"})
    assert resp.status == 200


def test_host_and_origin_helpers():
    assert is_loopback_host("127.0.0.1:8765")
    assert is_loopback_host("localhost")
    assert is_loopback_host("[::1]:8765")
    assert not is_loopback_host("arvex.evil.example:8765")
    assert not is_loopback_host("")
    assert is_allowed_origin(None, "127.0.0.1:8765")
    assert is_allowed_origin("http://localhost:8765", "localhost:8765")
    assert not is_allowed_origin("http://localhost:8765", "127.0.0.1:8765")
    assert not is_allowed_origin("null", "127.0.0.1:8765")


async def test_each_run_has_its_own_build_id():
    builds = []
    for _ in range(2):
        async with TestClient(TestServer(create_app(UIHub()))) as c:
            ws = await c.ws_connect("/ws")
            builds.append((await ws.receive_json())["build"])
            await ws.close()
    assert builds[0] != builds[1]


# --- the listing images on a side screen (#864) ---

@pytest.fixture
def shop(client, tmp_path):
    root = tmp_path / "shop"
    folder = root / "p" / "listing"
    folder.mkdir(parents=True)
    for name in ("cover", "thumbnail", "preview"):
        (folder / f"{name}.png").write_bytes(b"\x89PNG-" + name.encode())
    (root / "secret.txt").write_text("secret")
    (folder / "listing.json").write_text("{}")
    client.hub.shop_dir, client.hub.shop_root = folder, root.resolve()
    client.hub.shop_view = {"screen": 3, "title": "T", "v": "abc", "images": ["cover", "thumbnail", "preview"]}
    return root


async def test_health_has_no_shop_field_while_hidden(client):
    assert "shop" not in await (await client.get("/health")).json()
    assert (await client.get("/shop/listing/cover")).status == 404


async def test_shown_images_are_served_and_health_lists_them(client, shop):
    assert (await (await client.get("/health")).json())["shop"]["screen"] == 3
    for name in ("cover", "thumbnail", "preview"):
        resp = await client.get(f"/shop/listing/{name}")
        assert resp.status == 200 and resp.content_type == "image/png"
        assert resp.headers["Cache-Control"] == "no-store"
        assert (await resp.read()).endswith(name.encode())


@pytest.mark.parametrize("path", [
    "/shop/listing/../secret.txt", "/shop/listing/%2e%2e/secret.txt", "/shop/listing/cover.png",
    "/shop/listing/cover.png/../x", "/shop/listing/..%5csecret.txt", "/shop/listing/listing.json",
    "/shop/listing/%2e%2e%2fsecret.txt", "/shop/listing/Cover", "/shop/listing/cover%00", "/shop/listing/",
])
async def test_path_tricks_get_404(client, shop, path):
    assert (await client.get(path)).status == 404


async def test_hiding_stops_the_route(client, shop):
    client.hub.shop_view = client.hub.shop_dir = client.hub.shop_root = None
    assert (await client.get("/shop/listing/cover")).status == 404


async def test_a_folder_outside_the_shop_root_is_refused(client, shop, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "cover.png").write_bytes(b"x")
    client.hub.shop_dir = outside
    assert (await client.get("/shop/listing/cover")).status == 404


async def test_a_symlink_out_of_the_root_is_refused(client, shop, tmp_path):
    target = tmp_path / "outside.png"
    target.write_bytes(b"x")
    link = client.hub.shop_dir / "cover.png"
    link.unlink()
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("no symlinks here")
    assert (await client.get("/shop/listing/cover")).status == 404


async def test_a_missing_file_is_404(client, shop):
    (client.hub.shop_dir / "preview.png").unlink()
    assert (await client.get("/shop/listing/preview")).status == 404


async def test_shop_route_rejects_a_foreign_host(client, shop):
    resp = await client.get("/shop/listing/cover", headers={"Host": "evil.example:8765"})
    assert resp.status == 403
