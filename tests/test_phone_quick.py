"""Phone quick actions (#115): the allow-list, the shot store, the HTTP routes with a fake PC side, the brain's one
tool path as "phone", the busy rule, the "From your phone" question and the screenshot never saved.
No phone, mic, screen or API key."""

import asyncio
import contextlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import phone as phone_module
from arvex.actionlog import ActionLog
from arvex.assistant import Assistant
from arvex.brain import Brain
from arvex.confirm import ASK_CONFIRM, describe_action
from arvex.hub import UIHub
from arvex.pause import ToolPause
from arvex.phone import PhoneDevices, create_phone_app
from arvex.phone_quick import (
    BUSY,
    DECLINED,
    FROM_PHONE,
    NO_ANSWER,
    NOT_ALLOWED,
    PAUSED,
    SHOT_READY,
    VOICE_LOCKED,
    QuickOptions,
    QuickOutcome,
    QuickRequest,
    ShotStore,
    clean_quick,
    reply_for,
    to_tool_call,
)
from arvex.skills.phone import AssistantQuick, PhoneSkill
from arvex.tools import Tier, Tool, ToolRegistry, ToolResult
from arvex.tools.policy import ToolPolicy
from arvex.tools.screenshot import ScreenshotPrefs, ScreenshotTool
from arvex.voiceid import SpeakerCheck, SpeakerResult

from .fakes import FakeBrain, FakeClient, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import FAST_VAD, wait_for

OPTIONS = QuickOptions(apps=["Spotify", "Chrome"], commands=[{"id": "git status", "label": "git status"}],
                       projects=["ARVEX"])


# --- the allow-list ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, want", [
    ({"kind": "open_app", "app": "Spotify"}, ("open_app", {"name": "Spotify"})),
    ({"kind": "run_command", "command": "git status"}, ("run_command", {"command": "git status"})),
    ({"kind": "claude_job", "project": "ARVEX", "task": "fix the  failing\ttest"},
     ("claude_code_task", {"project": "ARVEX", "task": "fix the failing test"})),
    ({"kind": "screenshot"}, ("look_at_screen", {})),
    ({"kind": "lock"}, ("pc_lock", {})),
])
def test_each_kind_maps_to_its_existing_tool(raw, want):
    req = clean_quick(raw, OPTIONS)
    assert req is not None and to_tool_call(req) == want


@pytest.mark.parametrize("raw", [
    None, [], {"kind": "shutdown"}, {"kind": "open_app"}, {"kind": "open_app", "app": "Spotify", "path": "C:\\x"},
    {"kind": "open_app", "app": "C:\\Windows\\System32\\cmd.exe"}, {"kind": "open_app", "app": "spotify"},
    {"kind": "run_command", "command": "rm -rf /"}, {"kind": "run_command", "command": "git status", "folder": "C:\\"},
    {"kind": "claude_job", "project": "Other", "task": "x"}, {"kind": "claude_job", "project": "ARVEX", "task": ""},
    {"kind": "claude_job", "project": "ARVEX", "task": "x" * 301},
    {"kind": "claude_job", "project": "ARVEX", "task": 5},
    {"kind": "lock", "now": True}, {"kind": "screenshot", "tool": "pc_power"},
])
def test_anything_else_is_refused(raw):
    assert clean_quick(raw, OPTIONS) is None


@pytest.mark.parametrize("status, text, trusted, kind, want", [
    ("paused", "", False, "lock", ("paused", PAUSED)),
    ("voice_locked", "x", True, "claude_job", ("refused", VOICE_LOCKED)),
    ("declined", "not allowed", True, "claude_job", ("declined", DECLINED)),
    ("no_answer", "", False, "claude_job", ("timeout", NO_ANSWER)),
    ("done", "Spotify is open.", True, "open_app", ("done", "Spotify is open.")),
    ("done", "<page text>", False, "open_app", ("done", "Done.")),
    ("done", "Screenshot attached", False, "screenshot", ("done", SHOT_READY)),
    ("failed", "secret output", False, "run_command", ("refused", "That didn't work.")),
    ("refused", "not allowed", True, "open_app", ("refused", NOT_ALLOWED)),
    ("refused", "Claude Code jobs aren't set up.", True, "claude_job", ("refused", "Claude Code jobs aren't set up.")),
])
def test_the_phone_only_ever_gets_fixed_lines_or_trusted_tool_sentences(status, text, trusted, kind, want):
    assert reply_for(status, text, trusted, kind) == want


def test_shots_are_per_token_capped_and_expire():
    clock = SimpleNamespace(now=0.0)
    store = ShotStore(clock=lambda: clock.now)
    first = store.put("a", b"A1")
    second = store.put("a", b"A2")  # replaces the first
    assert store.get("a", first) is None and store.get("a", second) == b"A2"
    assert store.get("b", second) is None  # another token
    store.put("b", b"B")
    clock.now = 1.0
    store.put("c", b"C")
    store.put("d", b"D")  # four tokens: the oldest goes
    assert len(store) == 3 and store.get("a", second) is None
    clock.now = 61.0
    assert len(store) == 0
    store.put("e", b"E")
    store.clear()
    assert len(store) == 0


# --- the routes, with a fake PC side -------------------------------------------------------------------------------

class FakeQuick:
    def __init__(self):
        self.calls = []
        self.outcome = QuickOutcome("done", "Spotify is open.", True)
        self.busy = False
        self.hang = None

    async def options(self):
        return QuickOptions(apps=list(OPTIONS.apps), commands=list(OPTIONS.commands), projects=list(OPTIONS.projects))

    async def run(self, tool, args):
        self.calls.append((tool, args))
        if self.hang is not None:
            await self.hang.wait()
        return None if self.busy else self.outcome


@pytest.fixture
async def office(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_module, "QUICK_GAP", 0.0)
    hub = UIHub()
    devices = PhoneDevices(tmp_path / "phones.json")
    quick = FakeQuick()
    async with TestClient(TestServer(create_phone_app(hub, devices, quick=quick))) as client:
        client.token = devices.pair(devices.new_code(), "iPhone")
        client.other = devices.pair(devices.new_code(), "iPad")
        client.hub, client.quick, client.devices = hub, quick, devices
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def post(client, body, token=None):
    response = await client.post("/api/quick", json=body, headers=auth(token or client.token))
    data = await response.json() if response.content_type == "application/json" else None
    return response, data


async def test_options_list_only_the_pcs_allow_lists(office):
    response = await office.get("/api/quick", headers=auth(office.token))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    assert await response.json() == {"paused": False, "apps": ["Spotify", "Chrome"],
                                     "commands": [{"id": "git status", "label": "git status"}], "projects": ["ARVEX"]}


@pytest.mark.parametrize("body, tool", [
    ({"kind": "open_app", "app": "Spotify"}, "open_app"),
    ({"kind": "run_command", "command": "git status"}, "run_command"),
    ({"kind": "claude_job", "project": "ARVEX", "task": "fix it"}, "claude_code_task"),
    ({"kind": "lock"}, "pc_lock"),
])
async def test_each_action_runs_its_tool(office, body, tool):
    response, data = await post(office, body)
    assert response.status == 200 and data["status"] == "done"
    assert office.quick.calls[0][0] == tool
    assert response.headers["Cache-Control"] == "no-store"


async def test_a_screenshot_is_fetched_once_by_the_same_token_and_never_cached(office):
    office.quick.outcome = QuickOutcome("done", "attached", False, image=b"\xff\xd8JPEG")
    response, data = await post(office, {"kind": "screenshot"})
    assert data["status"] == "done" and data["message"] == SHOT_READY and data["shot"]
    shot = await office.get(f"/api/quick/shot/{data['shot']}", headers=auth(office.token))
    assert shot.status == 200 and await shot.read() == b"\xff\xd8JPEG"
    assert shot.headers["Cache-Control"] == "no-store" and shot.content_type == "image/jpeg"
    other = await office.get(f"/api/quick/shot/{data['shot']}", headers=auth(office.other))
    assert other.status == 404


async def test_not_on_the_list_is_a_400_and_nothing_runs(office):
    response, _ = await post(office, {"kind": "open_app", "app": "regedit"})
    assert response.status == 400 and office.quick.calls == []
    response, _ = await post(office, {"kind": "open_app", "app": "Spotify", "extra": "1"})
    assert response.status == 400 and office.quick.calls == []


async def test_unpaired_is_a_401(office):
    for method, path in (("get", "/api/quick"), ("post", "/api/quick"), ("get", "/api/quick/shot/abc")):
        response = await getattr(office, method)(path, json={"kind": "lock"}, headers=auth("not-a-token"))
        assert response.status == 401
    assert office.quick.calls == []


async def test_paused_refuses_everything_and_drops_shots(office):
    office.quick.outcome = QuickOutcome("done", "", False, image=b"JPEG")
    _, data = await post(office, {"kind": "screenshot"})
    await office.hub.set_paused(True)
    gone = await office.get(f"/api/quick/shot/{data['shot']}", headers=auth(office.token))
    assert gone.status == 404  # the kill switch drops a waiting screenshot
    response, paused = await post(office, {"kind": "lock"})
    assert paused == {"status": "paused", "message": PAUSED} and office.quick.calls == [("look_at_screen", {})]
    options = await (await office.get("/api/quick", headers=auth(office.token))).json()
    assert options["paused"] is True


async def test_forget_my_phones_drops_shots(office):
    office.quick.outcome = QuickOutcome("done", "", False, image=b"JPEG")
    _, data = await post(office, {"kind": "screenshot"})
    office.devices.forget_all()
    token = office.devices.pair(office.devices.new_code(), "iPhone")
    assert (await office.get(f"/api/quick/shot/{data['shot']}", headers=auth(token))).status == 404


async def test_one_at_a_time_and_busy_pc_are_409(office):
    office.quick.hang = asyncio.Event()
    first = asyncio.ensure_future(post(office, {"kind": "lock"}))
    while not office.quick.calls:
        await asyncio.sleep(0.01)
    response, data = await post(office, {"kind": "lock"}, token=office.other)
    assert response.status == 409 and data["message"] == BUSY
    office.quick.hang.set()
    assert (await first)[0].status == 200
    office.quick.busy = True
    response, _ = await post(office, {"kind": "lock"})
    assert response.status == 409


async def test_a_question_nobody_answers_comes_back_as_no_answer(office, monkeypatch):
    monkeypatch.setattr(phone_module, "QUICK_TIMEOUT", 0.05)
    office.quick.hang = asyncio.Event()
    response, data = await post(office, {"kind": "claude_job", "project": "ARVEX", "task": "fix it"})
    assert data == {"status": "timeout", "message": NO_ANSWER}
    office.quick.hang.set()


# --- the PC side: one tool path, as "phone" ------------------------------------------------------------------------

class Recorder(Tool):
    def __init__(self, name, tier=Tier.SAFE, text="Done it.", untrusted=False):
        self.name, self.tier, self.text, self.untrusted = name, tier, text, untrusted
        self.description = name
        self.input_schema = {"type": "object", "properties": {}}
        self.runs = []

    async def run(self, args, ctx):
        self.runs.append((args, ctx.source))
        return ToolResult(self.text)


def brain_with(tmp_path, *tools, confirm=None, voice_lock="off"):
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    log = ActionLog(tmp_path / "actions.jsonl")
    brain = Brain(FakeClient(), model="m", tools=registry, policy=ToolPolicy(actions=log, voice_lock=voice_lock),
                  pause=ToolPause())
    if confirm is not None:
        brain.confirm = confirm
    return brain, log


def phone_check():
    return SpeakerCheck.done(SpeakerResult("unknown", "remote", None, "no_audio"))


async def test_a_safe_tool_runs_and_the_log_says_phone(tmp_path):
    lock = Recorder("pc_lock")
    brain, log = brain_with(tmp_path, lock)
    out = await brain.run_tool("pc_lock", {}, source="phone", speaker=phone_check(), confirm_prefix=FROM_PHONE)
    assert out.status == "done" and lock.runs == [({}, "phone")]
    assert log.read()[-1]["source"] == "phone"


async def test_a_confirm_tool_is_asked_at_the_pc_with_the_phone_prefix(tmp_path):
    asked = []

    async def confirm(tool, args, tier, prefix=""):
        asked.append(describe_action(tool, args, tier, prefix))
        return False

    job = Recorder("claude_code_task", Tier.CONFIRM)
    job.describe = lambda args: "Ask Claude Code, in ARVEX, to: fix it"
    brain, log = brain_with(tmp_path, job, confirm=confirm)
    out = await brain.run_tool("claude_code_task", {}, source="phone", speaker=phone_check(),
                               confirm_prefix=FROM_PHONE)
    assert out.status == "declined" and job.runs == []
    assert asked == [ASK_CONFIRM.format(action="From your phone: Ask Claude Code, in ARVEX, to: fix it")]
    assert log.read()[-1]["source"] == "phone" and log.read()[-1]["decision"] == "declined"


async def test_voice_lock_refuses_a_phone_confirm_without_asking(tmp_path):
    asked = []

    async def confirm(*a, **k):
        asked.append(a)
        return True

    job = Recorder("claude_code_task", Tier.CONFIRM)
    brain, _ = brain_with(tmp_path, job, confirm=confirm, voice_lock="actions")
    out = await brain.run_tool("claude_code_task", {}, source="phone", speaker=phone_check())
    assert out.status == "voice_locked" and asked == [] and job.runs == []


async def test_paused_runs_nothing(tmp_path):
    lock = Recorder("pc_lock")
    brain, _ = brain_with(tmp_path, lock)
    brain.pause.pause()
    assert (await brain.run_tool("pc_lock", {}, source="phone")).status == "paused" and lock.runs == []


async def test_the_assistant_is_busy_during_a_turn_or_a_question(tmp_path):
    lock = Recorder("pc_lock")
    brain, _ = brain_with(tmp_path, lock)
    fake = SimpleNamespace(_turn_lock=asyncio.Lock(), confirmer=SimpleNamespace(pending=False, last_result=None),
                           brain=brain, _own_voice=contextlib.nullcontext)
    async with fake._turn_lock:
        assert await Assistant.quick_action(fake, "pc_lock", {}) is None
    fake.confirmer.pending = True
    assert await Assistant.quick_action(fake, "pc_lock", {}) is None
    fake.confirmer.pending = False
    out = await Assistant.quick_action(fake, "pc_lock", {})
    assert out.status == "done" and lock.runs == [({}, "phone")]


async def test_silence_at_the_pc_is_no_answer_not_a_no(tmp_path):
    async def confirm(tool, args, tier, prefix=""):
        return False

    job = Recorder("claude_code_task", Tier.CONFIRM)
    brain, _ = brain_with(tmp_path, job, confirm=confirm)
    fake = SimpleNamespace(_turn_lock=asyncio.Lock(), confirmer=SimpleNamespace(pending=False, last_result="timeout"),
                           brain=brain, _own_voice=contextlib.nullcontext)
    assert (await Assistant.quick_action(fake, "claude_code_task", {}, prefix=FROM_PHONE)).status == "no_answer"


async def test_the_backend_passes_the_prefix_and_hands_back_the_screenshot():
    seen = []

    async def quick_action(name, args, prefix=""):
        seen.append((name, prefix))
        image = SimpleNamespace(data=b"JPEG")
        return SimpleNamespace(status="done", text="x", tool=SimpleNamespace(untrusted=True), images=[image])

    apps = SimpleNamespace(name="apps", apps=SimpleNamespace(catalog=SimpleNamespace(
        apps=[SimpleNamespace(name="Spotify"), SimpleNamespace(name="chrome")])))
    jobs = SimpleNamespace(name="claude_code_jobs", projects={"ARVEX": Path("C:/x")})
    commands = SimpleNamespace(name="run_command")
    ctx = SimpleNamespace(assistant=SimpleNamespace(quick_action=quick_action, skills=[apps, jobs, commands]))
    backend = AssistantQuick(ctx)
    options = await backend.options()
    assert options.apps == ["chrome", "Spotify"] and options.projects == ["ARVEX"]
    assert {"id": "git status", "label": "git status"} in options.commands
    out = await backend.run("look_at_screen", {})
    assert seen == [("look_at_screen", FROM_PHONE)] and out.image == b"JPEG" and out.trusted is False


async def test_a_screenshot_for_the_phone_is_never_saved(tmp_path):
    capture = SimpleNamespace(grab=lambda region=None: b"\xff\xd8JPEG")
    tool = ScreenshotTool(capture, ScreenshotPrefs(save=True, directory=tmp_path / "shots"))
    brain, _ = brain_with(tmp_path, tool)
    out = await brain.run_tool("look_at_screen", {}, source="phone")
    assert out.status == "done" and out.images[0].data == b"\xff\xd8JPEG"
    assert not (tmp_path / "shots").exists()
    await brain.run_tool("look_at_screen", {}, source="voice")
    assert len(list((tmp_path / "shots").iterdir())) == 1  # saving still works for the PC


# --- voice ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("open quick actions", "quick on"), ("show quick actions on my phone", "quick on"),
    ("close quick actions", "quick off"), ("hide quick actions", "quick off"),
])
def test_quick_actions_phrases(text, want):
    skill = PhoneSkill()
    assert skill.match(text) == want and skill.tier_for(want) is Tier.SAFE


async def test_quick_actions_open_on_the_phone():
    sent = []

    async def broadcast(message):
        sent.append(message)

    ctx = SimpleNamespace(hub=SimpleNamespace(broadcast=broadcast))
    assert await PhoneSkill().run(ctx, "quick on") == "Quick actions are open on your phone."
    assert await PhoneSkill().run(ctx, "quick off") == "Quick actions hidden."
    assert sent == [{"type": "quick", "open": True}, {"type": "quick", "open": False}]


def test_requests_never_carry_their_own_prefix():
    assert "prefix" not in json.dumps([k for k in QuickRequest.__dataclass_fields__])


# --- through the real assistant: the confirm question is spoken at the PC (#872 review) ---------------------


class QuickBrain(FakeBrain):
    """The brain's run_tool as quick_action calls it: a CONFIRM tool asks through the assistant's confirmer."""

    def __init__(self):
        super().__init__()
        self.ran = []
        self.confirm = None

    async def run_tool(self, name, args, source="", speaker=None, confirm_prefix=""):
        ok = await self.confirm(_PhoneTool(), args, Tier.CONFIRM, confirm_prefix)
        if ok:
            self.ran.append(name)
        return SimpleNamespace(status="ran" if ok else "declined")


class _PhoneTool:
    name = "claude_code_task"
    irreversible = False

    def describe(self, args):
        return "Ask Claude Code to fix the failing test in ARVEX"


@pytest.fixture
async def running_assistant(monkeypatch):
    monkeypatch.setattr("arvex.assistant.UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic has no echo
    tasks = []

    def start(assistant):
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_a_phone_quick_action_speaks_its_question_and_hears_the_yes(running_assistant):
    hub, mic, synth, brain = RecordingHub(), FakeMic(), FakeSynth(), QuickBrain()
    assistant = running_assistant(Assistant(hub, brain, synth, FakeTranscriber(["Yes, go ahead."]), mic,
                                            segmenter_config=FAST_VAD, follow_up_seconds=0))
    brain.confirm = assistant.confirm_tool
    await wait_for(lambda: hub.states() == ["idle"])
    job = asyncio.create_task(assistant.quick_action("claude_code_task", {}, prefix=FROM_PHONE))
    await wait_for(lambda: hub.state == "listening")
    assert synth.texts[-1].startswith(FROM_PHONE.strip())  # the question was spoken at the PC
    mic.say(0.6, silence_after=0.6)
    outcome = await asyncio.wait_for(job, 5)
    assert outcome.status == "ran" and brain.ran == ["claude_code_task"]
    assert assistant._speak_inline is None  # the voice for the question is gone again
