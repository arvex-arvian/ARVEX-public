"""Meeting-notes session: voice commands, state, timers. Fake STT, fake clock, no real waiting."""

import asyncio
import time

import pytest

from arvex import assistant as assistant_module
from arvex.assistant import Assistant, Event
from arvex.commands import notes_command
from arvex.config import Settings
from arvex.hub import STATES
from arvex.notes.session import NOTES_SILENCE_SECONDS, NotesSession

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(assistant_module, "NOTES_POLL_SECONDS", 0.01)


@pytest.fixture
async def office():
    tasks = []

    def start(**kwargs):
        hub, brain, synth, clock = RecordingHub(), FakeBrain("Claude answer."), FakeSynth(), Clock()
        kwargs.setdefault("follow_up_seconds", 0)
        assistant = Assistant(hub, brain, synth, clock=clock, **kwargs)
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant, hub, brain, synth, clock

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def wake(assistant, text):
    assistant.events.put_nowait(Event("wake", text))


async def settled(hub, state, spoken, synth):
    await wait_for(lambda: hub.state == state and len(synth.texts) >= spoken)


async def start_session(office, **kwargs):
    assistant, hub, brain, synth, clock = office(**kwargs)
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await settled(hub, "notes", 1, synth)
    return assistant, hub, brain, synth, clock


# --- parsing -----------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "take notes", "Arvex, take notes.", "start taking notes", "start meeting notes", "record this meeting",
])
def test_start_phrases(text):
    assert notes_command(text) == ("start", "")


def test_start_with_topic_is_cleaned():
    assert notes_command("ARVEX, take notes for my standup.") == ("start", "my standup")
    assert notes_command("take notes on one two three four five six seven") == ("start", "one two three four five six")
    assert notes_command("take notes for ../../x") == ("start", "")
    assert notes_command("take notes for a b c d e f g h") is None


@pytest.mark.parametrize("text,kind", [
    ("stop taking notes", "stop"), ("Arvex, stop notes", "stop"), ("end the meeting", "stop"),
    ("end meeting notes", "stop"), ("pause notes", "pause"), ("pause the notes", "pause"),
    ("resume notes", "resume"), ("continue notes", "resume"), ("resume taking notes", "resume"),
])
def test_other_phrases(text, kind):
    assert notes_command(text) == (kind, "")


@pytest.mark.parametrize("text", [
    "what are notes?", "did you take notes yesterday?", "I need to take notes later", "show me my notes",
    "that's all", "we're done", "stop", "stop the build", "pause", "pause the music", "resume", "resume the build",
    "", "how do I take notes",
])
def test_not_commands(text):
    assert notes_command(text) is None


# --- session clocks ----------------------------------------------------------
def test_session_clocks():
    clock = Clock()
    session = NotesSession("", 3600, clock)
    clock.now += NOTES_SILENCE_SECONDS - 1
    assert session.expired() is None
    session.heard()
    clock.now += NOTES_SILENCE_SECONDS - 1
    assert session.expired() is None
    clock.now += 1
    assert session.expired() == "silence"


def test_pause_stops_quiet_clock_but_not_time_limit():
    clock = Clock()
    session = NotesSession("", 3600, clock)
    session.pause()
    clock.now += 3000
    assert session.expired() is None
    session.resume()
    clock.now += 100
    assert session.expired() is None  # quiet clock restarted at resume
    clock.now += 500
    assert session.expired() == "time_limit"


# --- the assistant -----------------------------------------------------------
async def test_start_stop_by_voice(office):
    assistant, hub, brain, synth, _ = await start_session(office)
    assert synth.texts == ["Taking notes now."]
    assert hub.notes_active
    assert {"type": "state", "state": "notes", "detail": ""} in hub.sent
    wake(assistant, "stop notes")
    await settled(hub, "idle", 2, synth)
    assert synth.texts[-1] == "Stopped taking notes."
    assert not hub.notes_active and assistant.notes is None
    assert brain.prompts == []


async def test_named_start(office):
    assistant, hub, _, synth, _ = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes for my standup")
    await settled(hub, "notes", 1, synth)
    assert synth.texts == ["Taking notes on my standup."]
    assert assistant.notes.topic == "my standup"


async def test_odd_topic_is_not_spoken(office):
    assistant, hub, _, synth, _ = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes for ../../x")
    await settled(hub, "notes", 1, synth)
    assert synth.texts == ["Taking notes now."]
    assert assistant.notes.topic == ""


async def test_question_in_notes_is_ignored(office):
    assistant, hub, brain, synth, _ = await start_session(office)
    wake(assistant, "what's the weather?")
    assistant.ask("hello there")
    wake(assistant, "that's all")
    wake(assistant, "stop")
    await asyncio.sleep(0.1)
    assert brain.prompts == []
    assert synth.texts == ["Taking notes now."]
    assert hub.state == "notes" and assistant.notes is not None


async def test_pause_and_resume(office):
    assistant, hub, _, synth, clock = await start_session(office)
    wake(assistant, "pause notes")
    await settled(hub, "notes", 2, synth)
    assert synth.texts[-1] == "Paused."
    assert hub.detail == "paused"
    clock.now += NOTES_SILENCE_SECONDS * 3 - 1  # long quiet while paused, under the 60 minute limit
    await asyncio.sleep(0.1)
    assert assistant.notes is not None
    wake(assistant, "resume notes")
    await wait_for(lambda: synth.texts[-1:] == ["Notes resumed."] and hub.detail == "" and hub.state == "notes")
    assert not assistant.notes.paused


async def test_awkward_requests(office):
    assistant, hub, brain, synth, _ = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "stop notes")
    await wait_for(lambda: synth.texts == ["I'm not taking notes."])
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await settled(hub, "notes", 2, synth)
    wake(assistant, "take notes")
    await wait_for(lambda: synth.texts[-1:] == ["Already taking notes."] and hub.state == "notes")
    wake(assistant, "resume notes")
    await wait_for(lambda: synth.texts[-1:] == ["Notes are already running."] and hub.state == "notes")
    wake(assistant, "pause notes")
    await wait_for(lambda: synth.texts[-1:] == ["Paused."] and hub.detail == "paused")
    wake(assistant, "pause notes")
    await wait_for(lambda: synth.texts[-1:] == ["Already paused."] and hub.detail == "paused")
    assert brain.prompts == []


async def test_mention_only_goes_to_claude(office):
    assistant, hub, brain, synth, _ = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "did you take notes yesterday?")
    await wait_for(lambda: brain.prompts == ["did you take notes yesterday?"])
    assert assistant.notes is None


async def test_max_time_stop(office):
    assistant, hub, _, synth, clock = await start_session(office, notes_max_seconds=1800)
    clock.now += 1800
    await settled(hub, "idle", 2, synth)
    assert synth.texts[-1] == "Stopped taking notes, the time limit was reached."
    assert assistant.notes is None


async def test_time_limit_runs_while_paused(office):
    assistant, hub, _, synth, clock = await start_session(office, notes_max_seconds=1800)
    wake(assistant, "pause notes")
    await settled(hub, "notes", 2, synth)
    clock.now += 1800
    await settled(hub, "idle", 3, synth)
    assert synth.texts[-1] == "Stopped taking notes, the time limit was reached."


async def test_silence_stop(office):
    assistant, hub, _, synth, clock = await start_session(office)
    clock.now += NOTES_SILENCE_SECONDS
    await settled(hub, "idle", 2, synth)
    assert synth.texts[-1] == "Stopped taking notes, it was quiet for ten minutes."


async def test_hotkeys(office):
    assistant, hub, brain, synth, _ = office()
    await wait_for(lambda: hub.state == "idle")
    assistant.toggle_notes()
    await settled(hub, "notes", 1, synth)
    assert synth.texts == ["Taking notes now."]
    assistant.toggle_notes()
    await settled(hub, "idle", 2, synth)
    assert synth.texts[-1] == "Stopped taking notes."
    assistant.toggle_notes()
    await settled(hub, "notes", 3, synth)
    assistant.trigger()  # the main hotkey also stops a session
    await settled(hub, "idle", 4, synth)
    assert synth.texts[-1] == "Stopped taking notes."
    assert brain.prompts == []


async def test_notes_off(office):
    assistant, hub, _, synth, _ = office(notes_enabled=False)
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await wait_for(lambda: synth.texts == ["Notes are switched off."])
    assistant.toggle_notes()
    await wait_for(lambda: len(synth.texts) == 2)
    assert synth.texts[-1] == "Notes are switched off."
    assert assistant.notes is None and "notes" not in hub.states()


# --- the sign on the face ----------------------------------------------------
def test_session_elapsed_leaves_out_pauses():
    clock = Clock()
    session = NotesSession("", 3600, clock)
    clock.now += 100
    session.pause()
    clock.now += 500
    assert session.elapsed() == 100  # frozen while paused
    session.pause()  # a second pause does not move the pause start
    session.resume()
    clock.now += 20
    assert session.elapsed() == 120


def notes_messages(hub):
    return [m for m in hub.sent if m["type"] == "notes"]


async def test_notes_messages_for_start_pause_resume_stop(office):
    assistant, hub, _, synth, clock = await start_session(office)
    start = notes_messages(hub)[-1]
    assert start["active"] and not start["paused"] and start["elapsed_s"] == 0
    assert abs(start["started_at"] - time.time()) < 5  # epoch seconds, not the monotonic clock
    clock.now += 60
    wake(assistant, "pause notes")
    await settled(hub, "notes", 2, synth)
    paused = notes_messages(hub)[-1]
    assert paused["paused"] and paused["elapsed_s"] == 60 and hub.notes == {k: paused[k] for k in hub.notes}
    clock.now += 300
    wake(assistant, "resume notes")
    await wait_for(lambda: synth.texts[-1:] == ["Notes resumed."] and not hub.notes["paused"])
    resumed = notes_messages(hub)[-1]
    assert resumed["elapsed_s"] == 60  # carries on from the same time
    assert abs(resumed["started_at"] - (time.time() - 60)) < 5  # now - started_at is the 60 s recorded
    wake(assistant, "stop notes")
    await settled(hub, "idle", 3, synth)
    assert notes_messages(hub)[-1] == {"type": "notes", "active": False}
    assert hub.notes is None


async def test_sign_stays_while_arvex_speaks_its_lines(office):
    assistant, hub, _, synth, _ = await start_session(office)
    wake(assistant, "pause notes")
    await settled(hub, "notes", 2, synth)
    wake(assistant, "stop notes")
    await settled(hub, "idle", 3, synth)
    sent = hub.sent
    last_off = max(i for i, m in enumerate(sent) if m == {"type": "notes", "active": False})
    last_speaking = max(i for i, m in enumerate(sent) if m.get("state") == "speaking")
    assert last_speaking < last_off  # the stop line is spoken before the sign goes
    assert [m for m in sent[:last_off] if m["type"] == "notes" and not m["active"]] == []


@pytest.mark.parametrize("seconds", [1800, NOTES_SILENCE_SECONDS])
async def test_sign_clears_on_time_limit_and_silence(office, seconds):
    assistant, hub, _, synth, clock = await start_session(office, notes_max_seconds=1800)
    clock.now += seconds
    await settled(hub, "idle", 2, synth)
    assert notes_messages(hub)[-1] == {"type": "notes", "active": False}


async def test_sign_clears_on_hotkey(office):
    assistant, hub, _, synth, _ = await start_session(office)
    assistant.toggle_notes()
    await settled(hub, "idle", 2, synth)
    assert notes_messages(hub)[-1] == {"type": "notes", "active": False}


async def test_start_shows_one_desktop_popup(office):
    class Notifier:
        def __init__(self):
            self.sent = []

        async def send_to(self, name, text):
            self.sent.append((name, text))
            return "sent"

    assistant, hub, _, synth, _ = office()
    assistant.skill_context.notifier = notifier = Notifier()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await settled(hub, "notes", 1, synth)
    assert notifier.sent == [("desktop", "ARVEX is taking notes")]


async def test_failing_popup_does_not_stop_notes(office):
    class Broken:
        async def send_to(self, name, text):
            raise RuntimeError("no toast")

    assistant, hub, _, synth, _ = office()
    assistant.skill_context.notifier = Broken()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "take notes")
    await settled(hub, "notes", 1, synth)
    assert assistant.notes is not None and hub.notes_active


def test_notes_is_a_known_state():
    assert "notes" in STATES


def test_notes_settings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("ARVEX_NOTES", "0")
    monkeypatch.setenv("ARVEX_NOTES_MAX_MINUTES", "30")
    settings = Settings.from_env(env_file=None)
    assert settings.notes_enabled is False and settings.notes_max_minutes == 30
    monkeypatch.setenv("ARVEX_NOTES_MAX_MINUTES", "0")
    with pytest.raises(ValueError):
        Settings.from_env(env_file=None)


async def test_kill_switch_and_resume_work_during_notes(office):
    from arvex.commands import ALREADY_ON_REPLY, RESUMED_REPLY, STOPPED_IDLE_REPLY

    assistant, hub, brain, synth, clock = await start_session(office)
    assistant.stop_everything()  # the stop hotkey or the face's Stop button
    await wait_for(lambda: " ".join(synth.texts).endswith(STOPPED_IDLE_REPLY))  # a sentence at a time
    assert assistant.pause.paused and assistant.notes is not None  # notes keep running
    assistant.resume_tools()
    await wait_for(lambda: " ".join(synth.texts).endswith(RESUMED_REPLY))
    assert not assistant.pause.paused
    wake(assistant, "emergency stop")  # said with the wake word while notes run
    await wait_for(lambda: assistant.pause.paused)
    wake(assistant, "resume tools")
    await wait_for(lambda: not assistant.pause.paused)
    assistant.resume_tools()
    await wait_for(lambda: " ".join(synth.texts).endswith(ALREADY_ON_REPLY))
    assert assistant.notes is not None and brain.prompts == []
