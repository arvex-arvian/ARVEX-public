import asyncio
import sys
import types

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.assistant import Assistant, Event
from arvex.brain import Brain
from arvex.commands import stop_command
from arvex.hotkey import register_hotkey
from arvex.hub import UIHub
from arvex.jobs import CANCELLED, RUNNING, JobManager
from arvex.pause import ToolPause, ToolsPaused
from arvex.server import create_app
from arvex.tools import Tier, Tool, ToolRegistry, ToolResult

from .fakes import FakeBrain, FakeClient, FakeSynth, RecordingHub, tool_round, tool_use


async def wait_until(check, timeout=3.0):
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)


def spoken(synth):
    return " ".join(synth.texts)  # replies are spoken a sentence at a time


async def sleep_forever():
    await asyncio.sleep(3600)


class Echo(Tool):
    name = "echo"
    description = "Echo a word."
    input_schema = {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]}
    tier = Tier.SAFE

    def __init__(self):
        self.calls = []

    async def run(self, args, ctx):
        self.calls.append(args)
        return ToolResult("echo " + args["word"])


def make_brain(replies, pause):
    registry = ToolRegistry()
    echo = Echo()
    registry.register(echo)
    client = FakeClient(replies)
    return client, echo, Brain(client, model="claude-opus-5-5", tools=registry, pause=pause)


async def say(brain, text="Hi"):
    return "".join([part async for part in brain.reply(text)])


# --- the switch itself ----------------------------------------------------
def test_pause_starts_off_and_is_idempotent():
    pause = ToolPause()
    assert not pause.paused
    pause.check()  # does not raise
    assert pause.pause() is True
    assert pause.pause() is False  # twice is harmless
    with pytest.raises(ToolsPaused):
        pause.check()
    assert pause.resume() is True
    assert pause.resume() is False
    pause.check()


# --- brain ----------------------------------------------------------------
async def test_tool_call_is_refused_while_paused_and_allowed_after_resume():
    pause = ToolPause()
    pause.pause()
    client, echo, brain = make_brain(
        [tool_round(tool_use("t1", "echo", word="hi")), ["Tools are paused."],
         tool_round(tool_use("t2", "echo", word="again")), ["It said again."]], pause)
    assert await say(brain) == "Tools are paused."
    assert echo.calls == []  # tool.run was never reached
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "tools are paused" in result["content"]

    pause.resume()
    assert await say(brain) == "It said again."
    assert echo.calls == [{"word": "again"}]


async def test_plain_conversation_still_works_while_paused():
    pause = ToolPause()
    pause.pause()
    _, echo, brain = make_brain([["Quite well, thank you."]], pause)
    assert await say(brain) == "Quite well, thank you."
    assert echo.calls == []


# --- jobs -----------------------------------------------------------------
async def test_new_jobs_are_refused_while_paused():
    pause = ToolPause()
    manager = JobManager(pause=pause)
    pause.pause()
    with pytest.raises(ToolsPaused):
        manager.start_task("build", sleep_forever)
    with pytest.raises(ToolsPaused):
        manager.start_command("build", [sys.executable, "-c", "pass"])
    assert manager.list() == []
    pause.resume()
    job_id = manager.start_task("build", sleep_forever)
    assert manager.get(job_id).status == RUNNING
    await manager.close()


async def test_cancel_all_stops_every_running_job():
    manager = JobManager()
    ids = [manager.start_task("one", sleep_forever), manager.start_task("two", sleep_forever)]
    assert await manager.cancel_all() == 2
    assert [manager.get(i).status for i in ids] == [CANCELLED, CANCELLED]
    assert await manager.cancel_all() == 0


# --- voice phrases --------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Stop everything", "stop everything.", "ARVEX, stop everything", "Emergency stop!", "ARVEX stop",
    "Hey Arvex, stop", "please stop everything",
])
def test_stop_phrases(text):
    assert stop_command(text) == "stop"


@pytest.mark.parametrize("text", ["resume", "Resume tools.", "ARVEX, resume", "carry on with tools"])
def test_resume_phrases(text):
    assert stop_command(text) == "resume"


@pytest.mark.parametrize("text", [
    "stop", "Stop.", "stop talking", "resume my music playlist", "Please don't stop everything I do", "",
    "what time is it",
])
def test_other_phrases_are_not_the_kill_switch(text):
    assert stop_command(text) is None


async def test_voice_stop_cancels_jobs_pauses_and_confirms_then_resume():
    pause = ToolPause()
    manager = JobManager(pause=pause)
    job_id = manager.start_task("build", sleep_forever)
    hub, synth, brain = RecordingHub(), FakeSynth(), FakeBrain("Claude should not be asked.")
    assistant = Assistant(hub, brain, synth, follow_up_seconds=0, jobs=manager, pause=pause)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.ask("Stop everything")
        await wait_until(lambda: "Stopped. Tools are paused until you say resume." in spoken(synth))
        assert pause.paused and manager.get(job_id).status == CANCELLED
        assert hub.paused and {"type": "paused", "paused": True} in hub.sent

        assistant.ask("emergency stop")  # twice is harmless, and says so with nothing running
        await wait_until(lambda: "Nothing was running. Tools are paused until you say resume." in spoken(synth))
        assert pause.paused

        assistant.ask("resume tools")
        await wait_until(lambda: "Tools are back on." in spoken(synth))
        assert not pause.paused and not hub.paused
        assistant.ask("resume")
        await wait_until(lambda: "Tools were already on." in spoken(synth))
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await manager.close()
    assert brain.prompts == []  # handled locally, never sent to Claude


async def test_arvex_stop_via_wake_word_is_the_kill_switch():
    pause = ToolPause()
    synth = FakeSynth()
    assistant = Assistant(RecordingHub(), FakeBrain(), synth, follow_up_seconds=0, pause=pause)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.events.put_nowait(Event("wake", "stop"))
        await wait_until(lambda: "until you say resume." in spoken(synth))
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
    assert pause.paused
    assert spoken(synth) == "Nothing was running. Tools are paused until you say resume."


async def test_stop_cuts_in_while_speaking():
    pause = ToolPause()
    manager = JobManager(pause=pause)
    manager.start_task("build", sleep_forever)
    synth = FakeSynth()
    assistant = Assistant(RecordingHub(), FakeBrain("A long answer.", delay=5), synth, follow_up_seconds=0,
                          jobs=manager, pause=pause)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.ask("Tell me a story")
        await asyncio.sleep(0.1)
        assistant.stop_everything()  # hotkey or face button
        await wait_until(lambda: "Stopped. Tools are paused until you say resume." in spoken(synth))
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await manager.close()
    assert pause.paused and not manager.running()


# --- hotkey and websocket -------------------------------------------------
async def test_stop_hotkey_calls_back_on_the_event_loop(monkeypatch):
    registered = {}
    monkeypatch.setitem(sys.modules, "keyboard", types.SimpleNamespace(
        add_hotkey=lambda combo, handler, suppress=False: registered.setdefault(combo, handler) and "h",
        remove_hotkey=lambda handle: None))
    assistant = Assistant(RecordingHub(), FakeBrain(), FakeSynth())
    register_hotkey("ctrl+alt+esc", assistant.stop_everything, asyncio.get_running_loop())
    registered["ctrl+alt+esc"]()
    event = await asyncio.wait_for(assistant.events.get(), 1)
    assert (event.kind, event.text) == ("ask", "emergency stop")


async def test_websocket_stop_and_resume_messages():
    hub = UIHub()
    assistant = Assistant(hub, FakeBrain(), FakeSynth())
    async with TestClient(TestServer(create_app(hub))) as client:
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["paused"] is False
        await ws.send_json({"type": "stop_all"})
        event = await asyncio.wait_for(assistant.events.get(), 2)
        assert (event.kind, event.text) == ("ask", "emergency stop")
        await ws.send_json({"type": "resume"})
        event = await asyncio.wait_for(assistant.events.get(), 2)
        assert (event.kind, event.text) == ("ask", "resume tools")

        await hub.set_paused(True)
        assert await ws.receive_json() == {"type": "paused", "paused": True}
        late = await client.ws_connect("/ws")  # a reloaded face learns the current state
        assert (await late.receive_json())["paused"] is True
        await ws.close()
        await late.close()


def test_paused_brain_sends_no_web_search():
    pause = ToolPause()
    brain = Brain(FakeClient([]), "m", web_search=True, pause=pause)
    assert any(t["name"] == "web_search" for t in brain._request([])["tools"])
    pause.pause()
    assert "tools" not in brain._request([])
    pause.resume()
    assert any(t["name"] == "web_search" for t in brain._request([])["tools"])


async def test_the_kill_switch_marks_the_run_so_the_starter_keeps_it_closed(monkeypatch):
    """G#416: "ARVEX, stop" is recorded for the starter, and "resume" takes it back."""
    from arvex import lifeline

    marks = []
    monkeypatch.setattr(lifeline, "mark_voice_stop", marks.append)
    pause = ToolPause()
    manager = JobManager(pause=pause)
    hub, synth, brain = RecordingHub(), FakeSynth(), FakeBrain("Claude should not be asked.")
    assistant = Assistant(hub, brain, synth, follow_up_seconds=0, jobs=manager, pause=pause)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.ask("emergency stop")
        await wait_until(lambda: marks == [True])
        assistant.ask("resume tools")
        await wait_until(lambda: marks == [True, False])
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await manager.close()
