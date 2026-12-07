"""#2221: a spoken yes/no question also ends when the mic stops mid-answer (as a listen turn does, #1398), and a
stalled answer is no answer, never a yes."""

import asyncio
import logging

import arvex.assistant as module
from arvex.assistant import OFF, Assistant
from arvex.assistant_parts.confirm_io import _ConfirmIO
from arvex.confirm import SILENCE

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_listen_timeout import SHORT


async def test_a_mic_that_stops_mid_answer_ends_the_question_as_no_answer(running, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(module, "LISTEN_STALL_GRACE", 0.2)
    caplog.set_level(logging.WARNING, logger="arvex")
    hub, mic = RecordingHub(), FakeMic()
    transcriber = FakeTranscriber(["yes"])
    assistant = running(Assistant(hub, FakeBrain(), FakeSynth(), transcriber, mic, segmenter_config=SHORT,
                                  listen_timeout=0.3))
    await wait_for(lambda: hub.states() == ["idle"])
    asking = asyncio.create_task(_ConfirmIO(assistant).hear(0.3))
    await wait_for(lambda: assistant._listen_future is not None)
    mic.tone(0.3, 0.2)  # "yes" starts, then the headset drops: no more frames, not even silence
    await wait_for(lambda: assistant._listen_segmenter.in_speech)
    heard = await asyncio.wait_for(asking, 5.0)  # without the bound it never returns
    assert heard.kind == SILENCE  # never a yes from half an answer
    assert assistant._listen_future is None and assistant._mode == OFF
    assert "microphone stopped sending audio mid-answer to a confirmation" in caplog.text
