"""Guards for the Phase 2 safety promises (#12). Each test names its check in docs/security/phase-2-review.md."""

import asyncio
import dataclasses
import importlib
import pkgutil
import re
from pathlib import Path

import pytest

import arvex
from arvex.actionlog import ActionLog
from arvex.config import Settings
from arvex.tools import Tier, Tool
from arvex.tools.policy import Decision, ToolPolicy, load_overrides
from arvex.voiceid import SpeakerResult

from .test_tools import Echo, make

ROOT = Path(__file__).resolve().parent.parent
TIERS = list(Tier)
ORDER = {tier: i for i, tier in enumerate(TIERS)}  # SAFE, CONFIRM, STRONG, BLOCKED: loosest to strictest
# Packages in requirements.txt but not in the CI lock; tests/test_shop.py skips on them the same way.
OPTIONAL = {"openpyxl", "docx"}


def _all_tool_classes() -> tuple[list[type[Tool]], list[str]]:
    """Every Tool subclass in arvex/, and the modules that would not import (name: error)."""
    broken: list[str] = []
    for info in pkgutil.walk_packages(arvex.__path__, "arvex."):
        if info.name.endswith("__main__"):
            continue
        try:
            importlib.import_module(info.name)
        except ModuleNotFoundError as exc:
            if exc.name not in OPTIONAL:
                broken.append(f"{info.name}: {type(exc).__name__}: {exc}")
        except Exception as exc:
            broken.append(f"{info.name}: {type(exc).__name__}: {exc}")
    found: set[type[Tool]] = set()
    todo = [Tool]
    while todo:
        for sub in todo.pop().__subclasses__():
            if sub.__module__.startswith("arvex.") and sub not in found:
                found.add(sub)
                todo.append(sub)
    return sorted(found, key=lambda c: f"{c.__module__}.{c.__qualname__}"), broken


class Fixed(Echo):
    def __init__(self, tier: Tier) -> None:
        super().__init__()
        self.tier = tier


# Check 1: servers bind to 127.0.0.1 only.

def test_check1_face_server_defaults_to_loopback(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_HOST", raising=False)
    assert Settings.from_env(tmp_path / "missing.env").host == "127.0.0.1"


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.10", "arvex.tail.ts.net"])
def test_check1_face_server_refuses_a_network_host(monkeypatch, tmp_path, host):
    monkeypatch.setenv("ARVEX_HOST", host)
    with pytest.raises(ValueError, match="ARVEX_HOST"):
        Settings.from_env(tmp_path / "missing.env")


@pytest.mark.parametrize("path, listen", [
    ("arvex/skills/phone.py", 'web.TCPSite(runner, "127.0.0.1", port)'),
    ("arvex/starter_serve.py", 'web.TCPSite(runner, "127.0.0.1", port)'),
    ("arvex/google_oauth.py", 'asyncio.start_server(handle, "127.0.0.1", 0'),
])
def test_check1_phone_starter_and_oauth_listen_on_loopback(path, listen):
    assert listen in (ROOT / path).read_text(encoding="utf-8")


ANY_INTERFACE = re.compile(r"""["'](?:0\.0\.0\.0|::)["']""")  # a quoted all-interfaces host, not "10.0.0.0/8"


def test_check1_no_code_binds_to_every_interface():
    hits = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "arvex").rglob("*.py"))
            if ANY_INTERFACE.search(p.read_text(encoding="utf-8"))]
    assert hits == []


# Check 3: every tool has a tier, and nothing can lower it.

def test_check3_every_tool_class_has_a_tier():
    classes, broken = _all_tool_classes()
    assert broken == []  # a module that stops importing would drop its tools from this check unseen
    assert len(classes) >= 20  # the walk really found the tools, not an empty list
    assert [f"{c.__module__}.{c.__qualname__}" for c in classes if not isinstance(c.tier, Tier)] == []


@pytest.mark.parametrize("built_in", TIERS)
@pytest.mark.parametrize("wanted", TIERS)
def test_check3_permissions_toml_never_lowers_a_tier(tmp_path, built_in, wanted):
    path = tmp_path / "permissions.toml"
    path.write_text(f'[tools]\necho = "{wanted.value}"\n', encoding="utf-8")
    policy = ToolPolicy(overrides=load_overrides(path, ["echo"]))
    tier = policy.tier_of(Fixed(built_in))
    assert tier is max(built_in, wanted, key=ORDER.__getitem__)


@pytest.mark.parametrize("built_in", TIERS)
@pytest.mark.parametrize("proposer", ["claude", "local"])
@pytest.mark.parametrize("tainted", [False, True])
def test_check3_taint_and_other_brains_only_raise_a_tier(built_in, proposer, tainted):
    tier = ToolPolicy().tier_of(Fixed(built_in), tainted=tainted, proposer=proposer)
    assert ORDER[tier] >= ORDER[built_in]


# Check 4: a BLOCKED tool never runs, whatever else is said.

@pytest.mark.parametrize("tainted", [False, True])
@pytest.mark.parametrize("proposer", ["claude", "local"])
async def test_check4_blocked_tool_is_denied_without_asking(tainted, proposer):
    asked = []

    async def yes(tool, args, tier):
        asked.append(tool.name)
        return True

    policy = ToolPolicy()
    tool = Fixed(Tier.BLOCKED)
    assert policy.decide(tool, tainted, {}, proposer)[0] is Decision.DENY
    verdict = await policy.check(tool, {}, yes, tainted=tainted, proposer=proposer)
    assert verdict.allowed is False and asked == []


async def test_check4_permissions_toml_can_block_a_safe_tool(tmp_path):
    path = tmp_path / "permissions.toml"
    path.write_text('[tools]\necho = "blocked"\n', encoding="utf-8")
    policy = ToolPolicy(overrides=load_overrides(path, ["echo"]))
    assert (await policy.check(Fixed(Tier.SAFE), {})).allowed is False


@pytest.mark.xfail(strict=True, reason="F5: authorize() passes speaker into check()'s safe_only slot, "
                                        "so a confirmed call from a known voice is refused")
async def test_authorize_hands_the_speaker_to_voice_lock():
    async def yes(tool, args, tier):
        return True

    policy = ToolPolicy(voice_lock="actions")
    owner = SpeakerResult("match", "voice", 0.9, "ok")
    assert await policy.authorize(Fixed(Tier.CONFIRM), {}, yes, speaker=owner) is True


# Check 7: the action log records every tool run.

class Cancelled(Echo):
    async def run(self, args, ctx):
        raise asyncio.CancelledError  # the stop switch or barge-in cutting in while the tool runs


@pytest.mark.xfail(strict=True, reason="F2: brain.py re-raises CancelledError without policy.finish, "
                                        "so a tool stopped mid-run leaves no action log line")
async def test_check7_a_tool_cancelled_mid_run_is_logged(tmp_path):
    path = tmp_path / "actions.jsonl"
    _, brain = make([], Cancelled(), policy=ToolPolicy(actions=ActionLog(path)))
    with pytest.raises(asyncio.CancelledError):
        await brain.call_tool("echo", {"word": "x"}, "echo x")
    assert path.exists() and "echo" in path.read_text(encoding="utf-8")


# Check 8: secrets never show in Settings' repr, so a logged or printed Settings holds none.

# Whole name parts, so "hotkey" is not a key.
SECRET_SETTING = re.compile(r"(?:^|_)(?:key|token|secret|password|chat_id|topic)$")
SECRET_ENV = re.compile(r"(?:^|_)(?:KEY|TOKEN|SECRET|PASSWORD)$")


def test_check8_every_secret_setting_is_hidden_from_repr():
    secret = [f for f in dataclasses.fields(Settings) if SECRET_SETTING.search(f.name)]
    assert "anthropic_api_key" in [f.name for f in secret]
    assert [f.name for f in secret if f.repr] == []


def test_check8_settings_repr_holds_no_secret_value(monkeypatch, tmp_path):
    secrets = {"ANTHROPIC_API_KEY": "sk-ant-fake-1234", "TELEGRAM_BOT_TOKEN": "123:fake-bot",
               "TELEGRAM_CHAT_ID": "fake-chat-999", "ARVEX_NTFY_TOPIC": "fake-topic-123",
               "ARVEX_NTFY_TOKEN": "tk_fake_5678"}
    for key, value in secrets.items():
        monkeypatch.setenv(key, value)
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.anthropic_api_key == secrets["ANTHROPIC_API_KEY"]  # the values were really read
    text = repr(settings) + str(settings)
    assert [key for key, value in secrets.items() if value in text] == []


# Check 10: the example files hold no real values.

def test_check10_permissions_example_has_no_active_entries():
    lines = (ROOT / "permissions.toml.example").read_text(encoding="utf-8").splitlines()
    assert [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")] == ["[tools]"]


def test_check10_env_example_leaves_every_secret_blank():
    filled = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if SECRET_ENV.search(name.strip()) and value.strip():
            filled.append(name)
    assert filled == []
