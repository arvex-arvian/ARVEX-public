import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.memory import MemoryStore
from arvex.notify.notifier import Urgency
from arvex.server import create_app
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.claude_code import SAID_OFF_RAM, ClaudeCodeSkill, clean_project, load_token
from arvex.store import Store
from scripts import claude_hook

from .bare_env import bare_env

TOKEN = "t0ken-for-tests"
HEADERS = {"X-ARVEX-Hook-Token": TOKEN}
GOOD = {"event": "stop", "project": "ARVEX"}


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=None):
        self.sent.append((text, urgency))


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_CLAUDE_HOOK_TOKEN", TOKEN)
    notifier = FakeNotifier()
    hub = UIHub()
    ctx = SkillContext(hub=hub, notifier=notifier)
    clock = Clock()
    skill = ClaudeCodeSkill(clock=clock, token_file=tmp_path / "token")
    assert skill.setup(ctx)
    return skill, ctx, notifier, hub


@pytest.fixture
async def client(env):
    async with TestClient(TestServer(create_app(env[3]))) as c:
        yield c


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


# --- the route ---
async def test_good_token_is_accepted_and_announced(client, env):
    reply = await client.post("/api/claude-code/hook", json=GOOD, headers=HEADERS)
    assert reply.status == 202 and await reply.json() == {"ok": True}
    await settle()
    assert env[2].sent == [("Your Claude Code job in ARVEX has finished", Urgency.NORMAL)]


async def test_notification_text(client, env):
    await client.post("/api/claude-code/hook", json={"event": "notification", "project": "my_app-2"}, headers=HEADERS)
    await settle()
    assert env[2].sent[0][0] == "Claude Code needs your answer in my app 2"


@pytest.mark.parametrize("headers", [{}, {"X-ARVEX-Hook-Token": "wrong"}, {"X-ARVEX-Hook-Token": ""}])
async def test_missing_or_wrong_token_is_refused(client, env, headers):
    reply = await client.post("/api/claude-code/hook", json=GOOD, headers=headers)
    assert reply.status == 403
    await settle()
    assert env[2].sent == []


async def test_origin_header_is_refused_even_with_the_token(client, env):
    reply = await client.post("/api/claude-code/hook", json=GOOD, headers={**HEADERS, "Origin": "http://evil.example"})
    assert reply.status == 403
    await settle()
    assert env[2].sent == []


@pytest.mark.parametrize("body", [
    b"not json", b"[]", b'"stop"', b"{}",
    json.dumps({"event": "stop"}).encode(),
    json.dumps({"event": "start", "project": "x"}).encode(),
    json.dumps({"event": "stop", "project": 5}).encode(),
    json.dumps({"event": "stop", "project": ""}).encode(),
    json.dumps({"event": "stop", "project": "x" * 81}).encode(),
    json.dumps({"event": "stop", "project": "x", "message": "secret prompt"}).encode(),  # extra keys: privacy
    json.dumps({"event": "stop", "project": "x", "pad": "y" * 2000}).encode(),  # oversized
    b"\xff\xfe",
])
async def test_bad_shapes_are_400(client, env, body):
    reply = await client.post("/api/claude-code/hook", data=body, headers=HEADERS)
    assert reply.status == 400
    await settle()
    assert env[2].sent == []


async def test_body_split_across_packets_is_still_read(client, env):
    async def pieces():  # the second half arrives after the server has already started reading
        yield json.dumps({"event": "stop", "project": "ARVEX"})[:12].encode()
        await asyncio.sleep(0.05)
        yield json.dumps({"event": "stop", "project": "ARVEX"})[12:].encode()

    reply = await client.post("/api/claude-code/hook", data=pieces(), headers=HEADERS)
    assert reply.status == 202
    await settle()
    assert env[2].sent == [("Your Claude Code job in ARVEX has finished", Urgency.NORMAL)]


async def test_off_when_the_skill_is_not_running():
    async with TestClient(TestServer(create_app(UIHub()))) as c:
        reply = await c.post("/api/claude-code/hook", json=GOOD, headers=HEADERS)
        assert reply.status == 503


async def test_reply_does_not_wait_for_speech(env):
    skill, ctx, notifier, hub = env
    release = asyncio.Event()

    async def slow(text, urgency=None):
        await release.wait()

    notifier.notify = slow
    async with TestClient(TestServer(create_app(hub))) as c:
        reply = await asyncio.wait_for(c.post("/api/claude-code/hook", json=GOOD, headers=HEADERS), 2)
        assert reply.status == 202
        release.set()


# --- the skill ---
@pytest.mark.parametrize("raw, clean", [
    ("ARVEX", "ARVEX"), ("my_app-v2", "my app v2"), ("a  b", "a b"), ("<b>x</b>; rm -rf /", "bxb rm rf"),
    ("x" * 100, "x" * 40), ("???", ""), ("ünï", "n"),
])
def test_clean_project(raw, clean):
    assert clean_project(raw) == clean


async def test_empty_name_drops_the_in(env):
    skill, _, notifier, _ = env
    await skill.handle("stop", "???")
    assert notifier.sent[0][0] == "Your Claude Code job has finished"


async def test_same_event_within_30_seconds_is_announced_once(env):
    skill, _, notifier, _ = env
    clock = skill._clock
    await skill.handle("stop", "ARVEX")
    clock.now += 29
    await skill.handle("stop", "ARVEX")
    assert len(notifier.sent) == 1
    await skill.handle("notification", "ARVEX")  # a different event
    await skill.handle("stop", "other")  # a different project
    assert len(notifier.sent) == 3
    clock.now += 31
    await skill.handle("stop", "ARVEX")
    assert len(notifier.sent) == 4


async def test_dedupe_memory_is_capped(env):
    skill, _, _, _ = env
    for i in range(200):
        await skill.handle("stop", f"p{i}")
    assert len(skill._seen) <= 64


async def test_a_failing_notifier_never_raises(env):
    skill, _, notifier, _ = env

    async def boom(text, urgency=None):
        raise RuntimeError("down")

    notifier.notify = boom
    await skill.handle("stop", "ARVEX")


async def test_no_notifier_yet_is_quiet(env):
    skill, ctx, _, _ = env
    ctx.notifier = None
    await skill.handle("stop", "ARVEX")


def test_token_check_is_exact(env):
    skill = env[0]
    assert skill.token_ok(TOKEN)
    assert not any(skill.token_ok(bad) for bad in (TOKEN + "x", TOKEN[:-1], None, ""))


# --- the token ---
def test_token_is_made_once_and_kept(tmp_path):
    path = tmp_path / "data" / "token"
    first = load_token("", path)
    assert len(first) >= 32 and load_token("", path) == first
    assert path.read_text(encoding="utf-8").strip() == first


def test_env_token_wins_and_writes_no_file(tmp_path):
    path = tmp_path / "token"
    assert load_token("  mine ", path) == "mine" and not path.exists()


def test_skill_stays_off_when_the_token_cannot_be_made(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_CLAUDE_HOOK_TOKEN", raising=False)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    hub = UIHub()
    assert not ClaudeCodeSkill(token_file=blocker / "token").setup(SkillContext(hub=hub))
    assert hub.claude_hook is None


def test_script_and_skill_resolve_the_same_token(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_CLAUDE_HOOK_TOKEN", raising=False)
    root = tmp_path
    made = load_token("", root / "data" / "claude_hook_token")
    assert claude_hook.find_token(root) == made
    (root / ".env").write_text("OTHER=1\nARVEX_CLAUDE_HOOK_TOKEN='from-dotenv'\n", encoding="utf-8")
    assert claude_hook.find_token(root) == "from-dotenv"  # .env beats the data file
    monkeypatch.setenv("ARVEX_CLAUDE_HOOK_TOKEN", "from-env")
    assert claude_hook.find_token(root) == load_token("from-env", root / "x") == "from-env"


# --- the voice switch ---
@pytest.mark.parametrize("text, kind", [
    ("stop telling me about Claude Code", "off"), ("ARVEX, please stop telling me about Claude Code.", "off"),
    ("turn off Claude Code alerts", "off"), ("turn Claude Code alerts off", "off"),
    ("turn Claude Code alerts on", "on"), ("turn Claude Code alerts back on", "on"),
    ("switch on claude code notifications", "on"), ("start telling me about Claude Code again", "on"),
    ("turn Claude Code alerts", None), ("tell me about Claude Code", None),
    ("how do I stop telling me about Claude Code in the settings of my app", None),
])
def test_voice_match(env, text, kind):
    assert env[0].match(text) == kind


def test_skill_is_found_automatically(env):
    assert ClaudeCodeSkill in discover()
    assert find_skill([env[0]], "stop telling me about Claude Code")[1] == "off"


async def test_alerts_off_means_nothing_is_announced(env):
    skill, ctx, notifier, _ = env
    assert await skill.run(ctx, "off") == SAID_OFF_RAM
    await skill.handle("stop", "ARVEX")
    assert notifier.sent == []
    assert await skill.run(ctx, "on") == "Claude Code alerts are on."
    await skill.handle("stop", "ARVEX")
    assert len(notifier.sent) == 1


async def test_choice_survives_a_restart(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_CLAUDE_HOOK_TOKEN", TOKEN)
    memory = MemoryStore(Store(tmp_path / "arvex.db"))
    try:
        def build():
            notifier = FakeNotifier()
            ctx = SkillContext(hub=UIHub(), memory=memory, notifier=notifier)
            skill = ClaudeCodeSkill(token_file=tmp_path / "t")
            assert skill.setup(ctx)
            return skill, ctx, notifier

        skill, ctx, _ = build()
        assert await skill.run(ctx, "off") == "Okay, I won't tell you about Claude Code."
        skill, ctx, notifier = build()  # a restart: a new skill reads the database
        await skill.handle("stop", "ARVEX")
        assert notifier.sent == []
        assert await skill.run(ctx, "on") == "Claude Code alerts are on."
        skill, ctx, notifier = build()
        await skill.handle("stop", "ARVEX")
        assert len(notifier.sent) == 1
    finally:
        memory.close()


async def test_a_database_that_fails_keeps_alerts_on_and_says_so(env):
    skill, ctx, notifier, _ = env

    class Broken:
        store = None

        async def run(self, fn):
            raise OSError("disk")

    ctx.memory = Broken()
    await skill.handle("stop", "ARVEX")  # can't read the switch: alerts stay on
    assert len(notifier.sent) == 1
    assert await skill.run(ctx, "off") == "I couldn't save that just now. Please try again in a moment."
    await skill.handle("stop", "other")
    assert len(notifier.sent) == 2  # still on: the switch did not change


# --- the hook script ---
def test_payload_has_only_the_event_and_folder_name():
    raw = json.dumps({"hook_event_name": "Stop", "cwd": "C:\\Users\\d\\code\\ARVEX", "transcript_path": "/t",
                      "last_assistant_message": "secret", "message": "secret"})
    assert claude_hook.build_payload(raw) == {"event": "stop", "project": "ARVEX"}
    note = json.dumps({"hook_event_name": "Notification", "cwd": "/home/d/proj", "message": "x"})
    assert claude_hook.build_payload(note) == {"event": "notification", "project": "proj"}


@pytest.mark.parametrize("raw", [
    json.dumps({"hook_event_name": "PreToolUse", "cwd": "/a/b"}), json.dumps({"hook_event_name": "Stop"}),
    json.dumps({"hook_event_name": "Stop", "cwd": 5}), json.dumps({"hook_event_name": "Stop", "cwd": "/"}),
    json.dumps([1]),
])
def test_payload_ignores_other_events(raw):
    assert claude_hook.build_payload(raw) is None


def test_hook_script_exits_0_silently_when_nothing_listens(tmp_path):
    script = Path(claude_hook.__file__)
    env = bare_env(ARVEX_CLAUDE_HOOK_TOKEN="x", ARVEX_PORT="1")
    for stdin in (json.dumps({"hook_event_name": "Stop", "cwd": "/a/b"}), "garbage", ""):
        done = subprocess.run([sys.executable, "-I", str(script)], input=stdin, env=env, cwd=tmp_path,
                              capture_output=True, text=True, timeout=20)
        assert done.returncode == 0 and done.stdout == "" and done.stderr == ""


async def test_hook_script_reaches_the_server(env, monkeypatch):
    seen = []
    skill, ctx, notifier, hub = env
    async with TestClient(TestServer(create_app(hub))) as c:
        port = c.server.port
        monkeypatch.setenv("ARVEX_PORT", str(port))
        payload = claude_hook.build_payload(json.dumps({"hook_event_name": "Stop", "cwd": "/x/ARVEX"}))
        await asyncio.to_thread(claude_hook.send, payload, TOKEN, port)
        await settle()
        seen = notifier.sent
    assert seen == [("Your Claude Code job in ARVEX has finished", Urgency.NORMAL)]


async def test_hook_script_ignores_a_proxy(env, monkeypatch):
    skill, ctx, notifier, hub = env
    for name in ("HTTP_PROXY", "http_proxy"):  # a dead proxy: the alert must still reach 127.0.0.1
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    async with TestClient(TestServer(create_app(hub))) as c:
        port = c.server.port
        payload = claude_hook.build_payload(json.dumps({"hook_event_name": "Stop", "cwd": "/x/ARVEX"}))
        await asyncio.to_thread(claude_hook.send, payload, TOKEN, port)
        await settle()
    assert notifier.sent == [("Your Claude Code job in ARVEX has finished", Urgency.NORMAL)]
