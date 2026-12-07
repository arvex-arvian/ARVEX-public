"""'Open drum studio' (#1275): Air Drums opened as a file in Chrome or Edge, behind the tool gate, and the page's
record and loop (driven in node by tests/looper_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.apps import AppsSkill
from arvex.skills.drum_studio import (
    DRUM_PAGE,
    FAILED,
    NO_BROWSER,
    NO_PAGE,
    OFF,
    SAID,
    DrumStudioSkill,
    OpenDrumStudioTool,
    drum_page_args,
)
from arvex.skills.web import WebSkill
from arvex.tools.policy import ToolPolicy, deny_all

DRUMS = Path(__file__).resolve().parents[1] / "prototypes" / "air-drums"
EXE = r"C:\Chrome\chrome.exe"


def build(browser=EXE, page=DRUM_PAGE, enabled=None, paused=False, fail=None):
    started = []

    def start(args):
        if fail:
            raise fail
        started.append(args)

    skill = DrumStudioSkill(start=start, browser=lambda: browser, page=page)
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=deny_all, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), started


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


@pytest.mark.parametrize("text", ["open drum studio", "ARVEX, open the drum studio", "start drum studio",
                                  "launch the drum studio", "start air drums", "open my drum kit for me"])
def test_phrases(text):
    assert DrumStudioSkill().match(text) is True


@pytest.mark.parametrize("text", ["what is a drum studio", "open studio", "play the drums on the TV", "open drums",
                                  "play drums", "open drums on YouTube"])
def test_not_ours(text):
    assert DrumStudioSkill().match(text) is None


def test_found_automatically_and_asked_before_web_and_apps():
    assert DrumStudioSkill in discover()
    assert DrumStudioSkill.order < WebSkill.order and DrumStudioSkill.order < AppsSkill.order


async def test_opens_the_page_as_a_file_in_chrome_or_edge():
    skill, ctx, started = build()
    assert await say(skill, ctx, "open drum studio") == SAID
    assert started == [[EXE, "--new-window", DRUM_PAGE.resolve().as_uri()]]
    assert started[0][-1].startswith("file:///") and started[0][-1].endswith("/air-drums/index.html")


async def test_no_chrome_or_edge_opens_nothing_not_even_the_default_browser():
    skill, ctx, started = build(browser=None)
    assert await say(skill, ctx, "open drum studio") == NO_BROWSER
    assert started == []


async def test_a_missing_page_opens_nothing(tmp_path):
    skill, ctx, started = build(page=tmp_path / "index.html")
    assert await say(skill, ctx, "open drum studio") == NO_PAGE
    assert started == []


async def test_a_launch_error_is_one_line_not_a_crash():
    skill, ctx, started = build(fail=OSError("no"))
    assert await say(skill, ctx, "open drum studio") == FAILED


async def test_switched_off_paused_or_refused_opens_nothing():
    skill, ctx, started = build(enabled=frozenset({"open_app"}))
    assert await say(skill, ctx, "open drum studio") == OFF
    skill, ctx, started = build(paused=True)
    assert "paused" in await say(skill, ctx, "open drum studio")
    assert started == []
    skill, ctx, started = build(enabled=frozenset())
    assert await say(skill, ctx, "open drum studio") == OFF and started == []


async def test_the_tool_takes_no_arguments_and_opens_the_same_page():
    skill, _, started = build()
    tool = skill.tools()[0]
    assert isinstance(tool, OpenDrumStudioTool) and tool.name == "open_drum_studio"
    assert tool.input_schema["properties"] == {} and tool.input_schema["additionalProperties"] is False
    ctx = SimpleNamespace(cancelled=SimpleNamespace(is_set=lambda: False), log=SimpleNamespace(info=lambda *a: None))
    result = await tool.run({"path": r"C:\Windows\System32\calc.exe"}, ctx)  # anything extra is ignored
    assert result.ok and result.text == SAID
    assert started == [[EXE, "--new-window", DRUM_PAGE.resolve().as_uri()]]


@pytest.mark.parametrize("other", [DRUMS / "README.md", DRUMS / ".." / "air-control" / "index.html",
                                   Path("C:/Windows/System32/calc.exe")])
def test_drum_page_args_refuses_any_other_file(other):
    with pytest.raises(ValueError):
        drum_page_args(EXE, other)


def test_the_page_records_and_loops():
    page = (DRUMS / "index.html").read_text(encoding="utf-8")
    assert '<script src="looper.js"></script>' in page and "window.drumLoop.note(p,v)" in page


def run_looper(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("looper_harness.js")
    done = subprocess.run([node, str(harness), str(DRUMS / "looper.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_loop_pressed_while_recording_ends_the_take_and_loops_it_once():
    out = run_looper("loop_while_recording")
    assert out["recording"] is False and out["looping"] is True
    assert out["played"] == 6  # three 1 s rounds of 2 hits; before the fix a new copy started every 250 ms
    assert out["notes"] == 2  # replayed hits aren't recorded on top
    assert out["msg"] == "Looping. L stops it."


def test_a_long_loop_keeps_only_the_timers_still_to_come():
    out = run_looper("long_loop")
    assert out["timers"] <= 3 and out["timers"] == out["pending"]  # one round's hits and its next round, not an hour's
    assert out["afterStop"] == 0 and out["looping"] is False
