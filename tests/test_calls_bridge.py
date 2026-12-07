"""#1364: the speakerphone bridge's turn-taking and echo guard, on scripted audio only. No mic, speaker or network."""

import ast
import pathlib

import numpy as np
import pytest

from arvex.audio_frames import FRAME_SECONDS, SAMPLE_RATE
from arvex.calls.bridge import ECHO_TAIL_SECONDS, MAX_TURN_SECONDS, NO_ANSWER_SECONDS, TURN_GAP_SECONDS, TurnTaker
from arvex.calls.fake_bridge import FakeBridge, room, tone

WORDS = {300: "I'm ARVEX, an AI assistant", 500: "hello, Bella's kitchen", 700: "yes, eight is fine",
         900: "and parking is free", 1100: "ARVEX, hang up", 1300: "hang up"}
CALM = room(1.2)  # the segmenter learns the room for 1 s before it can hear speech
RINGING = 0.44  # ARVEX's echo still coming out of the phone after playback ends, just inside the tail


def test_a_pause_shorter_than_the_gap_stays_one_turn():
    bridge = FakeBridge(CALM + tone(500, 0.8) + room(0.5, 1) + tone(900, 0.8) + room(1.5, 2), WORDS)
    turn = bridge.next_turn()
    assert (turn.kind, turn.text) == ("speech", "hello, Bella's kitchen and parking is free")
    assert turn.audio.size / SAMPLE_RATE == pytest.approx(0.3 + 0.8 + 0.5 + 0.8 + TURN_GAP_SECONDS, abs=0.15)


def test_the_gap_ends_a_turn():
    bridge = FakeBridge(CALM + tone(500, 0.8) + room(1.0, 1) + tone(900, 0.8) + room(1.5, 2), WORDS)
    assert bridge.next_turn().text == "hello, Bella's kitchen"
    assert bridge.next_turn().text == "and parking is free"
    assert TURN_GAP_SECONDS == pytest.approx(0.7)


def test_arvex_never_hears_itself_during_speech_or_the_tail():
    # The other side says hello; ARVEX answers for 2 s and hears it back through the phone, loud; the echo
    # still rings just under the tail after playback ends; then the real reply comes.
    assert RINGING < ECHO_TAIL_SECONDS
    script = CALM + tone(500, 0.8) + room(1.0, 1) + tone(300, RINGING) + room(0.6, 2) \
        + tone(700, 1.0) + room(1.5, 3)
    bridge = FakeBridge(script, WORDS, echo=tone(300, 2.0, level=0.3))
    assert bridge.next_turn().text == "hello, Bella's kitchen"
    bridge.speak("I'm ARVEX, an AI assistant calling for Dilshan.")
    reply = bridge.next_turn()
    assert (reply.kind, reply.text) == ("speech", "yes, eight is fine")
    assert bridge.spoken == ["I'm ARVEX, an AI assistant calling for Dilshan."]


def test_without_the_guard_the_same_echo_would_be_a_turn():
    # The control for the test above: the echo tone is long and loud enough to be heard as a turn.
    bridge = FakeBridge(CALM + tone(300, RINGING) + room(1.0, 1), WORDS)
    assert bridge.next_turn().text == "I'm ARVEX, an AI assistant"


def test_speaking_drops_a_half_heard_turn():
    taker = TurnTaker(FakeBridge([], WORDS)._transcribe)
    for frame in CALM + tone(500, 0.5):
        assert taker.feed(frame) is None
    assert taker.segmenter.in_speech and taker.level > 0
    taker.speaking()
    assert taker.deaf and taker.level == 0.0
    taker.spoke()
    turns = [t for f in room(ECHO_TAIL_SECONDS + 0.5, 1) + tone(700, 1.0) + room(1.5, 2) if (t := taker.feed(f))]
    assert [t.text for t in turns] == ["yes, eight is fine"]


def test_arvex_hang_up_ends_the_bridge():
    bridge = FakeBridge(CALM + tone(1100, 0.8) + room(1.5, 1) + tone(700, 1.0) + room(1.5, 2), WORDS)
    assert bridge.next_turn().kind == "hang_up"
    assert bridge.next_turn().kind == "closed"
    bridge.speak("Goodbye.")
    assert bridge.spoken == []  # nothing is played once the call is closed


def test_a_hang_up_said_while_arvex_speaks_is_dropped_with_the_echo():
    # Known limit: the voice hang-up is deaf during a line and its tail; the card's Hang up button still works.
    taker = TurnTaker(FakeBridge([], WORDS)._transcribe)
    for frame in CALM:
        taker.feed(frame)
    taker.speaking()
    assert [t for f in tone(1100, 0.8) if (t := taker.feed(f))] == []
    taker.spoke()
    assert [t for f in tone(1100, ECHO_TAIL_SECONDS) + room(1.5, 1) if (t := taker.feed(f))] == []


def test_the_other_side_saying_hang_up_does_not_end_it():
    bridge = FakeBridge(CALM + tone(1300, 0.8) + room(1.5, 1), WORDS)
    assert (bridge.next_turn().kind, bridge.next_turn().kind) == ("speech", "no_answer")


def test_silence_gives_no_answer_instead_of_a_hang():
    bridge = FakeBridge([], WORDS)
    assert bridge.next_turn().kind == "no_answer"
    assert bridge.fed * FRAME_SECONDS == pytest.approx(NO_ANSWER_SECONDS, abs=FRAME_SECONDS)
    bridge.speak("Hello? Are you there?")
    start = bridge.fed
    assert bridge.next_turn().kind == "no_answer"  # counted again from the end of the echo tail
    assert (bridge.fed - start) * FRAME_SECONDS == pytest.approx(NO_ANSWER_SECONDS + ECHO_TAIL_SECONDS, abs=0.07)


def test_a_turn_in_progress_is_not_no_answer_but_a_cough_does_not_reset_the_wait():
    late = FakeBridge(room(NO_ANSWER_SECONDS - 0.5) + tone(700, 2.0) + room(1.5, 1), WORDS)
    assert late.next_turn().text == "yes, eight is fine"
    cough = FakeBridge(CALM + tone(1500, 0.5) + room(NO_ANSWER_SECONDS, 1), WORDS)
    assert cough.next_turn().kind == "no_answer"
    # The cough and its gap pause the count (about 1.2 s); restarting it after the cough would take 22.4 s.
    assert NO_ANSWER_SECONDS < cough.fed * FRAME_SECONDS < NO_ANSWER_SECONDS + 1.5


def test_a_long_answer_is_cut_at_the_cap_not_at_15_s():
    turn = FakeBridge(CALM + tone(700, MAX_TURN_SECONDS + 3), WORDS).next_turn()
    assert turn.audio.size / SAMPLE_RATE == pytest.approx(MAX_TURN_SECONDS, abs=0.1)


def test_close_ends_a_waiting_turn_and_is_idempotent():
    def script():
        yield from CALM
        bridge.close()
        yield from tone(700, 1.0) + room(1.5, 1)

    bridge = FakeBridge(script(), WORDS)
    assert bridge.next_turn().kind == "closed"
    bridge.close()
    assert bridge.next_turn().kind == "closed"


def test_a_failing_transcriber_raises_and_the_next_turn_still_works():
    calls = []

    def transcribe(audio: np.ndarray) -> str:
        calls.append(audio.size)
        if len(calls) == 1:
            raise RuntimeError("model crashed")
        return "second try"

    taker = TurnTaker(transcribe)
    frames = iter(CALM + tone(500, 0.8) + room(1.0, 1) + tone(700, 0.8) + room(1.0, 2))
    with pytest.raises(RuntimeError):
        while taker.feed(next(frames)) is None:
            pass
    turn = next(t for f in frames if (t := taker.feed(f)))
    assert (turn.kind, turn.text) == ("speech", "second try")


def test_a_canceller_cleans_every_frame_even_while_deaf():
    seen = []
    taker = TurnTaker(lambda audio: "", clean=lambda frame: seen.append(frame) or frame * 0)
    taker.speaking()
    for frame in tone(700, 0.3):
        taker.feed(frame)
    assert len(seen) == len(tone(700, 0.3))


def test_the_bridge_opens_no_device_and_nothing_live_uses_it_yet():
    root = pathlib.Path(__file__).resolve().parents[1] / "arvex"
    for name in ("bridge.py", "fake_bridge.py"):
        tree = ast.parse((root / "calls" / name).read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {f"{n.module or ''}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                     for a in n.names}
        assert not [m for m in imported if any(bad in m for bad in ("sounddevice", "echo", "socket"))]
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        assert "open" not in calls
    names = ("calls.bridge", "fake_bridge", "calls import bridge")
    users = [p for p in root.rglob("*.py")
             if p.parent.name != "calls" and any(n in p.read_text(encoding="utf-8") for n in names)]
    assert users == []
