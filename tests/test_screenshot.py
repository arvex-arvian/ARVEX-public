import base64
import datetime as dt

import pytest

from arvex.assistant import Assistant
from arvex.brain import MAX_IMAGE_B64_CHARS, Brain
from arvex.commands import screenshot_command, screenshot_reply
from arvex.monitors import Monitor
from arvex.tools import ToolContext, ToolRegistry, wrap_untrusted
from arvex.tools.screenshot import CaptureError, ScreenshotPrefs, ScreenshotTool, pick_screen

from .fakes import FakeBrain, FakeClient, FakeSynth, RecordingHub, tool_round, tool_use

NOW = dt.datetime(2026, 10, 25, 9, 30)
JPEG = b"\xff\xd8fake-jpeg\xff\xd9"


class FakeCapture:
    def __init__(self, data=JPEG, error=None):
        self.data = data
        self.error = error
        self.calls = 0
        self.regions = []

    def grab(self, region=None):
        self.calls += 1
        self.regions.append(region)
        if self.error:
            raise self.error
        return self.data


def build(capture, prefs=None, replies=()):
    registry = ToolRegistry()
    registry.register(ScreenshotTool(capture, prefs))
    events = []

    async def notify(message):
        events.append(message)

    client = FakeClient(list(replies))
    return client, Brain(client, model="claude-opus-5-5", tools=registry, notify=notify), events


async def run(brain, text="what's on my screen?"):
    return "".join([d async for d in brain.reply(text, now=NOW)])


async def test_no_capture_when_claude_never_calls_the_tool(tmp_path):
    capture = FakeCapture()
    _, brain, events = build(capture, ScreenshotPrefs(True, tmp_path), replies=[["Hello."], ["Hi again."]])
    await run(brain, "hello")
    await run(brain, "how are you?")
    assert capture.calls == 0
    assert events == []
    assert list(tmp_path.iterdir()) == []


async def test_image_goes_to_claude_in_the_tool_result_and_not_into_history():
    capture = FakeCapture()
    client, brain, events = build(
        capture, replies=[tool_round(tool_use("t1", "look_at_screen")), ["A module error, sir."]])
    assert await run(brain) == "A module error, sir."

    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1" and not result["is_error"]
    text, image = result["content"]
    assert text["type"] == "text"
    assert image == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.b64encode(JPEG).decode()}}
    assert all(isinstance(m["content"], str) for m in brain.history)
    assert capture.calls == 1
    assert events == [{"type": "capture"}]


async def test_nothing_is_written_when_saving_is_off(tmp_path):
    folder = tmp_path / "shots"
    _, brain, _ = build(FakeCapture(), ScreenshotPrefs(False, folder),
                        replies=[tool_round(tool_use("t1", "look_at_screen")), ["Done."]])
    await run(brain)
    assert not folder.exists()


async def test_screenshot_is_saved_when_saving_is_on(tmp_path):
    folder = tmp_path / "shots"
    _, brain, _ = build(FakeCapture(), ScreenshotPrefs(True, folder),
                        replies=[tool_round(tool_use("t1", "look_at_screen")), ["Done."]])
    await run(brain)
    assert [p.read_bytes() for p in folder.iterdir()] == [JPEG]


async def test_capture_failure_is_an_error_result_and_no_flash(tmp_path):
    capture = FakeCapture(error=CaptureError("no display"))
    client, brain, events = build(
        capture, ScreenshotPrefs(True, tmp_path),
        replies=[tool_round(tool_use("t1", "look_at_screen")), ["I couldn't get a look, sir."]])
    assert await run(brain) == "I couldn't get a look, sir."
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"]
    assert result["content"] == wrap_untrusted("couldn't capture the screen", "look_at_screen")  # screen text is data
    assert events == [] and list(tmp_path.iterdir()) == []


async def test_oversized_image_becomes_an_error_result():
    big = b"\0" * (MAX_IMAGE_B64_CHARS)
    client, brain, _ = build(FakeCapture(big),
                             replies=[tool_round(tool_use("t1", "look_at_screen")), ["Sorry."]])
    await run(brain)
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and result["content"] == "Error: image too large"


async def test_a_cancelled_call_does_not_capture():
    capture = FakeCapture()
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await ScreenshotTool(capture).run({}, ctx)
    assert not result.ok and capture.calls == 0


async def test_a_broken_face_does_not_stop_the_screenshot():
    async def broken(message):
        raise RuntimeError("face gone")

    result = await ScreenshotTool(FakeCapture()).run({}, ToolContext(notify=broken))
    assert result.ok and result.images[0].data == JPEG


@pytest.mark.parametrize("text,action", [
    ("Save my screenshots", "on"),
    ("ARVEX, start saving screenshots", "on"),
    ("Stop saving screenshots", "off"),
    ("Don't save screenshots", "off"),
    ("Never save my screenshots", "off"),
    ("Save this screenshot", None),
    ("Keep a screenshot of this", None),
    ("Are you saving screenshots?", "ask"),
    ("What's on my screen?", None),
    ("Why do you save screenshots?", None),
    ("Take a screenshot and save the error message to a file for later", None),
])
def test_screenshot_commands(text, action):
    assert screenshot_command(text) == action


def test_replies_name_the_setting():
    assert "screenshots folder" in screenshot_reply("on", True)
    assert screenshot_reply("off", False) == "Done. I won't keep any screenshots."


async def test_voice_command_flips_the_setting_without_asking_claude():
    prefs = ScreenshotPrefs()
    brain = FakeBrain()
    synth = FakeSynth()
    assistant = Assistant(RecordingHub(), brain, synth, follow_up_seconds=0, screenshot_prefs=prefs)
    spoken = [d async for d in assistant._reply("Save my screenshots")]
    assert prefs.save and brain.prompts == [] and "screenshots folder" in "".join(spoken)
    spoken = [d async for d in assistant._reply("Stop saving screenshots")]
    assert not prefs.save and "".join(spoken) == "Done. I won't keep any screenshots."


# ---------------------------------------------------------------- the right screen (#239)

SCREENS = [Monitor(1, -1920, 0, 1920, 1080), Monitor(2, 0, 0, 2560, 1440, primary=True),
           Monitor(3, 2560, 0, 1080, 1920), Monitor(4, 0, 1440, 2560, 1440)]


def tool(capture, front=None, screens=SCREENS, face=2):
    return ScreenshotTool(capture, screens=lambda: list(screens), front=lambda: front, face_screen=face)


async def test_a_named_screen_is_the_one_captured():
    capture = FakeCapture()
    result = await tool(capture).run({"screen": 3}, ToolContext())
    assert result.ok and capture.regions == [(2560, 0, 1080, 1920)]
    assert result.text.startswith("Screenshot of screen 3 attached.")


async def test_a_screen_that_isnt_there_is_said_and_nothing_is_captured():
    capture = FakeCapture()
    result = await tool(capture).run({"screen": 7}, ToolContext())
    assert not result.ok and result.text == "I only see screens 1 to 4." and capture.calls == 0
    for bad in ("3", True, 2.5):
        assert not (await tool(capture).run({"screen": bad}, ToolContext())).ok
    blind = await tool(capture, screens=[]).run({"screen": 1}, ToolContext())
    assert not blind.ok and capture.calls == 0


async def test_by_default_the_screen_with_the_window_being_used():
    capture = FakeCapture()
    result = await tool(capture, front=(-1800, 100, -900, 900)).run({}, ToolContext())
    assert capture.regions == [(-1920, 0, 1920, 1080)] and "screen 1" in result.text


def test_the_face_screen_or_no_front_window_means_the_main_display():
    main = SCREENS[1]
    assert pick_screen(SCREENS, None, (100, 100, 900, 900), face=2) is main  # that's the face screen
    assert pick_screen(SCREENS, None, None, face=2) is main
    assert pick_screen(SCREENS, None, (99000, 0, 99100, 100), face=2) is main  # off every screen
    assert pick_screen(SCREENS, None, (100, 1500, 900, 2500), face=2).number == 4
    assert pick_screen([], None, (0, 0, 10, 10), face=2) is None  # layout unknown: the primary


async def test_unknown_layout_or_one_screen_captures_the_primary_as_before():
    capture = FakeCapture()
    result = await ScreenshotTool(capture).run({}, ToolContext())
    assert capture.regions == [None] and result.text.startswith("Screenshot of the primary screen attached.")
    one = await tool(capture, screens=SCREENS[1:2]).run({}, ToolContext())
    assert one.text.startswith("Screenshot of the primary screen attached.")


async def test_a_broken_layout_read_falls_back_to_the_primary():
    def broken():
        raise OSError("no")

    capture = FakeCapture()
    result = await ScreenshotTool(capture, screens=broken).run({}, ToolContext())
    assert result.ok and capture.regions == [None]
