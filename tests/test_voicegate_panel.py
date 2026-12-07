"""The voice gate panel on the face (#898): the voice commands, the event sent on open, and "close that".

No mic, speakers or API key. The face side is tests/test_web_gate_panel.py.
"""

import pytest

from arvex.assistant import Assistant
from arvex.hub import UIHub
from arvex.memory import SAID_PAGE_CLOSED, SAID_PAGE_OPEN, MemoryStore
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.voicegate import SAID_GATE_OFF, SAID_NONE, SAID_SHOWN, VoiceGateSkill
from arvex.speakergate import ANYONE, GateConfig, SpeakerGate
from arvex.store import Store

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_speakergate import ADULT, FakeMedia, make_gate, verdict

SHOW = ["show ignored voices", "Show the ignored voices.", "ARVEX, show the voice gate", "open the voice gate",
        "Hey Arvex, can you show me the ignored voices please", "pull up the voice gate panel"]
HIDE = ["hide ignored voices", "Hide the voice gate.", "close the voice gate", "Arvex, close the ignored voices"]
CLOSE_THAT = ["Close that", "close this", "hide it", "close the panel"]


def skill_with(hub):
    skill = VoiceGateSkill()
    skill.setup(SkillContext(hub=hub))
    return skill


# --- the gate's event ----------------------------------------------------------------------------------------


async def test_the_event_carries_the_thresholds_and_still_no_audio_text_or_names(tmp_path):
    gate, _ = make_gate(tmp_path, ADULT, threshold=0.45, media_threshold=0.6)
    await verdict(gate)
    event = gate.event()
    assert set(event) == {"type", "items", "threshold", "media_threshold"}
    assert (event["threshold"], event["media_threshold"]) == (0.45, 0.6)
    assert set(event["items"][0]) == {"at", "score", "media"}


def test_without_voice_checking_the_event_has_no_thresholds():
    assert SpeakerGate().event() == {"type": "voices_ignored", "items": [], "threshold": None,
                                     "media_threshold": None}


# --- the matcher ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", SHOW)
def test_show_phrases_open_the_panel(text):
    assert find_skill([skill_with(UIHub())], text)[1] == "show"


@pytest.mark.parametrize("text", HIDE)
def test_hide_phrases_close_the_panel(text):
    assert find_skill([skill_with(UIHub())], text)[1] == "hide"


@pytest.mark.parametrize("text", CLOSE_THAT)
def test_close_that_is_ours_only_while_the_gate_panel_is_up(text):
    hub = UIHub()
    skill = skill_with(hub)
    assert find_skill([skill], text) is None
    hub.note_panel("memory", True)
    assert find_skill([skill], text) is None
    hub.note_panel("gate", True)
    assert find_skill([skill], text)[1] == "hide"


@pytest.mark.parametrize("text", ["show my memories", "show the voices", "show me the gate", "open the gate",
                                  "show ignored voices from yesterday", "close the door", "who is the voice gate"])
def test_other_speech_is_left_alone(text):
    assert find_skill([skill_with(UIHub())], text) is None


def test_close_the_list_stays_with_the_list_card_while_the_panel_is_up():
    hub = UIHub()
    hub.note_panel("gate", True)
    assert find_skill([skill_with(hub)], "close the list") is None


@pytest.mark.parametrize("text, request_", [("Who did you hear?", "who"), ("who did you ignore", "who"),
                                            ("listen to anyone", ANYONE), ("only listen to me", "enrolled")])
def test_the_old_commands_still_match_with_the_panel_open(text, request_):
    hub = UIHub()
    hub.note_panel("gate", True)
    assert find_skill([skill_with(hub)], text)[1] == request_


def test_no_other_skill_takes_the_panel_phrases_first():
    hub = UIHub()
    skills = load_skills(SkillContext(hub=hub))
    for text in SHOW + HIDE:
        assert find_skill(skills, text)[0].name == "voicegate", text
    hub.note_panel("gate", True)
    for text in CLOSE_THAT:
        assert find_skill(skills, text)[0].name == "voicegate", text


# --- the skill on its own ------------------------------------------------------------------------------------


class _Holder:
    def __init__(self, gate):
        self.speaker_gate = gate


async def test_show_opens_the_panel_then_sends_the_list_as_it_is_now(tmp_path):
    hub = RecordingHub()
    gate, _ = make_gate(tmp_path, ADULT, media=FakeMedia(True))
    await verdict(gate)  # ignored before anything was shown
    said = await skill_with(hub).run(SkillContext(hub=hub, assistant=_Holder(gate)), "show")
    assert said == SAID_SHOWN
    assert [m["type"] for m in hub.sent] == ["panel", "voices_ignored"]
    assert hub.sent[0] == {"type": "panel", "name": "gate", "open": True}
    assert hub.sent[1] == gate.event() and hub.sent[1]["items"][0]["media"] is True
    assert hub.panel == "gate"


async def test_show_with_nothing_ignored_says_so(tmp_path):
    hub = RecordingHub()
    gate, _ = make_gate(tmp_path, ADULT)
    assert await skill_with(hub).run(SkillContext(hub=hub, assistant=_Holder(gate)), "show") == SAID_NONE
    assert hub.of_type("voices_ignored")[0]["items"] == []


@pytest.mark.parametrize("assistant", [None, _Holder(None), _Holder(SpeakerGate(GateConfig(ANYONE)))])
async def test_show_without_voice_checking_opens_an_empty_panel(assistant):
    hub = RecordingHub()
    said = await skill_with(hub).run(SkillContext(hub=hub, assistant=assistant), "show")
    assert said == SAID_GATE_OFF
    assert hub.of_type("panel") == [{"type": "panel", "name": "gate", "open": True}]
    assert hub.of_type("voices_ignored") == [SpeakerGate().event()]


async def test_hide_closes_the_panel(tmp_path):
    hub = RecordingHub()
    hub.note_panel("gate", True)
    assert await skill_with(hub).run(SkillContext(hub=hub), "hide") == SAID_PAGE_CLOSED
    assert hub.sent == [{"type": "panel", "name": "gate", "open": False}] and hub.panel is None


def test_the_hub_keeps_one_panel_and_ignores_unknown_names():
    hub = UIHub()
    hub.note_panel("gate", True)
    hub.note_panel("memory", True)
    assert hub.panel == "memory"
    hub.note_panel("gate", False)  # the gate panel was already replaced
    assert hub.panel == "memory"
    hub.note_panel("__proto__", True)
    hub.note_panel("memory", False)
    assert hub.panel is None


def test_the_panel_is_forgotten_when_the_last_face_goes_away():
    hub = UIHub()
    first, second = object(), object()
    hub.add_client(first)
    hub.add_client(second)
    hub.note_panel("gate", True)
    hub.remove_client(first)  # another window still shows it
    assert hub.panel == "gate"
    hub.remove_client(second)  # a reload: the face comes back with both panels shut
    assert hub.panel is None
    assert find_skill([skill_with(hub)], "close that") is None


# --- in the assistant ----------------------------------------------------------------------------------------


@pytest.fixture
async def office(running, tmp_path):  # noqa: F811
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    hub, brain = RecordingHub(), FakeBrain()
    gate, _ = make_gate(tmp_path / "voices", ADULT, media=FakeMedia(False))
    skill = VoiceGateSkill()
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, memory=store, speaker_gate=gate,
                                  skills=[skill], skill_context=ctx))

    async def say(text):
        before = len(hub.states())
        assistant.ask(text)
        await wait_for(lambda: len(hub.states()) > before and hub.states()[-1] == "idle")
        return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]][-1]

    yield assistant, hub, brain, gate, say
    store.close()


async def test_show_and_close_that_by_voice_leave_the_memory_page_shut(office):
    _, hub, brain, gate, say = office
    await wait_for(lambda: hub.states() == ["idle"])
    await verdict(gate)
    assert await say("Show ignored voices") == SAID_SHOWN
    assert hub.of_type("voices_ignored")[-1]["items"][0]["score"] == 0.3
    assert await say("Close that") == SAID_PAGE_CLOSED
    assert hub.of_type("panel") == [{"type": "panel", "name": "gate", "open": True},
                                    {"type": "panel", "name": "gate", "open": False}]
    assert brain.prompts == []


async def test_close_that_with_only_the_memory_page_open_closes_that(office):
    _, hub, brain, _, say = office
    await wait_for(lambda: hub.states() == ["idle"])
    await say("Show ignored voices")
    assert await say("Show my memories") == SAID_PAGE_OPEN  # takes the gate panel's spot
    assert await say("Close that") == SAID_PAGE_CLOSED
    assert hub.of_type("panel")[-1] == {"type": "panel", "name": "memory", "open": False}
    assert [m["name"] for m in hub.of_type("panel")].count("gate") == 1
    assert brain.prompts == []


async def test_closing_the_panel_on_the_face_is_noticed(office):
    assistant, hub, brain, _, say = office
    await wait_for(lambda: hub.states() == ["idle"])
    await say("Show the voice gate")
    await assistant._on_ui_message({"type": "panel", "name": "gate", "open": False})  # Esc, the button or the timer
    await say("Close that")
    assert brain.prompts == ["Close that"]
    assert len(hub.of_type("panel")) == 1


@pytest.mark.parametrize("text", CLOSE_THAT)
async def test_close_that_reaches_the_skill_past_the_built_in_commands(office, text):
    _, hub, brain, _, say = office
    await wait_for(lambda: hub.states() == ["idle"])
    await say("Show ignored voices")
    assert await say(text) == SAID_PAGE_CLOSED
    assert hub.of_type("panel") == [{"type": "panel", "name": "gate", "open": True},
                                    {"type": "panel", "name": "gate", "open": False}]
    assert brain.prompts == []


async def test_every_phrase_reaches_the_skill_past_the_built_in_commands(office):
    _, hub, brain, _, say = office
    await wait_for(lambda: hub.states() == ["idle"])
    for text in SHOW + HIDE:
        assert await say(text) in (SAID_NONE, SAID_PAGE_CLOSED), text
    assert brain.prompts == []
    assert len(hub.of_type("panel")) == len(SHOW + HIDE)
