"""The hand-over's safety review (PR 2159, #2134): a plain yes only, the checks run again right before the keys go,
Escape or "stop" ends the step, and the lines are spoken inside the assistant's question window. Fakes only: no real
input is ever sent, no microphone opens."""

import asyncio

import pytest

from arvex.assistant_parts.approvals import ApprovalsMixin
from arvex.assistant_parts.constants import OFF
from arvex.confirm import ESCAPE, TAP, TYPED, Heard
from arvex.handover import BUSY, STOPPED, Handover, HandoverStopped, is_yes
from arvex.handover_assistant import _Voice, handover_for
from arvex.hub import THINKING
from arvex.skills._keyboard_text import MODIFIER_HELD, MOVED, NO_PASSWORD
from arvex.skills.keyboard import Focus as FocusInfo
from arvex.tools import ToolContext
from tests.handover_fakes import Clock, Desk
from tests.test_handover_steps import Rig, keyboard
from tests.test_skill_keyboard import FakeKeyboard


@pytest.mark.parametrize("answer", ["yes", "yes, carry on", "Carry on.", "go ahead", "yeah", "okay",
                                    "yes please", "yes sir, continue"])
def test_a_plain_yes_carries_on(answer):
    assert is_yes(answer)


@pytest.mark.parametrize("answer", ["no, don't carry on", "yeah no", "yes stop", "yes, wait", "carry on? no",
                                    "please", "", "don't", "cancel that", "yes, hang on", "Yes, don’t",
                                    "okay just a sec", "yeah, pause", "ok later", "yeah, one sec",
                                    "yes, in a minute"])
def test_a_no_word_anywhere_is_a_no(answer):
    assert not is_yes(answer)


async def test_a_desk_that_never_went_still_is_left_alone():
    """Main's hand-over (#2113): a desk still busy after MAX_WAIT is never touched and nothing is asked."""
    rig = Rig()
    rig.desk.idle_seconds = lambda: 0.0  # he kept moving the whole wait (held Ctrl repeats too)
    with_turn = []
    with pytest.raises(HandoverStopped):
        async with rig.handover().take("x"):
            with_turn.append(True)  # never reached
    assert rig.asked == [] and with_turn == [] and rig.said[-1] == BUSY


async def test_escape_or_stop_during_the_announce_ends_the_step():
    rig = Rig()
    handover = Handover(rig.desk, rig.say, rig.ask, rig.show, clock=rig.clock, sleep=rig.clock.sleep,
                        stopped=lambda: True)
    sent = []
    with pytest.raises(HandoverStopped):
        async with handover.take("x") as turn:
            await turn.check()
            sent.append(True)  # never reached
    assert sent == [] and rig.asked == [] and rig.said[-1] == STOPPED


class ChangesDuringTheWait(FakeKeyboard):
    """A keyboard whose front window changes the moment ARVEX starts announcing."""

    def __init__(self, change):
        super().__init__()
        self.change, self.announced = change, False

    def focus(self):
        if not self.announced or self.change is None:
            return super().focus()
        return FocusInfo(*{"password": (42, True, self.exe), "moved": (43, False, self.exe)}[self.change])


async def run_with_a_change(change=None, held=False, cancel=False):
    rig = Rig()
    adapter = ChangesDuringTheWait(change)
    _adapter, tools = keyboard(rig, adapter)
    ctx = ToolContext(user_text="type hello")
    say = rig.say

    async def announce(line):
        adapter.announced = True
        adapter.held = 1000 if held else 0  # he holds Ctrl through the countdown
        if cancel:
            ctx.cancelled.set()
        await say(line)

    rig.say = announce
    return await tools["type_text"].run({"text": "hello"}, ctx), adapter


@pytest.mark.parametrize("change, held, cancel, said", [
    ("password", False, False, NO_PASSWORD),  # he clicked into the password box during the countdown
    ("moved", False, False, MOVED),  # another window came to the front
    (None, True, False, MODIFIER_HELD),  # Ctrl held: Enter would have been Ctrl+Enter
    (None, False, True, "Cancelled."),
])
async def test_the_checks_run_again_right_before_the_keys_go(change, held, cancel, said):
    result, adapter = await run_with_a_change(change, held, cancel)
    assert not result.ok and result.text == said and adapter.typed == []


class Assistant(ApprovalsMixin):
    """The real question window (`ApprovalsMixin.question_window`) on a fake assistant."""

    def __init__(self):
        self._confirm_events, self._question_started, self.flushed = None, True, 0
        self.events = asyncio.Queue()
        self.modes, self.states = [], []
        self.hub = self

    def _flush_reply(self):
        self.flushed += 1

    def _set_mode(self, mode):
        self.modes.append(mode)

    async def set_state(self, state):
        self.states.append(state)


class Events:
    def __init__(self, *heard):
        self.heard = list(heard)

    def _next(self):
        return self.heard.pop(0) if self.heard else None


async def test_the_take_runs_in_the_question_window_so_its_lines_are_spoken():
    a = Assistant()
    voice = _Voice(Events(), a)
    async with voice.window():
        assert isinstance(a._confirm_events, asyncio.Queue) and a._question_started is False and a.flushed == 1
        a._confirm_events.put_nowait(type("E", (), {"kind": "ask", "text": "what time is it"})())
        a._confirm_events.put_nowait(type("E", (), {"kind": "stop"})())
    assert a._confirm_events is None and a.events.qsize() == 1  # the typed question is the next turn; Escape is spent


async def test_the_face_leaves_listening_when_the_take_ends():
    a = Assistant()
    async with _Voice(Events(), a).window():
        assert a.modes == [] and a.states == []
    assert a.modes == [OFF] and a.states == [THINKING]  # a silent "carry on?" must not leave the face on listening


async def test_an_open_question_window_is_used_as_it_is():
    a = Assistant()
    a._confirm_events = opened = asyncio.Queue()
    async with _Voice(Events(), a).window():
        pass
    assert a._confirm_events is opened and a.flushed == 0 and a.modes == []


def test_stopped_reads_escape_and_a_typed_stop():
    assert _Voice(Events(Heard(TAP), Heard(ESCAPE))).stopped()
    assert _Voice(Events(Heard(TYPED, "Stop."))).stopped()
    assert not _Voice(Events(Heard(TYPED, "what time is it"))).stopped()
    assert not _Voice(Events()).stopped() and not _Voice(object()).stopped()


def test_handover_for_wires_the_window_and_stop():
    class Hub:
        async def broadcast(self, message):
            pass

    made = handover_for(type("A", (), {"hub": Hub()})(), desktop=Desk(Clock()), io=Events())
    assert made._window is not None and made._stopped is not None
