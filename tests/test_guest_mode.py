"""Guest mode (#132): the decision, the guest request, tool allow-list, separate history, routing and the command.

No microphone, speakers or API key: fake speaker results and a fake client that records every request.
"""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.assistant import Assistant, Event
from arvex.brain import SYSTEM_PROMPT, VOICE_LOCK_NO_MATCH, Brain
from arvex.config import Settings
from arvex.guest import (
    ALREADY_ON,
    ASK_OFF,
    ASK_ON,
    ASK_ON_LOCK_OFF,
    ASK_ON_NO_PRINT,
    GUEST_ASKS,
    GUEST_MODE_REFUSED,
    GUEST_TOOLS,
    guest_command,
    guest_schemas,
    is_guest,
)
from arvex.skills import Skill, SkillContext, find_skill
from arvex.skills.coin import CoinSkill
from arvex.skills.guest_mode import GuestModeSkill
from arvex.skills.timers import TimerSkill
from arvex.tools import Tier, Tool, ToolContext, ToolRegistry, ToolResult
from arvex.tools.about import AboutArvexTool
from arvex.tools.policy import ToolPolicy
from arvex.voiceid import SpeakerCheck, SpeakerResult

from .fakes import FakeClient, FakeSynth, RecordingHub, tool_round, tool_use
from .test_tools import NOW


def result(verdict="no_match", trigger="wake", reason="ok", score=0.31):
    return SpeakerResult(verdict, trigger, score if verdict != "unknown" else None, reason)


def guest_check():
    return SpeakerCheck.done(result("no_match"))


# --- the decision ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode, speaker, expected", [
    ("actions", result("no_match"), True),
    ("all", result("no_match"), True),
    ("all", result("no_match", "hotkey", "ok"), True),  # in `all` a hotkey press doesn't unlock anything
    ("actions", result("no_match", "hotkey", "ok"), False),  # at this PC's keyboard: the owner path
    ("actions", result("no_match", "typed", "ok"), False),
    ("actions", result("no_match", "internal", "ok"), False),
    ("actions", result("match"), False),
    ("all", result("match"), False),
    ("actions", result("unknown", "wake", "no_voiceprint"), False),  # no voiceprint can't make everyone a guest
    ("all", result("unknown", "wake", "timeout"), False),
    ("all", result("unknown", "wake", "too_short"), False),
    ("off", result("no_match"), False),
    ("actions", None, False),
])
def test_who_is_a_guest(mode, speaker, expected):
    assert is_guest(ToolPolicy(voice_lock=mode), speaker) is expected


def test_guest_mode_off_means_nobody_is_a_guest():
    assert not is_guest(ToolPolicy(voice_lock="actions", guest_mode=False), result("no_match"))


def test_the_setting_defaults_on_and_reads_the_environment(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_GUEST_MODE", raising=False)
    assert ToolPolicy().guest_mode is True and Settings.from_env(tmp_path / "missing.env").guest_mode is True
    monkeypatch.setenv("ARVEX_GUEST_MODE", "off")
    assert Settings.from_env(tmp_path / "missing.env").guest_mode is False


# --- the voice command phrases ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("guest mode on", "on"), ("Turn guest mode on.", "on"), ("turn on guest mode", "on"),
    ("switch guest mode on", "on"), ("enable guest mode", "on"),
    ("ARVEX, guest mode off", "off"), ("Hey Arvex, please turn guest mode off", "off"),
    ("switch off guest mode", "off"), ("disable guest mode", "off"),
    ("is guest mode on?", "ask"), ("Is guest mode off", "ask"), ("guest mode status", "ask"),
    ("what's guest mode set to", "ask"),
])
def test_guest_command_phrases(text, expected):
    assert guest_command(text) == expected
    assert GuestModeSkill().match(text) == expected


@pytest.mark.parametrize("text", [
    "what is guest mode", "what does guest mode do", "how does guest mode work", "should I turn guest mode off",
    "will guest mode be on when my friends come", "don't turn guest mode off", "guest mode off is a bad idea",
    "tell me about guest mode", "turn the guest light on",
])
def test_questions_about_guest_mode_go_to_claude(text):
    assert guest_command(text) is None


# --- the request -----------------------------------------------------------------------------------------------
class Named(Tool):
    """A stand-in tool with a given name; counts its calls."""

    description = "A tool."
    input_schema = {"type": "object", "properties": {}}
    tier = Tier.SAFE
    untrusted = False

    def __init__(self, name):
        self.name = name
        self.calls = []

    async def run(self, args, ctx):
        self.calls.append(args)
        return ToolResult(f"{self.name} ran")


class Memory:
    """A memory that fails the test if a guest turn touches it."""

    def __init__(self):
        self.touched = []

    def begin_turn(self, text):
        self.touched.append("begin_turn")

    async def recall(self, query, budget):
        self.touched.append("recall")
        return [SimpleNamespace(text="Dilshan's wifi password is hunter2")]

    def reset(self):
        pass


class Summaries:
    def __init__(self):
        self.ended = []
        self.store = SimpleNamespace(newest=self._newest)

    async def _newest(self, budget):
        self.ended.append("newest")
        return []

    def end_conversation(self, history, force=False):
        self.ended.append(list(history))

    def has_held(self):
        return False


OTHER = ["remember", "suggest_memory", "open_app", "run_command", "email_read", "look_at_screen", "set_alarm"]


def guest_brain(replies, *, mode="actions", tools=(), **kwargs):
    registry = ToolRegistry()
    for name in (*sorted(GUEST_TOOLS - {"coin"}), *OTHER, "web_search_x"):
        registry.register(next((t for t in tools if t.name == name), None) or Named(name))
    client = FakeClient(replies)
    brain = Brain(client, model="claude-opus-5-5", tools=registry, web_search=True,
                  policy=ToolPolicy(voice_lock=mode), self_state=SimpleNamespace(block=lambda: "[LIVE SETTINGS] "),
                  **kwargs)
    return client, brain


async def run(brain, text="Hi", check=None, guest=True):
    return "".join([p async for p in brain.reply(text, now=NOW, speaker=check or guest_check(), guest=guest)])


async def test_the_guest_request_has_its_own_prompt_tools_and_no_web():
    client, brain = guest_brain([["Hello there."]])
    assert await run(brain) == "Hello there."
    request = client.requests[0]
    system = request["system"][0]
    assert system["cache_control"] == {"type": "ephemeral"}
    assert "a guest" in system["text"] and SYSTEM_PROMPT[:40] not in system["text"]
    assert "Arvian" not in system["text"]
    assert VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan") in system["text"]  # the lock's own line
    assert {t["name"] for t in request["tools"]} == {"get_weather", "set_timer", "cancel_timer", "timers_left",
                                                     "about_arvex"}
    assert "betas" not in request or "web-fetch-2025-09-10" not in request["betas"]
    assert request["max_tokens"] <= 400


async def test_the_owner_request_is_unchanged_by_guest_mode():
    client, brain = guest_brain([["Hi."]])
    await run(brain, guest=False, check=SpeakerCheck.done(result("match")))
    request = client.requests[0]
    assert "Arvian" in request["system"][0]["text"]
    names = {t["name"] for t in request["tools"]}
    assert {"remember", "open_app", "web_search"} <= names


async def test_the_guest_lock_line_follows_the_voice_lock_mode():
    _, brain = guest_brain([], mode="all")
    assert VOICE_LOCK_NO_MATCH["all"].format(user_name="Dilshan") in brain.guest_system
    assert "hotkey" not in brain.guest_system


async def test_a_guest_request_holds_no_memory_summary_or_settings_and_writes_none():
    memory, summaries = Memory(), Summaries()
    client, brain = guest_brain([["Sure."]], memory=memory, summaries=summaries)
    brain.history.extend([{"role": "user", "content": "[x] my secret plan"},
                          {"role": "assistant", "content": "Noted."}])
    await run(brain, "what do you remember about Dilshan")
    request = client.requests[0]
    blob = json.dumps(request)
    assert "hunter2" not in blob and "secret plan" not in blob and "LIVE SETTINGS" not in blob
    assert [m["role"] for m in request["messages"]] == ["user"]
    assert memory.touched == [] and summaries.ended == []
    assert len(brain.history) == 2  # the owner's history is as it was


async def test_guest_history_is_separate_trimmed_and_never_summarised():
    summaries = Summaries()
    client, brain = guest_brain([[f"Reply {n}."] for n in range(9)], summaries=summaries)
    for n in range(8):
        await run(brain, f"Question {n}")
    assert brain.history == []
    assert len(brain.guest_history) == 12 and brain.guest_history[0]["role"] == "user"
    second = client.requests[1]
    assert [m["role"] for m in second["messages"]] == ["user", "assistant", "user"]  # it remembers its own turns
    brain.reset()
    assert brain.guest_history == [] and summaries.ended == [[]]  # reset noted only the owner's (empty) history
    await run(brain, "Again")
    assert [m["role"] for m in client.requests[-1]["messages"]] == ["user"]


async def test_an_owner_turn_never_sees_guest_turns():
    client, brain = guest_brain([["Guest reply."], ["Owner reply."]])
    await run(brain, "guest asks something")
    await run(brain, "owner asks", guest=False, check=SpeakerCheck.done(result("match")))
    assert "guest asks something" not in json.dumps(client.requests[1])
    assert [m["role"] for m in brain.history] == ["user", "assistant"]
    assert "guest asks something" not in json.dumps(brain.history)


async def test_a_failed_guest_turn_is_not_kept():
    client, brain = guest_brain([])
    client.replies.append(RuntimeError("network"))

    def boom(**params):
        raise RuntimeError("network")

    client.beta.messages.stream = boom
    with pytest.raises(RuntimeError):
        await run(brain)
    assert brain.guest_history == [] and brain.history == []


async def test_a_guest_can_use_an_allowed_tool_and_it_is_logged_as_a_guest(tmp_path):
    weather = Named("get_weather")
    client, brain = guest_brain([tool_round(tool_use("t1", "get_weather")), ["Sunny."]], tools=[weather])
    brain.policy.actions = ActionLog(tmp_path / "actions.jsonl")
    assert await run(brain) == "Sunny."
    assert weather.calls == [{}]
    entry = brain.policy.actions.read()[0]
    assert (entry["source"], entry["tool"]) == ("guest", "get_weather")


@pytest.mark.parametrize("name", OTHER + ["web_search", "web_fetch", "nope"])
async def test_any_other_tool_name_is_refused_before_lookup(name):
    tool = Named(name)
    client, brain = guest_brain([tool_round(tool_use("t1", name)), ["I can't."]], tools=[tool])
    assert await run(brain) == "I can't."
    assert tool.calls == []
    sent = client.requests[1]["messages"][-1]["content"][0]
    assert sent["is_error"] and sent["content"] == "Error: not allowed"


async def test_about_arvex_for_a_guest_is_limited_to_the_safe_topics(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text("Roadmap: a happy future.")
    (tmp_path / "docs" / "setup.md").write_text("Dilshan lives at a secret place.")
    about = AboutArvexTool(root=tmp_path)
    client, brain = guest_brain([tool_round(tool_use("t1", "about_arvex", topic="docs", query="Dilshan"),
                                            tool_use("t2", "about_arvex", topic="roadmap")), ["Ok."]],
                                tools=[about])
    await run(brain)
    docs, roadmap = client.requests[1]["messages"][-1]["content"]
    assert docs["content"] == "Error: not allowed" and "secret place" not in str(client.requests[1])
    assert "happy future" in roadmap["content"]
    schema = next(t for t in client.requests[0]["tools"] if t["name"] == "about_arvex")
    assert schema["input_schema"]["properties"]["topic"]["enum"] == ["settings", "changelog", "roadmap"]
    assert "depth" not in schema["input_schema"]["properties"]


def test_the_allow_list_is_exactly_the_spec_and_filters_schemas():
    assert GUEST_TOOLS == {"get_weather", "set_timer", "cancel_timer", "timers_left", "coin", "about_arvex"}
    schemas = [{"name": n, "description": "", "input_schema": {"type": "object", "properties": {}}}
               for n in ("remember", "web_search", "get_weather", "email_send")]
    assert [s["name"] for s in guest_schemas(schemas)] == ["get_weather"]


async def test_in_all_mode_a_guest_can_only_chat_and_hears_the_lock_line():
    weather = Named("get_weather")
    client, brain = guest_brain([tool_round(tool_use("t1", "get_weather")), ["Done."]], mode="all", tools=[weather])
    said = await run(brain)
    assert weather.calls == []
    assert VOICE_LOCK_NO_MATCH["all"].format(user_name="Dilshan") in said


# --- timers ----------------------------------------------------------------------------------------------------
async def test_a_guest_sees_and_cancels_only_guest_timers():
    skill = TimerSkill()
    await skill.set_timer(600, "pasta")  # Dilshan's
    assert skill.left("", guest=True) == "You have no timers running."
    assert (await skill.cancel("", "", guest=True))[1] is False and len(skill.items) == 1
    await skill.set_timer(300, "egg", guest=True)
    assert "pasta" not in skill.left("", guest=True) and "egg" in skill.left("", guest=True)
    assert "pasta" in skill.left("") and "egg" in skill.left("")  # Dilshan sees both
    said, ok = await skill.cancel("", "", guest=True)
    assert ok and "egg" in said and [i.label for i in skill.items] == ["pasta"]


async def test_the_timer_tools_pass_the_guest_flag():
    skill = TimerSkill()
    tools = {t.name: t for t in skill.tools()}
    await tools["set_timer"].run({"seconds": 60}, ToolContext(guest=True))
    assert skill.items[0].guest
    await tools["set_timer"].run({"seconds": 90}, ToolContext())
    assert [i.guest for i in skill.items] == [True, False]
    assert "1 minute 30 seconds" not in (await tools["timers_left"].run({}, ToolContext(guest=True))).text
    assert "1 minute 30 seconds" in (await tools["timers_left"].run({}, ToolContext())).text
    said = await tools["cancel_timer"].run({}, ToolContext(guest=True))
    assert said.ok and [i.guest for i in skill.items] == [False]


# --- the assistant ---------------------------------------------------------------------------------------------
class SpyBrain:
    """Records how it was called; has what Assistant reads from a real Brain."""

    def __init__(self, mode="actions"):
        self.policy = ToolPolicy(voice_lock=mode)
        self.user_name = "Dilshan"
        self.history: list[dict] = []
        self.guest_history: list[dict] = []
        self.calls: list[tuple] = []
        self.resets = 0

    def reset(self):
        self.resets += 1

    async def reply(self, text, speaker=None, guest=False):
        self.calls.append((text, guest))
        history = self.guest_history if guest else self.history
        yield "Guest answer. " if guest else "Owner answer. "
        history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": "ok"}])


class Probe(Skill):
    """A skill that would answer anything; it must never run on a guest turn."""

    name = "probe"

    def __init__(self):
        self.ran = 0

    def match(self, text):
        return text

    async def run(self, ctx, request):
        self.ran += 1
        return "Probe ran."


def build(mode="actions", tmp_path=None, **kw):
    brain = SpyBrain(mode)
    probe = Probe()
    actions = ActionLog(tmp_path / "actions.jsonl") if tmp_path else None
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), follow_up_seconds=0,
                          skills=[GuestModeSkill(), CoinSkill(), probe], actions=actions, **kw)
    assistant.skill_context.assistant = assistant
    return assistant, brain, probe


def wake(text, check):
    return Event("wake", text, speaker=check)


async def hear(assistant, text, check):
    await assistant._handle(wake(text, check))
    return " ".join(assistant.hub.of_type("transcript") and [m["text"] for m in assistant.hub.of_type("transcript")
                                                              if m.get("role") == "assistant" and m.get("final")][-1:])


async def test_a_guest_voice_skips_every_local_command_and_skill_and_logs_the_verdict(tmp_path):
    assistant, brain, probe = build(tmp_path=tmp_path)
    for text in ("what do you remember", "what were we talking about", "start meeting notes", "open spotify"):
        await assistant._handle(wake(text, guest_check()))
    assert probe.ran == 0
    assert brain.calls == [(t, True) for t in ("what do you remember", "what were we talking about",
                                               "start meeting notes", "open spotify")]
    entries = assistant.actions.read()
    assert len(entries) == 4
    assert entries[0] == {**entries[0], "source": "guest", "tool": "guest_turn", "speaker": "no_match",
                          "speaker_score": 0.31}
    assert "what do you" not in json.dumps(entries)  # the words are never logged


async def test_dilshan_and_unknown_voices_take_the_owner_path(tmp_path):
    assistant, brain, probe = build(tmp_path=tmp_path)
    await assistant._handle(wake("hello", SpeakerCheck.done(result("match"))))
    await assistant._handle(wake("hello again", SpeakerCheck.done(result("unknown", "wake", "no_voiceprint"))))
    assert probe.ran == 2 and brain.calls == [] and assistant.actions.read() == []


async def test_lock_off_and_guest_mode_off_never_use_guest_mode():
    for mode, guest_mode in (("off", True), ("actions", False)):
        assistant, brain, probe = build(mode)
        brain.policy.guest_mode = guest_mode
        await assistant._handle(wake("hello", guest_check()))
        assert probe.ran == 1 and brain.calls == []


async def test_a_guest_turn_is_timed_for_the_tv_and_an_owner_turn_is_not():
    assistant, _, _ = build("actions")
    heard = []
    assistant.on_guest = lambda: heard.append(1)
    await assistant._handle(wake("hello", SpeakerCheck.done(result("match"))))
    assert assistant.guest_heard_at is None and heard == []
    before = time.time()
    await assistant._handle(wake("hello", guest_check()))
    assert assistant.guest_heard_at is not None and assistant.guest_heard_at >= before
    assert heard == [1]  # the TV board hides the cards already up


async def test_a_broken_guest_listener_never_breaks_the_turn():
    assistant, _, _ = build("actions")

    def boom():
        raise RuntimeError("listener")

    assistant.on_guest = boom
    await assistant._handle(wake("hello", guest_check()))
    assert assistant.guest_heard_at is not None


async def test_a_typed_or_hotkey_turn_in_actions_mode_is_never_a_guest_turn():
    assistant, brain, probe = build("actions")
    await assistant._handle(Event("ask", "hello", trigger="typed"))
    await assistant._handle(Event("wake", "hello", speaker=SpeakerCheck.done(result("no_match", "hotkey"))))
    assert probe.ran == 2 and brain.calls == []


async def test_a_slow_voice_check_falls_back_to_the_owner_path(monkeypatch):
    import arvex.assistant as module

    monkeypatch.setattr(module, "GUEST_WAIT_SECONDS", 0.05)
    assistant, brain, probe = build("actions")

    async def never():
        await asyncio.sleep(5)

    check = SpeakerCheck("wake", asyncio.ensure_future(never()))
    started = asyncio.get_running_loop().time()
    # Every real wait is capped by the guest wait; the stub only ignores what the check would take.
    assert await assistant._guest_turn(SpeakerCheck("wake", asyncio.ensure_future(never()))) is False
    assert asyncio.get_running_loop().time() - started < 1.0
    await assistant._handle(wake("hello", check))
    assert probe.ran == 1 and brain.calls == []
    check._task.cancel()


async def test_a_guest_saying_guest_mode_off_is_refused_with_no_api_call():
    assistant, brain, _ = build("actions")
    for text, line in (("guest mode off", GUEST_MODE_REFUSED.format(user_name="Dilshan")),
                       ("turn guest mode on", ALREADY_ON), ("is guest mode on?", GUEST_ASKS)):
        assert await hear(assistant, text, guest_check()) == line
    assert brain.calls == [] and brain.policy.guest_mode is True


async def test_a_guest_can_flip_a_coin_but_not_use_other_skills():
    assistant, brain, probe = build("actions")
    said = await hear(assistant, "flip a coin", guest_check())
    assert said.strip(".") in ("Heads", "Tails") and brain.calls == [] and probe.ran == 0


async def test_a_pending_skill_question_is_not_answered_by_a_guest_voice():
    class Asks(Skill):
        name = "asks"

        def __init__(self):
            self.answers = []
            self.pending = SimpleNamespace(line="Shall I?", answer=self._answer)

        async def _answer(self, yes):
            self.answers.append(yes)
            return ""

        def take_question(self, busy):
            question, self.pending = self.pending, None
            return question

    skill = Asks()
    assistant, _, _ = build("actions")
    assistant.skills.append(skill)
    assistant._heard_reply = []

    async def listen(timeout, follow_up=False, barge_in=False, trigger="wake"):
        assistant._turn_check = guest_check()
        assistant._heard_confidence = 0.99
        return "yes"

    assistant._listen = listen
    assert await assistant._ask_skill_question() == (None, "")
    assert skill.answers == [False]


async def test_guest_history_is_cleared_when_the_exchange_ends():
    assistant, brain, _ = build("actions")
    await assistant._handle(wake("hello", guest_check()))
    assert brain.guest_history == []
    assert brain.calls == [("hello", True)]


async def test_a_cut_off_guest_reply_edits_the_guest_history_not_the_owners():
    assistant, brain, _ = build("actions")
    brain.history[:] = [{"role": "user", "content": "owner q"}, {"role": "assistant", "content": "owner a"}]
    brain.guest_history[:] = [{"role": "user", "content": "guest q"}, {"role": "assistant", "content": "guest a"}]
    assistant._heard_reply = ["Part one."]
    await assistant._keep_heard_part(None, guest=True)
    assert brain.guest_history[-1]["content"] == "Part one. (cut off by the user)"
    assert brain.history[-1]["content"] == "owner a"
    assistant._heard_reply = []
    await assistant._keep_heard_part(None, guest=True)
    assert brain.guest_history == [] and len(brain.history) == 2  # nothing heard: the guest's question is dropped


async def test_the_stop_command_is_not_a_guest_turn():
    assistant, brain, probe = build("actions")
    await assistant._handle(wake("emergency stop", guest_check()))
    assert brain.calls == []


# --- the owner's voice command -------------------------------------------------------------------------------
class Wired:
    def __init__(self, lock="actions", print_saved=True):
        self.brain = SpyBrain(lock)
        self.voice_lock = SimpleNamespace(has_voiceprint=lambda: print_saved)


async def command(wired, text, speaker=None):
    skill = GuestModeSkill()
    found = skill.match(text)
    assert found is not None
    ctx = SkillContext(assistant=wired, speaker=speaker)
    return await skill.run(ctx, found)


async def test_dilshan_turns_guest_mode_off_and_on_and_asks():
    wired = Wired()
    wired.brain.guest_history.append({"role": "user", "content": "x"})
    assert await command(wired, "guest mode off") == "Guest mode is off until I restart."
    assert wired.brain.policy.guest_mode is False and wired.brain.guest_history == []
    assert await command(wired, "guest mode off") == "Guest mode is already off."
    assert await command(wired, "is guest mode on") == ASK_OFF
    assert await command(wired, "guest mode on") == "Guest mode is on until I restart."
    assert await command(wired, "enable guest mode") == "Guest mode is already on."
    assert await command(wired, "is guest mode on") == ASK_ON


async def test_the_question_explains_when_guest_mode_cannot_kick_in():
    assert await command(Wired("off"), "is guest mode on") == ASK_ON_LOCK_OFF
    assert await command(Wired("actions", print_saved=False), "is guest mode on") == ASK_ON_NO_PRINT


def test_turning_it_off_is_a_confirm_command_and_the_rest_are_safe():
    skill = GuestModeSkill()
    assert skill.tier_for("off") is Tier.CONFIRM
    assert skill.tier_for("on") is Tier.SAFE and skill.tier_for("ask") is Tier.SAFE


async def test_off_from_a_guest_voice_never_reaches_the_skill_and_a_hotkey_press_in_actions_mode_does():
    assistant, brain, _ = build("actions")
    skill = find_skill([GuestModeSkill()], "guest mode off")
    assert skill is not None
    held = await assistant._locked_line(Tier.CONFIRM, guest_check())
    assert held == VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")
    hotkey = SpeakerCheck.done(result("unknown", "hotkey", "no_audio"))
    assert await assistant._locked_line(Tier.CONFIRM, hotkey) is None


async def test_the_owner_prompt_and_settings_block_mention_guest_mode():
    from arvex.selfstate import SelfState

    assert "Guest mode" in SYSTEM_PROMPT
    state = SelfState(guest_policy=ToolPolicy())
    assert any(x.startswith("Guest mode (") and x.endswith(": on.") and "never guests" in x for x in state.lines())
    state.guest_policy.guest_mode = False
    assert any(x.startswith("Guest mode (") and x.endswith(": off.") for x in state.lines())
    assert not any(line.startswith("Guest mode") for line in SelfState().lines())


async def test_a_family_voice_gets_the_family_tools_and_a_stranger_the_guest_ones():
    from arvex.guest import GUEST_TOOLS
    from arvex.voiceroles import FAMILY_LINE, FAMILY_TOOLS

    assistant, brain, probe = build("actions")
    brain.guest_tools, brain.guest_line = GUEST_TOOLS, ""
    amma = SpeakerCheck.done(SpeakerResult("no_match", "wake", 0.3, "ok", speaker="amma", role="family"))
    await assistant._handle(wake("turn the volume up", amma))
    assert brain.calls[-1] == ("turn the volume up", True) and probe.ran == 0  # still the no-personal-context path
    assert brain.guest_tools == FAMILY_TOOLS and brain.guest_line == FAMILY_LINE
    await assistant._handle(wake("hello", guest_check()))
    assert brain.guest_tools == GUEST_TOOLS and brain.guest_line == ""
