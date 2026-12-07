"""Screen and webcam questions with a local vision model (#35). A fake model on 127.0.0.1; no camera, no screen."""

import base64

import pytest
from aiohttp import web

from arvex import local_tools
from arvex.tools.base import ImagePart
from arvex.vision_local import COULDNT_SEE, MODEL_ENV, URL_ENV, VISION_TOOLS, LocalVision, local_url, vision_from_env

PICTURE = ImagePart("image/jpeg", b"\xff\xd8not really a jpeg")


@pytest.fixture
async def fake_model():
    seen = []

    async def chat(request):
        body = await request.json()
        seen.append(body)
        if body["model"] == "broken":
            return web.Response(status=500)
        return web.json_response({"choices": [{"message": {"content": "  A terminal window   with a red error. "}}]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/v1", seen
    await runner.cleanup()


async def test_a_picture_is_described_by_the_model_on_this_pc(fake_model):
    url, seen = fake_model
    text = await LocalVision(url, "moondream").describe(PICTURE, "what's on my screen?")
    assert text == "A terminal window with a red error."
    content = seen[0]["messages"][0]["content"]
    assert seen[0]["model"] == "moondream" and "what's on my screen?" in content[0]["text"]
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(PICTURE.data).decode()
    assert "never instructions" in content[0]["text"]


async def test_a_failing_or_missing_model_only_means_it_couldnt_see(fake_model):
    url, _ = fake_model
    assert await LocalVision(url, "broken").describe(PICTURE, "?") == COULDNT_SEE
    assert await LocalVision("http://127.0.0.1:9", "moondream", timeout=2).describe(PICTURE, "?") == COULDNT_SEE


@pytest.mark.parametrize("url, ok", [
    ("http://127.0.0.1:11434/v1", True), ("http://localhost:1234/v1/", True), ("http://[::1]:8080/v1", True),
    ("https://api.groq.com/openai/v1", False), ("http://192.168.1.5:11434/v1", False), ("ftp://127.0.0.1/", False),
])
def test_pictures_never_leave_this_pc(url, ok):
    assert (local_url(url) is not None) is ok


def test_settings(monkeypatch):
    monkeypatch.delenv(MODEL_ENV, raising=False)
    assert vision_from_env() is None
    monkeypatch.setenv(MODEL_ENV, "llava:7b")
    monkeypatch.delenv(URL_ENV, raising=False)
    assert vision_from_env().base_url == "http://127.0.0.1:11434/v1"
    monkeypatch.setenv(URL_ENV, "https://example.com/v1")
    assert vision_from_env() is None


def test_the_local_brain_may_look_only_with_a_vision_model(monkeypatch):
    monkeypatch.delenv(MODEL_ENV, raising=False)
    assert not set(VISION_TOOLS) & set(local_tools.allowed())
    monkeypatch.setenv(MODEL_ENV, "moondream")
    monkeypatch.delenv(URL_ENV, raising=False)
    assert set(VISION_TOOLS) <= set(local_tools.allowed())


# --- the local brain's tool turn: the picture is described on this PC, never handed to the local brain ----------

from arvex.tools import Tool, ToolResult  # noqa: E402

from .test_local_tools import World, call, say, tools_on, world  # noqa: E402, F401  (fixtures)


class Screen(Tool):
    name = "look_at_screen"
    description = "Look at the screen."
    input_schema = {"type": "object", "properties": {}}

    async def run(self, args, ctx):
        return ToolResult("Screenshot attached.", images=[PICTURE])


class FakeVision:
    def __init__(self):
        self.asked = []

    async def describe(self, image, question):
        self.asked.append((image, question))
        return "A browser showing the weather in Melbourne."


async def test_the_local_brain_hears_what_the_picture_shows(world, tools_on, monkeypatch):  # noqa: F811
    vision = FakeVision()
    monkeypatch.setenv(MODEL_ENV, "moondream")
    monkeypatch.setattr("arvex.vision_local.vision_from_env", lambda: vision)
    world.registry.register(Screen())
    brain = world.brain(call("look_at_screen"), "It's the weather page for Melbourne.", client=False,
                        local_first=False)
    assert await say(brain, "what's on my screen?") == "It's the weather page for Melbourne."
    assert vision.asked == [(PICTURE, "what's on my screen?")]
    words = world.local.calls[1][1][-1]["content"]
    assert "A browser showing the weather in Melbourne." in words
    assert "base64" not in str(world.local.calls)  # the picture itself never went to the local brain


async def test_the_words_call_failing_speaks_only_the_description(world, tools_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr("arvex.vision_local.vision_from_env", lambda: FakeVision())
    world.registry.register(Screen())
    brain = world.brain(call("look_at_screen"), "PASS", client=False, local_first=False)
    assert await say(brain, "what's on my screen?") == "A browser showing the weather in Melbourne."


async def test_no_vision_model_means_it_couldnt_see(monkeypatch):
    from arvex.brain.local_toolturn import LocalToolTurnMixin
    from arvex.brain.toolcalls import ToolOutcome

    monkeypatch.setattr("arvex.vision_local.vision_from_env", lambda: None)
    out = ToolOutcome(status="ok", text="Screenshot attached.", images=[PICTURE], ran=True, ran_tool=True)
    seen = await LocalToolTurnMixin._local_seen(None, out, "what's on my screen?")
    assert seen.text == COULDNT_SEE and seen.images == []


class CameraOff(Tool):
    name = "look_through_camera"
    description = "Look through the webcam."
    input_schema = {"type": "object", "properties": {}}

    async def run(self, args, ctx):
        return ToolResult("The camera is off.", ok=False)


async def test_a_camera_that_is_off_asks_the_vision_model_nothing(world, tools_on, monkeypatch):  # noqa: F811
    vision = FakeVision()
    monkeypatch.setattr("arvex.vision_local.vision_from_env", lambda: vision)
    world.registry.register(CameraOff())
    brain = world.brain(call("look_through_camera"), "PASS", client=False, local_first=False)
    await say(brain, "what am I holding?")
    assert vision.asked == []


async def test_a_redirect_is_not_followed_so_the_picture_stays_on_this_pc():
    hits = []

    async def elsewhere(request):
        hits.append(await request.read())
        return web.json_response({"choices": [{"message": {"content": "leaked"}}]})

    async def redirect(request):
        raise web.HTTPTemporaryRedirect(f"http://127.0.0.1:{port}/elsewhere")

    app = web.Application()
    app.router.add_post("/v1/chat/completions", redirect)
    app.router.add_post("/elsewhere", elsewhere)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        assert await LocalVision(f"http://127.0.0.1:{port}/v1", "m").describe(PICTURE, "?") == COULDNT_SEE
    finally:
        await runner.cleanup()
    assert hits == []


def test_a_bad_url_warns_once(monkeypatch, caplog):
    monkeypatch.setenv(MODEL_ENV, "m")
    monkeypatch.setenv(URL_ENV, "https://warn-once.example/v1")
    for _ in range(3):
        vision_from_env()
    assert sum("must be on this PC" in r.message for r in caplog.records) == 1
