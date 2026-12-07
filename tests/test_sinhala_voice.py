"""#70: sentences in Sinhala script are spoken by Edge's Sinhala voice; everything else as before.

Edge is faked throughout, so nothing here touches the network.
"""

import asyncio

import pytest

from arvex import config, main, tts
from arvex.assistant import Assistant
from arvex.skills.sinhala_voice import SinhalaVoiceSkill
from arvex.startup import checks
from arvex.text import SentenceChunker, is_sinhala
from arvex.tts import (
    SINHALA_VOICE,
    SINHALA_VOICE_DOWN,
    SINHALA_VOICE_OFF,
    WHICH_SINHALA_OFF,
    EdgeSynthesizer,
    SinhalaVoice,
    is_wav,
    which_sinhala,
)
from arvex.voiceclone import VoiceSelector

from .fakes import FakeBrain, RecordingHub
from .test_assistant import wait_for

MORNING = "සුභ උදෑසනක්."  # "good morning"
THANKS = "ස්තූතියි."  # "thank you"
NIGHT = "සුභ රාත්‍රියක්."  # "good night", with a zero-width joiner


class Voice:
    """A fake voice that records what it was asked to say."""

    def __init__(self, name, fail=False, delay=0.0):
        self.name, self.fail, self.delay = name, fail, delay
        self.texts = []

    async def synthesize(self, text):
        self.texts.append(text)
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("voice service unreachable")
        return f"{self.name}:{text}".encode()


def sinhala_voice(edge, english, **kw):
    kw.setdefault("retry_wait", 0)
    return SinhalaVoice(edge, english, SINHALA_VOICE_DOWN, SINHALA_VOICE_OFF, **kw)


# --- detection ------------------------------------------------------------

@pytest.mark.parametrize("text", [MORNING, THANKS, NIGHT, "Chrome එක විවෘත කරන්න.", "සුභ උදෑසනක්, sir."])
def test_mostly_sinhala_script_is_sinhala(text):
    assert is_sinhala(text)


@pytest.mark.parametrize("text", [
    "Good morning, sir.",
    "It's twenty past four.",
    "Good morning in Sinhala is සුභ.",  # mostly English letters
    "12:30, 45%!",  # no letters at all
    "...",
    "",
    "‍",  # a joiner on its own
    "Grüße, Zoë.",  # other non-ASCII letters are not Sinhala
])
def test_english_mixed_and_letterless_text_is_not(text):
    assert not is_sinhala(text)


# --- the chunker keeps each language in its own sentence ------------------

def test_a_short_english_sentence_is_not_merged_into_a_sinhala_one():
    chunker = SentenceChunker(min_chars=20, first_clause_words=6)
    out = chunker.feed(f"Here it is, sir. {MORNING} ")
    assert out == ["Here it is, sir."]
    assert chunker.flush() == [MORNING]


def test_flush_splits_a_mixed_tail_by_script():
    chunker = SentenceChunker(min_chars=20)
    assert chunker.feed(f"You'd say this. {THANKS}") == []  # no space after the last stop yet
    assert chunker.flush() == ["You'd say this.", THANKS]


def test_english_only_chunks_are_unchanged():
    chunker = SentenceChunker(min_chars=20)
    assert chunker.feed("Right. Here is the plan. ") == ["Right. Here is the plan."]
    assert chunker.flush() == []
    chunker.feed("Short. Also short")
    assert chunker.flush() == ["Short. Also short"]


# --- routing ----------------------------------------------------------------

async def test_sinhala_goes_to_the_sinhala_voice_and_english_to_the_stock_voice():
    stock, edge = Voice("stock"), Voice("sameera")
    selector = VoiceSelector(stock, sinhala=sinhala_voice(edge, stock))
    assert await selector.synthesize("Here it is, sir.") == b"stock:Here it is, sir."
    assert await selector.synthesize(MORNING) == f"sameera:{MORNING}".encode()
    assert stock.texts == ["Here it is, sir."] and edge.texts == [MORNING]


async def test_english_never_touches_the_sinhala_voice():
    stock, edge = Voice("stock"), Voice("sameera")
    selector = VoiceSelector(stock, sinhala=sinhala_voice(edge, stock))
    for line in ("What's the time?", "It's twenty past four.", "12:30."):
        await selector.synthesize(line)
    assert edge.texts == []


async def test_the_clone_never_gets_a_sinhala_sentence():
    stock, edge, clone = Voice("stock"), Voice("sameera"), Voice("clone")
    clone.ready = True
    selector = VoiceSelector(stock, clone, sinhala=sinhala_voice(edge, stock))
    selector.engine = "clone"
    assert await selector.synthesize(MORNING) == f"sameera:{MORNING}".encode()
    assert await selector.synthesize("Hello.") == b"clone:Hello."
    assert clone.texts == ["Hello."]


async def test_edge_down_says_one_english_line_then_stays_quiet(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(tts.time, "monotonic", lambda: now[0])
    stock, edge = Voice("stock"), Voice("sameera", fail=True)
    voice = sinhala_voice(edge, stock)
    assert await voice.synthesize(MORNING) == f"stock:{SINHALA_VOICE_DOWN}".encode()
    assert len(edge.texts) == 2  # one retry, like the English voice
    for line in (THANKS, NIGHT):
        quiet = await voice.synthesize(line)
        assert is_wav(quiet) and tts.estimate_audio_seconds(quiet) == pytest.approx(0.2)
    assert stock.texts == [SINHALA_VOICE_DOWN]  # Kokoro/Ryan never reads the Sinhala
    assert len(edge.texts) == 2  # not waiting on a voice that is down
    edge.fail = False
    now[0] += 31
    assert await voice.synthesize(THANKS) == f"sameera:{THANKS}".encode()


async def test_a_slow_edge_times_out_and_is_not_retried():
    stock, edge = Voice("stock"), Voice("sameera", delay=1.0)
    voice = sinhala_voice(edge, stock, timeout=0.05)
    assert await voice.synthesize(MORNING) == f"stock:{SINHALA_VOICE_DOWN}".encode()
    assert len(edge.texts) == 1


async def test_sentences_failing_side_by_side_say_the_line_once():
    stock, edge = Voice("stock"), Voice("sameera", fail=True)
    voice = sinhala_voice(edge, stock)
    results = await asyncio.gather(*(voice.synthesize(t) for t in (MORNING, THANKS, NIGHT)))
    assert stock.texts == [SINHALA_VOICE_DOWN]
    assert sum(is_wav(r) for r in results) == 2


async def test_the_line_failing_too_is_raised_and_tried_again_next_time():
    stock, edge = Voice("stock", fail=True), Voice("sameera", fail=True)
    voice = sinhala_voice(edge, stock)
    with pytest.raises(ConnectionError):
        await voice.synthesize(MORNING)
    stock.fail = False
    assert await voice.synthesize(MORNING) == f"stock:{SINHALA_VOICE_DOWN}".encode()


async def test_switched_off_says_so_without_any_edge_call():
    stock = Voice("stock")
    voice = sinhala_voice(None, stock)
    assert await voice.synthesize(MORNING) == f"stock:{SINHALA_VOICE_OFF}".encode()
    assert is_wav(await voice.synthesize(THANKS))
    assert stock.texts == [SINHALA_VOICE_OFF] and voice.voice is None


# --- a whole reply through the assistant -----------------------------------

async def reply_to(selector, reply, ask="Say good morning in Sinhala"):
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain(reply), selector, follow_up_seconds=0)
    task = asyncio.create_task(assistant.run())
    try:
        await wait_for(lambda: hub.states() == ["idle"])
        assistant.ask(ask)
        await wait_for(lambda: hub.states().count("idle") > 1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return hub


async def test_a_mixed_reply_gives_each_sentence_its_own_voice():
    stock, edge = Voice("stock"), Voice("sameera")
    hub = await reply_to(VoiceSelector(stock, sinhala=sinhala_voice(edge, stock)), f"Here it is, sir. {MORNING}")
    assert stock.texts == ["Here it is, sir."] and edge.texts == [MORNING]
    assert [m["text"] for m in hub.of_type("speak")] == ["Here it is, sir.", MORNING]


async def test_offline_reply_says_the_line_once_and_keeps_the_text_on_the_face():
    stock, edge = Voice("stock"), Voice("sameera", fail=True)
    hub = await reply_to(VoiceSelector(stock, sinhala=sinhala_voice(edge, stock)),
                         f"Here it is, sir. {MORNING} {THANKS} {NIGHT}")
    assert stock.texts == ["Here it is, sir.", SINHALA_VOICE_DOWN]
    captions = " ".join(m["text"] for m in hub.of_type("speak"))
    assert MORNING in captions and NIGHT in captions
    assert hub.of_type("error") == []  # not reported as the whole voice failing
    assert hub.states().count("speaking") == 1  # no flicker between the clips


# --- settings, wiring and the self-check ------------------------------------

def settings(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return config.Settings.from_env()


def test_the_setting_defaults_to_sameera_and_can_be_switched_off(monkeypatch):
    monkeypatch.delenv("ARVEX_SINHALA_VOICE", raising=False)
    assert settings(monkeypatch).sinhala_voice == SINHALA_VOICE == "si-LK-SameeraNeural"
    assert settings(monkeypatch, ARVEX_SINHALA_VOICE="si-LK-ThiliniNeural").sinhala_voice == "si-LK-ThiliniNeural"
    assert settings(monkeypatch, ARVEX_SINHALA_VOICE="OFF").sinhala_voice is None


def test_build_wires_sameera_with_its_own_pitch(monkeypatch):
    selector = main.build_synthesizer(settings(monkeypatch, ARVEX_TTS="edge", ARVEX_SINHALA_VOICE=SINHALA_VOICE))
    edge = selector.sinhala.edge
    assert isinstance(edge, EdgeSynthesizer)
    assert (edge.voice, edge.rate, edge.pitch) == ("si-LK-SameeraNeural", "+0%", "+0Hz")
    assert selector.sinhala.say_instead is selector.stock


@pytest.mark.parametrize("env", [{"ARVEX_TTS": "local"}, {"ARVEX_TTS": "auto", "ARVEX_SINHALA_VOICE": "off"}])
def test_local_or_off_sends_nothing_to_edge(monkeypatch, env):
    selector = main.build_synthesizer(settings(monkeypatch, **env))
    assert selector.sinhala is not None and selector.sinhala.edge is None  # Sinhala still never reaches Kokoro


def fake_edge(monkeypatch, fail=False):
    calls = []

    class Fake:
        def __init__(self, voice, *args):
            self.voice = voice

        async def synthesize(self, text):
            calls.append((self.voice, text))
            if fail:
                raise ConnectionError("offline")
            return b"x" * 4096

    monkeypatch.setattr(checks, "EdgeSynthesizer", Fake)
    return calls


async def test_self_check_tries_the_sinhala_voice(monkeypatch, capsys):
    calls = fake_edge(monkeypatch)
    assert await main.check_sinhala_voice(settings(monkeypatch, ARVEX_TTS="auto"))
    assert calls[0][0] == SINHALA_VOICE and is_sinhala(calls[0][1])
    assert "[ OK ] Sinhala voice si-LK-SameeraNeural works" in capsys.readouterr().out


async def test_self_check_only_warns_when_the_sinhala_voice_fails(monkeypatch, capsys):
    fake_edge(monkeypatch, fail=True)
    assert not await main.check_sinhala_voice(settings(monkeypatch, ARVEX_TTS="auto"))
    assert capsys.readouterr().out.startswith("[WARN] The Sinhala voice si-LK-SameeraNeural failed")


async def test_self_check_says_when_the_sinhala_voice_is_off(monkeypatch, capsys):
    calls = fake_edge(monkeypatch)
    assert not await main.check_sinhala_voice(settings(monkeypatch, ARVEX_TTS="local"))
    assert calls == [] and "[WARN] The Sinhala voice is off (ARVEX_TTS=local)" in capsys.readouterr().out


# --- "which voice do you use for Sinhala?" ----------------------------------

@pytest.mark.parametrize("text", [
    "ARVEX, which voice do you use for Sinhala?",
    "What's your Sinhala voice?",
    "what voice do you speak Sinhala in",
])
def test_the_question_is_matched(text):
    assert SinhalaVoiceSkill().match(text) == "which"


@pytest.mark.parametrize("text", [
    "Which voice are you using?",
    "Do you speak Sinhala?",
    "Can you understand Sinhala?",
    "Change your Sinhala voice",
    "What is the history of the Sinhala language and which voice actors speak it in films",
])
def test_other_sentences_are_not(text):
    assert SinhalaVoiceSkill().match(text) is None


def test_the_answer_names_the_voice_never_its_id():
    assert which_sinhala(SINHALA_VOICE) == "For Sinhala I use Sameera, Microsoft's Sri Lankan male voice."
    assert which_sinhala("si-LK-ThiliniNeural") == "For Sinhala I use Thilini."
    assert which_sinhala(None) == WHICH_SINHALA_OFF


async def test_the_skill_answers_from_the_running_voice():
    class Ctx:
        assistant = type("A", (), {"synthesizer": VoiceSelector(Voice("s"), sinhala=sinhala_voice(None, Voice("s")))})

    assert await SinhalaVoiceSkill().run(Ctx(), "which") == WHICH_SINHALA_OFF
    edge = EdgeSynthesizer(SINHALA_VOICE)
    Ctx.assistant.synthesizer.sinhala.edge = edge
    assert "Sameera" in await SinhalaVoiceSkill().run(Ctx(), "which")
