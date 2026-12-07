"""Every ARVEX step that sends real mouse or keyboard input goes through the hand-over (#2134). Fakes only: no real
input is ever sent, no microphone opens."""

import asyncio
import re
from pathlib import Path

from arvex.confirm import ESCAPE, PHONE, PLAYED, SILENCE, SPEECH, TAP, TYPED, Heard
from arvex.handover import ANNOUNCE, CARRY_ON, HAND_BACK, STOPPED, Handover
from arvex.handover_assistant import _Voice, handover_for
from arvex.skills import SkillContext
from arvex.skills.keyboard import DONE, KeyboardSkill, parse_combo
from arvex.tools import ToolContext
from tests.handover_fakes import Clock, Desk
from tests.test_skill_keyboard import FakeKeyboard

ARVEX = Path(__file__).resolve().parents[1] / "arvex"
# The files that may send real input, and why each one needs no hand-over of its own.
SENDERS = {
    "winput.py": "the SendInput structs themselves",
    "aircontrol.py": "Air Control moves the mouse for Dilshan's own hand; the input is his",
    "skills/_pc_windows.py": "one media key (play, pause, volume): no window, no cursor, nothing to hand back",
    "skills/_keyboard_windows.py": "the keyboard adapter: only the two keyboard tools call it, through the hand-over",
}
_SENDS = re.compile(r"\b(?:winput|send_keys|SendInput|keybd_event|mouse_event|SetCursorPos|pyautogui|pynput)\b")


def test_every_input_sender_is_known():
    found = {str(p.relative_to(ARVEX)).replace("\\", "/") for p in ARVEX.rglob("*.py")
             if _SENDS.search(p.read_text(encoding="utf-8"))}
    found.discard("handover_windows.py")  # reads the cursor and puts it back; it sends no input
    assert found <= set(SENDERS), f"new input sender(s) {found - set(SENDERS)}: take them through arvex/handover.py"


class Rig:
    def __init__(self, answers=()):
        self.clock = Clock()
        self.desk = Desk(self.clock, last_input=self.clock.t - 5)
        self.said, self.asked, self.shown = [], [], []
        self.answers = list(answers)

    async def say(self, line):
        self.said.append(line)

    async def ask(self, line):
        self.asked.append(line)
        return self.answers.pop(0) if self.answers else ""

    async def show(self, card):
        self.shown.append(card)

    def handover(self):
        return Handover(self.desk, self.say, self.ask, self.show, clock=self.clock, sleep=self.clock.sleep)


def keyboard(rig, adapter=None):
    adapter = adapter or FakeKeyboard()
    skill = KeyboardSkill(adapter, wait=0.0)
    skill.setup(SkillContext())
    tools = {t.name: t for t in skill.tools()}
    for tool in tools.values():
        tool.handover = rig.handover
    return adapter, tools


async def test_typing_announces_sends_and_hands_back():
    rig = Rig()
    adapter, tools = keyboard(rig)
    result = await tools["type_text"].run({"text": "hello"}, ToolContext(user_text="type hello"))
    assert result.text == DONE and adapter.typed == ["hello"]
    assert rig.said == [ANNOUNCE.format(reason="typing your text", seconds=5), HAND_BACK]
    assert [c["on"] for c in rig.shown] == [True, False]
    assert ("cursor", (300, 400)) in rig.desk.put_back


async def test_a_key_press_names_the_keys():
    rig = Rig()
    adapter, tools = keyboard(rig)
    assert (await tools["press_keys"].run({"keys": "ctrl+s"}, ToolContext(user_text="press ctrl s"))).text == DONE
    assert rig.said[0] == ANNOUNCE.format(reason=f"pressing {parse_combo('ctrl+s').spoken()}", seconds=5)


async def test_he_moved_in_and_said_stop_so_nothing_is_typed():
    rig = Rig(answers=["no stop"])
    adapter, tools = keyboard(rig)
    calls = []

    def idle():  # still while ARVEX waits, then he grabs the mouse just before the input would go
        calls.append(1)
        return 5.0 if len(calls) == 1 else -1.0

    rig.desk.idle_seconds = idle
    result = await tools["type_text"].run({"text": "hello"}, ToolContext(user_text="type hello"))
    assert not result.ok and adapter.typed == []
    assert rig.asked == [CARRY_ON] and rig.said[-1] == STOPPED


async def test_refused_steps_never_announce():
    rig = Rig()
    adapter, tools = keyboard(rig, FakeKeyboard(password=True))
    result = await tools["type_text"].run({"text": "hello"}, ToolContext(user_text="type hello"))
    assert not result.ok and rig.said == [] and rig.shown == []


async def test_without_a_screen_the_input_goes_as_before():
    adapter, tools = keyboard(Rig())
    for tool in tools.values():
        tool.handover = lambda: None
    assert (await tools["type_text"].run({"text": "hi"}, ToolContext(user_text="type hi"))).text == DONE
    assert adapter.typed == ["hi"]


def test_the_tools_allow_time_for_the_hand_over():
    _adapter, tools = keyboard(Rig())
    # announce ~4 s + still-wait up to 30 s + "carry on?" ~3 s + listening 5 s + transcription fit in pre_send, and the
    # send and the hand-back fit in what is left of the timeout
    assert all(tool.pre_send >= 40 and tool.timeout - tool.pre_send >= 10 for tool in tools.values())


async def test_a_slow_carry_on_question_ends_before_the_send_never_during_it():
    rig = Rig()
    adapter, tools = keyboard(rig)
    moved, real_cursor = [], rig.desk.cursor
    rig.desk.cursor = lambda: moved.append(True) or real_cursor()  # read after the still wait; then he moves
    rig.desk.idle_seconds = lambda: -1.0 if moved else 5.0

    async def slow_ask(line):
        rig.asked.append(line)
        await asyncio.sleep(1)  # real time: the deadline below fires first
        return "yes"

    rig.ask = slow_ask
    tool = tools["type_text"]
    tool.pre_send = 0.05
    result = await tool.run({"text": "hello"}, ToolContext(user_text="type hello"))
    assert result.text == tool.TOO_SLOW and adapter.typed == []
    assert rig.asked == [CARRY_ON] and rig.said[-1] == STOPPED and rig.shown[-1]["on"] is False


def test_the_keyboard_deadline_runs_on_python_3_10():
    # asyncio.timeout and timeout_at came in 3.11; pyproject still says >=3.10 and CI runs 3.10.
    source = (ARVEX / "skills" / "_keyboard_tools.py").read_text(encoding="utf-8")
    assert not re.search(r"asyncio\.timeout(?:_at)?\(", source)


# ------------------------------------------------------------------ the assistant's voice and ears

class FakeIO:
    def __init__(self, asked, heard=None):
        self.asked, self.heard, self.said = asked, heard, []

    async def say(self, line):
        self.said.append(line)

    async def ask(self, line):
        return self.asked

    async def hear(self, timeout):
        assert timeout == 5.0
        return self.heard


async def test_the_voice_turns_answers_into_words():
    assert await _Voice(FakeIO(Heard(PLAYED), Heard(SPEECH, "yes carry on"))).ask(CARRY_ON) == "yes carry on"
    assert await _Voice(FakeIO(Heard(TAP))).ask(CARRY_ON) == "yes"
    assert await _Voice(FakeIO(Heard(PHONE))).ask(CARRY_ON) == "yes"
    assert await _Voice(FakeIO(Heard(ESCAPE))).ask(CARRY_ON) == "stop"
    assert await _Voice(FakeIO(Heard(TYPED, "go ahead"))).ask(CARRY_ON) == "go ahead"
    assert await _Voice(FakeIO(Heard(PLAYED), Heard(SILENCE))).ask(CARRY_ON) == ""


def test_no_handover_without_an_assistant_hub_or_desktop(monkeypatch):
    assert handover_for(None) is None
    assert handover_for(type("A", (), {"hub": None})()) is None
    monkeypatch.setattr("arvex.handover_windows.sys.platform", "linux")
    assert handover_for(type("A", (), {"hub": object()})()) is None


def test_with_a_desktop_it_uses_the_hub_for_the_card():
    class Hub:
        async def broadcast(self, message):
            pass

    hub = Hub()
    made = handover_for(type("A", (), {"hub": hub})(), desktop=Desk(Clock()), io=FakeIO(Heard(TAP)))
    assert isinstance(made, Handover) and made._show == hub.broadcast


def test_the_skill_builds_it_from_the_assistant_at_send_time(monkeypatch):
    skill = KeyboardSkill(FakeKeyboard(), wait=0.0)
    ctx = SkillContext()
    skill.setup(ctx)
    assert skill._handover() is None  # no assistant yet
    seen = []
    monkeypatch.setattr("arvex.skills._keyboard_skill.handover_for", lambda a: seen.append(a) or "made")
    ctx.assistant = object()
    assert skill._handover() == "made" and seen == [ctx.assistant]
