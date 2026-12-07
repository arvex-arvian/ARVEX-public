"""The command router (#926): any wording for a command, a local fuzzy pass, then a quick Haiku pass.

No microphone, speakers, network or API key: a fake Haiku client and spy brains record every call.
"""

import asyncio
import dataclasses
import gc
import logging
import statistics
import sys
import time
from types import SimpleNamespace

import pytest

from arvex import intent
from arvex.assistant import SAID_ROUTE_LEFT, SAID_SLEEP, Assistant
from arvex.brain import Brain
from arvex.commands import STOPPED_IDLE_REPLY, is_stop_command
from arvex.intent import (
    BUILTIN_TARGETS,
    HAIKU,
    LOCAL,
    NONE,
    RouterSetting,
    Target,
    looks_like_command,
    normalise,
    parse_percent,
    parse_seconds,
    route,
    route_haiku,
    route_local,
    targets_for,
    valid_args,
)
from arvex.pause import ToolPause
from arvex.reply_length import BRIEF, ReplyLength
from arvex.screens import SAID_CANT_CLOSE_ALL
from arvex.skills import discover
from arvex.skills.apps import Apps, AppsSkill
from arvex.skills.command_router import (
    SAID_ALREADY_OFF,
    SAID_DISABLED,
    SAID_OFF,
    SAID_ON,
    SAID_STATUS_OFF,
    CommandRouterSkill,
    router_command,
)
from arvex.skills.guest_mode import GuestModeSkill
from arvex.skills.pc import PcSkill
from arvex.skills.reply_length import ReplyLengthSkill
from arvex.skills.timers import TimerSkill
from arvex.tools import Tier, ToolRegistry
from arvex.tools.policy import ToolPolicy, deny_all
from arvex.voiceid import SpeakerCheck, SpeakerResult

from .fakes import FakeClient, FakeSynth, RecordingHub
from .test_apps import FakeWin, make_catalog
from .test_skill_pc import FakeAdapter
from .timing import SLOWDOWN

SKILL_CLASSES = (GuestModeSkill, ReplyLengthSkill, TimerSkill, PcSkill, AppsSkill)
TARGETS = targets_for([SimpleNamespace(name=c.name, targets=c.targets) for c in SKILL_CLASSES])
intent.learn_words(TARGETS)

# --- the test table: 5+ wordings for each command, the last one of each a speech-to-text mishear -----------------
TABLE = [
    # screens off
    ("kill the monitors", "screens_off", {}),
    ("screens off please", "screens_off", {}),
    ("off all screen", "screens_off", {}),
    ("close all displays", "screens_off", {}),
    ("turn off screen", "screens_off", {}),
    ("switch all the monitors off", "screens_off", {}),
    ("turn off the screams", "screens_off", {}),
    # screens on
    ("turn on all the monitors", "screens_on", {}),
    ("screens back on please", "screens_on", {}),
    ("bring the displays back", "screens_on", {}),
    ("wake up the monitors", "screens_on", {}),
    ("switch on all displays", "screens_on", {}),
    ("all screams on", "screens_on", {}),
    # guest mode
    ("put guest mode on", "guest_mode_on", {}),
    ("activate the guest mode", "guest_mode_on", {}),
    ("turn the guest mode off", "guest_mode_off", {}),
    ("deactivate guest mode please", "guest_mode_off", {}),
    ("stop the guest mode", "guest_mode_off", {}),
    ("guess mode on", "guest_mode_on", {}),
    # sleep
    ("time for bed", "sleep", {}),
    ("nap time please", "sleep", {}),
    ("off to bed now", "sleep", {}),
    ("have a little nap", "sleep", {}),
    ("you can go to sleep now arvex", "sleep", {}),
    ("go to sleap", "sleep", {}),
    # timers
    ("set a timer for 10 minutes", "set_timer", {"seconds": 600}),
    ("timer for five minutes please", "set_timer", {"seconds": 300}),
    ("start a 20 minute timer", "set_timer", {"seconds": 1200}),
    ("count down 90 seconds", "set_timer", {"seconds": 90}),
    ("put a timer on for half an hour", "set_timer", {"seconds": 1800}),
    ("set a time for 5 minutes", "set_timer", {"seconds": 300}),
    # stop
    ("halt everything", "stop", {}),
    ("cancel everything now", "stop", {}),
    ("kill everything", "stop", {}),
    ("abort everything please", "stop", {}),
    ("stop all the jobs", "stop", {}),
    ("stop every thing", "stop", {}),
    # volume
    ("make it quieter", "volume_down", {}),
    ("volume down a bit", "volume_down", {}),
    ("turn the volume up", "volume_up", {}),
    ("louder please", "volume_up", {}),
    ("set the volume to 40 percent", "volume_set", {"percent": 40}),
    ("mute the speakers", "volume_mute", {}),
    ("volume dawn", "volume_down", {}),
    # open app
    ("fire up spotify", "open_app", {"app": "spotify"}),
    ("launch chrome for me", "open_app", {"app": "chrome"}),
    ("bring up google chrome", "open_app", {"app": "google chrome"}),
    ("pull up spotify please", "open_app", {"app": "spotify"}),
    ("open up the calculator", "open_app", {"app": "calculator"}),
    ("lunch spotify", "open_app", {"app": "spotify"}),
    # reply length
    ("keep it short", "reply_brief", {}),
    ("less talking please", "reply_brief", {}),
    ("give longer replies", "reply_more", {}),
    ("speak normally please", "reply_normal", {}),
    ("keep your replies short from now on", "reply_brief", {}),
    ("be breef", "reply_brief", {}),
]

QUESTIONS = [
    "why is the sky blue", "what's the weather like today", "why does my screen flicker",
    "what's a good volume for sleep", "how long should I boil an egg", "I'm going to sleep",
    "tell me a joke", "who won the football last night", "my screen is broken", "I love this song",
    "thanks that was great", "hello there", "good morning", "the timer was useful",
    "can you explain how monitors work", "remind me to call mum at five", "play some music",
    "is guest mode a good idea", "I set a timer earlier", "write me a poem about screens",
]


def test_the_table_covers_every_command_with_five_wordings():
    counts = {}
    for _, name, _ in TABLE:
        family = name.split("_")[0] if name.startswith(("screens", "volume", "reply", "guest")) else name
        counts[family] = counts.get(family, 0) + 1
    assert set(counts) == {"screens", "guest", "sleep", "set_timer", "stop", "volume", "open_app", "reply"}
    assert all(n >= 5 for n in counts.values())


@pytest.mark.parametrize("text, name, args", TABLE)
def test_each_wording_routes_locally_to_the_right_command_and_args(text, name, args):
    routed, sure = route_local(text, TARGETS)
    assert sure, f"{text!r} was unsure (best {routed.confidence})"
    assert (routed.name, routed.args, routed.how) == (name, args, LOCAL)


@pytest.mark.parametrize("text", QUESTIONS)
async def test_questions_and_chit_chat_route_to_none(text):
    routed = await route(text, TARGETS, RouterSetting(None), client=None)
    assert routed.target is None and routed.how == NONE


def test_questions_with_command_words_never_pass_the_gate():
    for text in ("why does my screen flicker", "what's a good volume for sleep", "I'm going to sleep",
                 "how do I set a timer", "is guest mode on"):
        assert not looks_like_command(text), text
    for text in ("kill the monitors", "make it quieter", "guess mode on", "fire up spotify"):
        assert looks_like_command(text), text


def test_the_local_pass_stays_under_20_ms():
    times = {}
    # Threads left over from earlier tests take the GIL every 5 ms and a full-suite heap makes GC pauses long,
    # so time the router's own work: keep the GIL and pause GC while timing. The goal is checked on the test thread's
    # CPU time, which other programs' load hardly changes (tests/timing.py, #2067). On Windows that clock ticks every
    # ~15.6 ms, so one sample times a batch of calls and divides: a call's time is then within ~3 ms, not 15.6 ms.
    batch = 5
    switch_interval, gc_was_on = sys.getswitchinterval(), gc.isenabled()
    sys.setswitchinterval(1.0)
    gc.disable()
    try:
        for text, _, _ in TABLE + [(q, None, None) for q in QUESTIONS]:
            best = float("inf")
            for _ in range(3):  # best of three, so a busy CI box can't fail the test on one stalled call
                started = time.thread_time()
                for _ in range(batch):
                    route_local(text, TARGETS)
                best = min(best, (time.thread_time() - started) * 1000 / batch)
            times[text] = best
    finally:
        sys.setswitchinterval(switch_interval)
        if gc_was_on:
            gc.enable()
    # On a loaded box even CPU time grows (shared caches, throttled clocks), so one phrase can hit 55 ms while the
    # median stays near 10 ms (#2194). The 20 ms goal is checked on the median; the worst phrase gets the timing
    # headroom, so a stall can't fail the test but a really slow phrase still does.
    median, slowest = statistics.median(times.values()), max(times, key=times.get)
    worst_limit = 20 * SLOWDOWN
    report = f"median {median:.1f} ms, worst {times[slowest]:.1f} ms ({slowest!r})"
    assert median < 20, f"{report}: median over the 20 ms goal"
    assert times[slowest] < worst_limit, f"{report}: worst over the {worst_limit} ms limit"


def test_opposite_words_never_route_to_the_opposite_command():
    for text, wrong in (("turn on all screens", "screens_off"), ("volume up", "volume_down"),
                        ("guest mode off please", "guest_mode_on"), ("unmute the speakers", "volume_mute")):
        routed, _ = route_local(text, TARGETS)
        assert routed.name != wrong


def test_a_free_text_slot_never_beats_a_closer_command():
    routed, sure = route_local("start a timer for 5 minutes", TARGETS)
    assert sure and routed.name == "set_timer" and routed.args == {"seconds": 300}


def test_slot_parsers():
    assert parse_seconds("10 minutes") == 600 and parse_seconds("an hour and 30 minutes") == 5400
    assert parse_seconds("twenty five seconds") == 25 and parse_seconds("half an hour") == 1800
    assert parse_seconds("minute") == 60
    for bad in ("pasta", "ten", "", "minutes pasta", "zero minutes"):
        assert parse_seconds(bad) is None, bad
    assert parse_percent("40 percent") == 40 and parse_percent("forty") == 40
    assert parse_percent("140") is None and parse_percent("loud") is None


def test_normalise_drops_fillers_and_plurals_and_fixes_command_mishears():
    assert normalise("Hey ARVEX, can you turn off all the monitors please?") == "turn off screen"
    assert normalise("Screams off") == "screen off"


def test_every_target_has_five_wordings_a_description_and_one_way_to_run():
    for target in TARGETS:
        assert len(target.examples) >= 5 and target.description, target.name
        assert bool(target.phrase) != bool(target.tool), target.name
        assert target.tool or target.check is not None or target.skill, target.name


def test_each_phrase_is_taken_by_its_own_matcher():
    for target in BUILTIN_TARGETS:
        assert target.check(target.phrase), target.name
    by_name = {"guest_mode": GuestModeSkill(), "reply_length": ReplyLengthSkill(ReplyLength(None))}
    for target in TARGETS:
        if target.skill in by_name:
            assert by_name[target.skill].match(target.phrase) is not None, target.name


# --- the Haiku pass ----------------------------------------------------------------------------------------------
class FakeHaiku:
    """Mimics AsyncAnthropic: with_options(...).beta.messages.create(...) returning one tool_use block."""

    def __init__(self, picked=None, delay=0.0, error=None):
        self.picked = picked
        self.delay = delay
        self.error = error
        self.requests = []
        self.options = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def with_options(self, **options):
        self.options.append(options)
        return self

    async def _create(self, **params):
        self.requests.append(params)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        block = SimpleNamespace(type="tool_use", id="t1", name="route_command", input=self.picked)
        return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=700, output_tokens=40))


UNSURE = "make the speakers softer"  # no example is close enough for the local pass


def test_the_unsure_example_really_is_unsure_locally():
    assert looks_like_command(UNSURE)
    assert route_local(UNSURE, TARGETS)[1] is False


async def test_haiku_routes_an_unsure_wording_with_one_capped_call():
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.93})
    routed = await route(UNSURE, TARGETS, RouterSetting(None), client=client)
    assert (routed.name, routed.how, routed.confidence) == ("volume_down", HAIKU, 0.93)
    [options] = client.options  # no SDK retries, and only what is left of the 0.4 s
    assert options["max_retries"] == 0 and 0.3 < options["timeout"] <= intent.HAIKU_TIMEOUT
    [request] = client.requests
    assert request["model"] == intent.DEFAULT_MODEL and request["tool_choice"]["name"] == "route_command"
    enum = request["tools"][0]["input_schema"]["properties"]["command"]["enum"]
    assert set(enum) == {t.name for t in TARGETS if t.name != "stop"} | {NONE}  # the kill switch is local only
    assert len(request["messages"]) == 1  # the words and the command list only: no history or memory


async def test_haiku_args_are_checked_and_cut_to_the_schema():
    timer = next(t for t in TARGETS if t.name == "set_timer")
    client = FakeHaiku({"command": "set_timer", "args": {"seconds": 600, "label": "x", "shell": "rm"},
                        "confidence": 0.9})
    routed = await route_haiku("pop a ten minute countdown on", TARGETS, client, "m")
    assert routed.target == timer and routed.args == {"seconds": 600}
    for bad in ({"seconds": "600"}, {"seconds": 10**9}, {}, {"seconds": True}):
        routed = await route_haiku("x", TARGETS, FakeHaiku({"command": "set_timer", "args": bad, "confidence": 0.9}),
                                   "m")
        assert routed.target is None, bad


@pytest.mark.parametrize("picked", [
    {"command": "volume_down", "args": {}, "confidence": 0.5},  # not sure enough
    {"command": "none", "args": {}, "confidence": 0.99},
    {"command": "format_disk", "args": {}, "confidence": 0.99},  # not a command it was offered
    {"command": "volume_down", "confidence": "high"},
    None,
])
async def test_haiku_low_confidence_or_odd_answers_go_to_the_brain(picked):
    routed = await route(UNSURE, TARGETS, RouterSetting(None), client=FakeHaiku(picked))
    assert routed.target is None and routed.how == NONE


async def test_a_haiku_timeout_falls_through_within_the_cap():
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99}, delay=5.0)
    started = time.perf_counter()
    routed = await route(UNSURE, TARGETS, RouterSetting(None), client=client)
    assert routed.target is None and time.perf_counter() - started < intent.HAIKU_TIMEOUT + 0.15
    assert routed.ms <= (intent.HAIKU_TIMEOUT + 0.15) * 1000
    assert routed.how == intent.TIMED_OUT  # its own name in the log, so the hit rate can be read


async def test_a_haiku_timeout_counts_an_estimated_cost_toward_the_monthly_cap(caplog):
    noted = []
    cap = SimpleNamespace(state=lambda: _value("ok"), note_spent=noted.append)
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99}, delay=5.0)
    with caplog.at_level(logging.INFO):
        await route(UNSURE, TARGETS, RouterSetting(None), client=client, spend_cap=cap)
    assert len(noted) == 1 and 0 < noted[0] < 0.001
    assert " via haiku-timeout (" in caplog.text


async def test_a_haiku_error_falls_through(caplog):
    client = FakeHaiku(error=ConnectionError("no internet at 10.0.0.1 secret"))
    with caplog.at_level(logging.INFO):
        routed = await route(UNSURE, TARGETS, RouterSetting(None), client=client)
    assert routed.target is None and routed.how == intent.FAILED
    assert "ConnectionError" in caplog.text and "secret" not in caplog.text


async def test_questions_and_sure_wordings_never_call_haiku():
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99})
    for text in QUESTIONS[:10] + ["kill the monitors"]:
        await route(text, TARGETS, RouterSetting(None), client=client)
    assert client.requests == []


async def test_no_haiku_when_it_is_switched_off_the_router_is_off_or_the_cap_is_reached(tmp_path):
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99})
    off = RouterSetting(None)
    off.set_haiku(False)
    assert (await route(UNSURE, TARGETS, off, client=client)).target is None
    assert (await route("kill the monitors", TARGETS, off, client=client)).name == "screens_off"  # local stays on
    disabled = RouterSetting(None, enabled=False)
    assert (await route("kill the monitors", TARGETS, disabled, client=client)).target is None
    capped = SimpleNamespace(state=lambda: _value("over"))
    assert (await route(UNSURE, TARGETS, RouterSetting(None), client=client, spend_cap=capped)).target is None
    assert client.requests == []


@pytest.mark.parametrize("text", ["stop it", "stop that", "ok stop it", "stop it now", "stop it all",
                                  "Arvex, stop it", "okay stop that now"])
async def test_stop_talking_never_reaches_the_kill_switch_or_haiku(text):
    client = FakeHaiku({"command": "stop", "args": {}, "confidence": 0.99})
    routed = await route(text, TARGETS, RouterSetting(None), client=client)
    assert routed.target is None and client.requests == []


async def test_haiku_is_never_offered_the_kill_switch():
    client = FakeHaiku({"command": "stop", "args": {}, "confidence": 0.99})
    routed = await route("freeze every job right now", TARGETS, RouterSetting(None), client=client)
    assert routed.target is None and len(client.requests) == 1


def test_no_example_means_stop_talking_or_another_command_once_fillers_are_dropped():
    owner = {}
    for target in TARGETS:
        for example in target.examples:
            if "{" in example:
                continue
            plain = normalise(example)
            assert not is_stop_command(example) and not is_stop_command(plain), (target.name, example)
            assert owner.setdefault(plain, target.name) == target.name, (target.name, example)


@pytest.mark.parametrize("text", ["say something funny", "give me more ideas for dinner", "open the pod bay doors",
                                  "start my day with a summary", "talk to me", "keep going"])
async def test_imperative_chit_chat_never_calls_haiku(text):
    assert not looks_like_command(text, strong=True)
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99})
    await route(text, TARGETS, RouterSetting(None), client=client)
    assert client.requests == []


async def test_no_haiku_when_the_brain_would_not_ask_claude_first():
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99})
    assert (await route(UNSURE, TARGETS, RouterSetting(None), client=client, haiku_ok=False)).target is None
    assert (await route("kill the monitors", TARGETS, RouterSetting(None), client=client,
                        haiku_ok=False)).name == "screens_off"  # the local pass stays on
    assert client.requests == []


async def test_haiku_cost_counts_toward_the_monthly_cap():
    noted = []
    cap = SimpleNamespace(state=lambda: _value("ok"), note_spent=noted.append)
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.9})
    await route(UNSURE, TARGETS, RouterSetting(None), client=client, spend_cap=cap)
    assert len(noted) == 1 and 0 < noted[0] < 0.001


async def _value(value):
    return value


async def test_the_log_has_the_name_pass_confidence_and_time_but_never_the_words(caplog):
    client = FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.9})
    with caplog.at_level(logging.DEBUG):
        for text in ("kill the zebracorn monitors", "make the zebracorn speakers softer", "why zebracorn",
                     "zebracorn screens off"):
            await route(text, TARGETS, RouterSetting(None), client=client)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Command router:")]
    assert lines and any(" via haiku (0.90, " in line and line.endswith(" ms)") for line in lines)
    assert all("zebracorn" not in r.getMessage() for r in caplog.records)


def test_valid_args_drops_unknown_keys_and_cleans_text():
    schema = {"type": "object", "properties": {"app": {"type": "string"}}, "required": ["app"]}
    assert valid_args(schema, {"app": "Spotify!", "x": 1}) == {"app": "spotify"}
    assert valid_args(schema, {"app": "a b c d e f g"}) is None  # too long to be an app name
    assert valid_args(schema, {}) is None


# --- the setting and the voice toggle ----------------------------------------------------------------------------
def test_router_voice_commands():
    assert router_command("ARVEX, stop guessing commands") == "off"
    assert router_command("don't guess my commands please") == "off"
    assert router_command("guess my commands again") == "on"
    assert router_command("are you guessing commands?") == "status"
    assert router_command("stop guessing what I mean about the weather today please") is None


async def test_the_voice_toggle_is_saved_across_a_restart(tmp_path):
    path = tmp_path / "command_router.json"
    skill = CommandRouterSkill(RouterSetting(path))
    assert await skill.run(None, "off") == SAID_OFF
    assert await skill.run(None, "off") == SAID_ALREADY_OFF
    restarted = RouterSetting(path)
    assert restarted.haiku is False
    assert await CommandRouterSkill(restarted).run(None, "status") == SAID_STATUS_OFF
    assert await CommandRouterSkill(restarted).run(None, "on") == SAID_ON
    assert RouterSetting(path).haiku is True


def test_turning_guessing_on_needs_the_owners_voice():
    skill = CommandRouterSkill(RouterSetting(None))
    assert skill.tier_for("on") is Tier.CONFIRM and skill.tier_for("off") is Tier.SAFE
    assert CommandRouterSkill in discover()


async def test_env_off_wins_and_the_toggle_says_so(monkeypatch):
    monkeypatch.setenv(intent.ENV, "off")
    assert intent.env_enabled() is False
    assert await CommandRouterSkill(RouterSetting(None, enabled=False)).run(None, "on") == SAID_DISABLED
    monkeypatch.delenv(intent.ENV)
    assert intent.env_enabled() is True


def test_a_broken_saved_file_keeps_guessing_on(tmp_path):
    path = tmp_path / "command_router.json"
    path.write_text("{not json", encoding="utf-8")
    assert RouterSetting(path).haiku is True


# --- in the assistant --------------------------------------------------------------------------------------------
class SpyBrain:
    """What Assistant reads from a real Brain, recording each call."""

    def __init__(self, confirm_answer=False, client=None, tools=("pc_volume", "set_timer")):
        self.policy = ToolPolicy(voice_lock="off")
        self.user_name = "Dilshan"
        self.client = client
        self.spend_cap = None
        self.tools = SimpleNamespace(get=lambda name: name in tools or None)
        self.prompts, self.tool_calls, self.asked = [], [], []
        self.confirm_answer = confirm_answer
        self.history, self.guest_history = [], []

    def reset(self):
        pass

    async def reply(self, text, speaker=None, **kw):
        self.prompts.append(text)
        yield "Brain answer."

    async def call_tool(self, name, args, user_text, speaker=None):
        self.tool_calls.append((name, args))
        return f"{name} ran.", True

    def voice_lock_refusal(self):
        return None

    async def confirm(self, tool, args, tier):
        self.asked.append((tool.describe(args), tier))
        return self.confirm_answer


def build(brain=None, setting=None, skills=None):
    brain = brain or SpyBrain()
    if skills is None:
        skills = [GuestModeSkill(), ReplyLengthSkill(ReplyLength(None)), TimerSkill(), PcSkill(FakeAdapter())]
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), follow_up_seconds=0, skills=skills)
    assistant.skill_context.assistant = assistant
    intent._current = setting or RouterSetting(None)
    return assistant, brain


@pytest.fixture(autouse=True)
def _own_setting():
    saved = intent._current
    yield
    intent._current = saved


async def said(assistant, text):
    return "".join([p async for p in assistant._reply(text)])


async def test_loose_wordings_run_the_command_with_no_brain_turn():
    assistant, brain = build()
    assert await said(assistant, "kill the monitors") == SAID_CANT_CLOSE_ALL  # the screens command ran
    assert await said(assistant, "time for bed") == SAID_SLEEP
    assert await said(assistant, "halt everything") == STOPPED_IDLE_REPLY
    assert brain.prompts == []


async def test_the_router_time_is_kept_for_the_turn_timing_line_only_when_the_router_ran():
    assistant, brain = build()
    await said(assistant, "why is the sky blue")  # not a command: the router never ran
    assert assistant._turn_router_ms is None
    assert (await route("why is the sky blue", TARGETS, RouterSetting(None))).ms is None
    await said(assistant, "kill the monitors")
    assert isinstance(assistant._turn_router_ms, int) and assistant._turn_router_ms >= 0


async def test_a_turn_the_router_never_sees_shows_no_router_time_from_the_turn_before():
    assistant, brain = build()
    await assistant._think_and_speak("kill the monitors")
    assert assistant._turn_router_ms is not None
    await assistant._think_and_speak("kill the monitors", line="Done, sir.")  # a fixed line: no router
    assert assistant._turn_router_ms is None


async def test_a_routed_tool_goes_through_call_tool():
    assistant, brain = build()
    assert await said(assistant, "make it quieter") == "pc_volume ran."
    assert await said(assistant, "set a timer for 10 minutes") == "set_timer ran."
    assert brain.tool_calls == [("pc_volume", {"action": "down"}), ("set_timer", {"seconds": 600})]
    assert brain.prompts == []


async def test_a_command_whose_tool_is_missing_goes_to_the_brain():
    assistant, brain = build(SpyBrain(tools=()))
    assert await said(assistant, "make it quieter") == "Brain answer."
    assert brain.prompts == ["make it quieter"] and brain.tool_calls == []


@pytest.mark.parametrize("text", QUESTIONS)
async def test_questions_reach_the_brain_unchanged(text):
    assistant, brain = build()
    assert await said(assistant, text) == "Brain answer."
    assert brain.prompts == [text]


async def test_exact_phrases_still_go_through_match_and_never_the_router(caplog):
    assistant, brain = build()
    with caplog.at_level(logging.INFO):
        await said(assistant, "turn off all screens")
        await said(assistant, "be brief")
    assert "Command router" not in caplog.text
    assert assistant.skills[1].setting.level == BRIEF


async def test_a_guessed_confirm_command_asks_and_a_no_runs_nothing():
    assistant, brain = build(SpyBrain(confirm_answer=False))
    assert await said(assistant, "deactivate guest mode please") == SAID_ROUTE_LEFT
    assert brain.asked == [("Turn guest mode off", Tier.CONFIRM)]
    assert brain.policy.guest_mode is True and brain.prompts == []


async def test_a_guessed_confirm_command_runs_after_a_yes():
    assistant, brain = build(SpyBrain(confirm_answer=True))
    assert "off" in await said(assistant, "deactivate guest mode please")
    assert brain.policy.guest_mode is False


async def test_a_guessed_safe_command_is_not_asked_about():
    assistant, brain = build()
    brain.policy.guest_mode = False
    assert "on" in await said(assistant, "put guest mode on")
    assert brain.asked == [] and brain.policy.guest_mode is True


async def test_voice_lock_holds_a_guessed_confirm_command_before_asking():
    assistant, brain = build(SpyBrain(confirm_answer=True))
    brain.policy.voice_lock = "actions"
    check =SpeakerCheck.done(SpeakerResult("no_match", "wake", 0.2, "ok"))
    out = "".join([p async for p in assistant._reply("deactivate guest mode please", speaker=check)])
    assert out and brain.asked == [] and brain.policy.guest_mode is True


async def test_an_app_not_on_the_list_goes_to_the_brain_with_the_original_words(tmp_path):
    win =FakeWin(targets={"Spotify": "C:\\Apps\\Spotify.exe"}, procs={})
    apps = AppsSkill(win=win, folders=[])
    apps.apps = Apps(make_catalog(tmp_path, ["Spotify"], win=win))
    assistant, brain = build(skills=[apps])
    assert await said(assistant, "fire up zoom") == "Brain answer."
    assert brain.prompts == ["fire up zoom"]


async def test_a_haiku_timeout_in_a_turn_still_gets_the_brains_answer_quickly():
    brain = SpyBrain(client=FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.99}, delay=5.0))
    assistant, brain = build(brain)
    started = time.perf_counter()
    assert await said(assistant, UNSURE) == "Brain answer."
    assert time.perf_counter() - started < intent.HAIKU_TIMEOUT + 0.2
    assert brain.prompts == [UNSURE]


async def test_haiku_routes_a_turn_in_the_assistant():
    brain = SpyBrain(client=FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.95}))
    assistant, brain = build(brain)
    assert await said(assistant, UNSURE) == "pc_volume ran." and brain.prompts == []


async def test_haiku_is_skipped_while_the_brain_would_skip_claude():
    brain = SpyBrain(client=FakeHaiku({"command": "volume_down", "args": {}, "confidence": 0.95}))
    brain.claude_skipped = lambda: True  # local-first mode, or Claude failed a moment ago
    assistant, brain = build(brain)
    assert await said(assistant, UNSURE) == "Brain answer." and brain.prompts == [UNSURE]
    assert brain.client.requests == []
    assert await said(assistant, "make it quieter") == "pc_volume ran."  # the local pass still works


async def test_stop_it_all_is_still_the_built_in_kill_switch_not_the_router():
    assistant, brain = build()
    assert await said(assistant, "stop it all") == "Nothing was running. Tools are paused until you say resume."
    assert brain.prompts == []


def test_brain_claude_skipped_in_local_first_mode_or_after_a_claude_failure():
    brain = Brain(client=FakeClient(), model="m", tools=ToolRegistry(), confirm=deny_all, pause=ToolPause(),
                  policy=ToolPolicy())
    assert brain.claude_skipped() is False  # no backup brain: every turn goes to Claude
    brain._backup_on = lambda: True
    assert brain.claude_skipped() is False
    brain.local_first = True
    assert brain.claude_skipped() is True
    brain.local_first = False
    brain._claude_retry_at = brain.monotonic() + 60
    assert brain.claude_skipped() is True


async def test_the_router_off_sends_everything_to_the_brain():
    assistant, brain = build(setting=RouterSetting(None, enabled=False))
    assert await said(assistant, "kill the monitors") == "Brain answer."


async def test_a_router_failure_never_stops_the_turn(monkeypatch):
    assistant, brain = build()

    async def broken(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr("arvex.assistant.route_words", broken)
    assert await said(assistant, "kill the monitors") == "Brain answer."


async def test_a_routed_turn_runs_the_turn_hooks_once():
    class Counter(GuestModeSkill):
        name = "counter"
        targets = ()
        turns = 0

        def on_turn(self):
            Counter.turns += 1

    assistant, brain = build(skills=[GuestModeSkill(), Counter()])
    await said(assistant, "put guest mode on")
    assert Counter.turns == 1


# --- a real Brain: the routed tool meets the same gate as Claude's calls -----------------------------------------
async def test_a_routed_tool_raised_to_confirm_asks_and_a_no_runs_nothing():
    asked = []

    async def no(tool, args, tier):
        asked.append((tool.name, tier))
        return False

    adapter = FakeAdapter(level=50)
    pc = PcSkill(adapter)
    registry = ToolRegistry()
    for tool in pc.tools():
        registry.register(tool)
    brain = Brain(client=FakeClient(), model="m", tools=registry, confirm=no, pause=ToolPause(),
                  policy=ToolPolicy(overrides={"pc_volume": Tier.CONFIRM}))
    assistant, _ = build(brain, skills=[pc])
    assert await said(assistant, "make it quieter") == SAID_ROUTE_LEFT
    assert asked == [("pc_volume", Tier.CONFIRM)] and adapter.calls == []


async def test_a_routed_tool_runs_through_a_real_brain():
    adapter = FakeAdapter(level=50)
    pc = PcSkill(adapter)
    registry = ToolRegistry()
    for tool in pc.tools():
        registry.register(tool)
    brain = Brain(client=FakeClient(), model="m", tools=registry, confirm=deny_all, pause=ToolPause(),
                  policy=ToolPolicy())
    assistant, _ = build(brain, skills=[pc])
    assert await said(assistant, "make it quieter") == "Down to forty percent."
    assert adapter.level == 40


@pytest.mark.parametrize("answer, spoken", [
    ("Error: not allowed", SAID_ROUTE_LEFT),
    ("Error: declined; the owner said: louder", SAID_ROUTE_LEFT),
    ("Error: tools are paused because the user pressed stop.", "My tools are paused, so I've left it alone."),
    ("Error: failed (OSError)", "That didn't work, I'm afraid."),
    ("What level should the volume be?", "What level should the volume be?"),
])
async def test_a_routed_tool_that_did_not_run_says_why(answer, spoken):
    brain = SpyBrain()

    async def refused(name, args, user_text, speaker=None):
        return answer, False

    brain.call_tool = refused
    assistant, _ = build(brain)
    assert await said(assistant, "make it quieter") == spoken


def test_a_target_cannot_be_changed_once_declared():
    target = Target("x", "y", ("a",) * 5, phrase="a")
    with pytest.raises(dataclasses.FrozenInstanceError):
        target.name = "z"
