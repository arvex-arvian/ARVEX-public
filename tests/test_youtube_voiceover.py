"""A Short's voiceover (#843): fake own voice, fake Edge, fake Whisper and a fake ffmpeg.
No network, ffmpeg, model, speakers or API key."""

import asyncio
import io
import json
import logging
import shutil
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from arvex.skills import SkillContext, run_skill
from arvex.skills.shorts import (
    SAID_VOICE_FAILED,
    SAID_VOICED,
    SAID_VOICED_LINES_FALLBACK,
    SAID_VOICED_OWN_FALLBACK,
    SAID_VOICED_TAKE,
    ShortsSkill,
)
from arvex.tts import KokoroSynthesizer
from arvex.youtube import slots
from arvex.youtube import voiceover as vo
from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.voiceover import (
    LOUDNORM,
    MAX_LINES,
    PAUSE_SECONDS,
    RATE,
    TMP_DIR,
    VOICE_WAV,
    VoiceoverFailed,
    own_voice_of,
    render_voiceover,
)
from arvex.youtube.words import WORDS_JSON, Word, align, read_words, script_words

SAMPLE = (Path(__file__).parent / "fixtures" / "youtube" / "sample-script.txt").read_text(encoding="utf-8")
LINES = SAMPLE.strip().splitlines()


def wav_bytes(seconds, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x10\x00" * int(seconds * rate))
    return buf.getvalue()


def secs(text):
    return len(text) / 20  # every fake voice: one second per 20 characters


class FakeOwn:
    """ARVEX's Kokoro voice: WAV at 24 kHz. `mode` = ok | raise | slow | empty."""

    ready = True

    def __init__(self, mode="ok"):
        self.mode = mode
        self.said = []

    async def synthesize(self, text):
        self.said.append(text)
        if self.mode == "raise":
            raise RuntimeError(f"broken on {text}")
        if self.mode == "slow":
            await asyncio.sleep(5)
        if self.mode == "empty":
            return b""
        return wav_bytes(secs(text))


class FakeEdge:
    """MP3-ish bytes (needs ffmpeg) with or without word boundaries."""

    def __init__(self, boundaries=True, fail=False):
        self.boundaries = boundaries
        self.fail = fail
        self.said = []

    async def synthesize_with_words(self, text):
        self.said.append(text)
        if self.fail:
            raise ConnectionError(f"down while saying {text}")
        audio = b"MP3" + text.encode()
        if not self.boundaries:
            return audio, []
        words = text.split()
        step = secs(text) / len(words)
        return audio, [(w.strip(".,"), i * step, (i + 1) * step) for i, w in enumerate(words)]


class FakeTimer:
    def __init__(self, mode="ok"):
        self.mode = mode
        self.calls = []

    async def word_times(self, audio):
        self.calls.append(audio)
        assert audio.dtype == np.float32
        if self.mode == "raise":
            raise RuntimeError("whisper broke")
        if self.mode == "empty":
            return []
        seconds = audio.size / 16000
        return [("heard", 0.0, seconds / 2), ("words", seconds / 2, seconds)]


class FakeFfmpeg:
    """Decodes 'MP3' bytes to a 48 kHz WAV and copies the raw wav for loudnorm. `error` fails every call,
    `loudnorm_error` only the loudness pass."""

    def __init__(self, error=None, loudnorm_error=None, rate=RATE):
        self.calls = []
        self.error = error
        self.loudnorm_error = loudnorm_error
        self.rate = rate

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if self.error:
            raise self.error
        src, out = args[args.index("-i") + 1], args[-1]
        if "-af" in args:
            if self.loudnorm_error:
                raise self.loudnorm_error
            shutil.copy(src, out)
            return
        data = open(src, "rb").read()
        open(out, "wb").write(wav_bytes(secs(data[3:].decode()), self.rate))


def render(folder, lines=LINES, own=None, edge=None, timer=None, ffmpeg=None, prefer="own"):
    """The older order (own voice, then Edge line by line) unless `prefer="edge"`, the one-take default."""
    return asyncio.run(render_voiceover(lines, folder, own=own, edge=edge or FakeEdge(), timer=timer,
                                        runner=ffmpeg or FakeFfmpeg(), prefer=prefer))


def words_json(folder):
    return json.loads((folder / WORDS_JSON).read_text(encoding="utf-8"))


def check_words(folder, lines=LINES):
    data = words_json(folder)
    words = read_words(folder / WORDS_JSON)
    assert [w.word for w in words] == script_words(" ".join(lines))
    last = 0.0
    for w in words:
        assert last <= w.start <= w.end
        last = w.end
    with wave.open(str(folder / VOICE_WAV)) as clip:
        length = clip.getnframes() / clip.getframerate()
        assert (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) == (1, 2, RATE)
    assert words[-1].end <= length + 1e-3 and data["seconds"] == pytest.approx(length, abs=1e-3)
    return data


# ---------------------------------------------------------------- voices


def test_own_voice_first(tmp_path):
    own, edge = FakeOwn(), FakeEdge()
    made = render(tmp_path, own=own, edge=edge, timer=FakeTimer())
    assert own.said == LINES and edge.said == []
    data = check_words(tmp_path)
    assert made.voice == data["voice"] == "own" and data["timing"] == "whisper" and data["version"] == 1
    assert data["short_id"] == tmp_path.name and data["sample_rate"] == RATE and data["normalised"] is True
    expected = sum(secs(t) for t in LINES) + PAUSE_SECONDS * (len(LINES) - 1)
    assert made.seconds == pytest.approx(expected, abs=1e-3)
    assert not (tmp_path / TMP_DIR).exists()


@pytest.mark.parametrize("mode", ["raise", "slow", "empty"])
def test_own_voice_trouble_means_edge_for_the_whole_script(tmp_path, monkeypatch, mode, caplog):
    monkeypatch.setattr(vo, "OWN_LINE_TIMEOUT", 0.05)
    own, edge = FakeOwn(mode), FakeEdge()
    with caplog.at_level(logging.WARNING):
        made = render(tmp_path, own=own, edge=edge)
    assert edge.said == LINES and made.voice == words_json(tmp_path)["voice"] == "edge"
    assert own.said == LINES[:1]  # stopped at the first bad line, never mixed
    assert "Edge voice" in caplog.text and "Narrator" not in caplog.text
    check_words(tmp_path)


def test_no_own_voice_or_not_downloaded_goes_straight_to_edge(tmp_path):
    own = FakeOwn()
    own.ready = False
    edge = FakeEdge()
    render(tmp_path, own=own, edge=edge)
    assert own.said == [] and edge.said == LINES
    render(tmp_path, own=None, edge=FakeEdge())
    assert words_json(tmp_path)["voice"] == "edge"


def test_both_voices_failing_writes_nothing(tmp_path, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(VoiceoverFailed, match="didn't answer"):
        render(tmp_path, own=FakeOwn("raise"), edge=FakeEdge(fail=True))
    assert list(tmp_path.iterdir()) == []
    assert "Narrator" not in caplog.text


# ---------------------------------------------------------------- one Edge take (#1054)


class TakeEdge(FakeEdge):
    """Edge as edge-tts gives it: one call, boundaries that keep increasing across the newlines. `take` = ok |
    raise | slow | empty | no_words; per-line calls (text without a newline) always work."""

    def __init__(self, take="ok"):
        super().__init__()
        self.take = take

    async def synthesize_with_words(self, text):
        if "\n" in text:
            self.said.append(text)
            if self.take == "raise":
                raise ConnectionError(f"down while saying {text}")
            if self.take == "slow":
                await asyncio.sleep(5)
            if self.take == "empty":
                return b"", []
            if self.take == "no_words":
                return b"MP3" + text.encode(), []
            words = text.split()
            step = secs(text) / len(words)
            return b"MP3" + text.encode(), [(w.strip(".,"), i * step, (i + 1) * step) for i, w in enumerate(words)]
        return await super().synthesize_with_words(text)


def test_one_take_is_the_default_and_captions_follow_its_boundaries(tmp_path):
    own, edge = FakeOwn(), TakeEdge()
    made = asyncio.run(render_voiceover(LINES, tmp_path, own=own, edge=edge, runner=FakeFfmpeg()))
    assert edge.said == ["\n".join(LINES)] and own.said == []  # the whole script in one call
    data = check_words(tmp_path)
    assert made.voice == data["voice"] == "edge" and data["timing"] == "edge" and made.take == "ok"
    text = "\n".join(LINES)
    step = secs(text) / len(text.split())
    for n, w in enumerate(read_words(tmp_path / WORDS_JSON)):
        assert abs(w.start - n * step) <= 0.1  # each caption word starts within 0.1 s of its boundary
    assert made.seconds == pytest.approx(secs(text), abs=1e-3)  # one clip, so no pauses added


@pytest.mark.parametrize("take", ["raise", "slow", "empty", "no_words"])
def test_a_failed_take_falls_back_to_the_own_voice_with_one_warning(tmp_path, monkeypatch, caplog, take):
    monkeypatch.setattr(vo, "EDGE_TAKE_TIMEOUT", 0.05)
    own, edge = FakeOwn(), TakeEdge(take)
    with caplog.at_level(logging.WARNING):
        made = render(tmp_path, own=own, edge=edge, timer=FakeTimer(), prefer="edge")
    assert own.said == LINES and edge.said == ["\n".join(LINES)]  # never mixed: the own voice says every line
    assert made.voice == words_json(tmp_path)["voice"] == "own" and made.take == "failed"
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1 and "one-take" in warnings[0].getMessage()
    assert "Narrator" not in caplog.text and LINES[0] not in caplog.text  # the script never reaches the log
    check_words(tmp_path)


def test_a_failed_take_with_no_own_voice_reads_line_by_line(tmp_path):
    edge = TakeEdge("raise")
    made = render(tmp_path, own=None, edge=edge, prefer="edge")
    assert edge.said == ["\n".join(LINES), *LINES] and made.voice == "edge" and made.take == "failed"
    check_words(tmp_path)


def test_a_take_ffmpeg_cannot_read_falls_back_to_the_own_voice(tmp_path, caplog):
    # No ffmpeg on the PC: the take's MP3 can't be decoded, but the own voice's WAV needs no ffmpeg.
    own, edge = FakeOwn(), TakeEdge()
    with caplog.at_level(logging.WARNING):
        made = render(tmp_path, own=own, edge=edge, ffmpeg=FakeFfmpeg(error=FfmpegError("ffmpeg isn't installed")),
                      prefer="edge")
    assert own.said == LINES and made.voice == words_json(tmp_path)["voice"] == "own" and made.take == "failed"
    take_warnings = [r for r in caplog.records if "one-take" in r.getMessage()]
    assert len(take_warnings) == 1 and "decoded" in take_warnings[0].getMessage()
    assert "couldn't be decoded (" not in caplog.text  # the take's failure is logged once, not twice
    check_words(tmp_path)


def test_a_take_with_only_plain_synthesize_falls_back(tmp_path):
    class PlainEdge:
        async def synthesize(self, text):
            return b"MP3" + text.encode()

    made = render(tmp_path, own=FakeOwn(), edge=PlainEdge(), prefer="edge")
    assert made.voice == "own" and made.take == "failed"


def test_prefer_own_never_tries_the_take(tmp_path):
    edge = TakeEdge()
    made = render(tmp_path, own=FakeOwn(), edge=edge, prefer="own")
    assert edge.said == [] and made.voice == "own" and made.take == ""


def test_everything_failing_after_a_take_writes_nothing(tmp_path):
    with pytest.raises(VoiceoverFailed, match="didn't answer"):
        render(tmp_path, own=FakeOwn("raise"), edge=FakeEdge(fail=True), prefer="edge")
    assert list(tmp_path.iterdir()) == []


def test_own_voice_of_is_kokoro_never_the_clone(tmp_path):
    kokoro = KokoroSynthesizer(tmp_path)

    class Chain:
        backup = kokoro

    class Selector:
        stock = Chain()

    assert own_voice_of(kokoro) is kokoro
    assert own_voice_of(Chain()) is kokoro and own_voice_of(Selector()) is kokoro
    assert own_voice_of(object()) is None and own_voice_of(None) is None


# ---------------------------------------------------------------- timings


def test_edge_word_boundaries_are_used(tmp_path):
    timer = FakeTimer()
    render(tmp_path, edge=FakeEdge(boundaries=True), timer=timer)
    assert words_json(tmp_path)["timing"] == "edge" and timer.calls == []
    check_words(tmp_path)


def test_without_boundaries_whisper_times_the_words(tmp_path):
    timer = FakeTimer()
    render(tmp_path, edge=FakeEdge(boundaries=False), timer=timer)
    assert words_json(tmp_path)["timing"] == "whisper" and len(timer.calls) == len(LINES)
    check_words(tmp_path)


@pytest.mark.parametrize("mode", ["raise", "empty"])
def test_whisper_trouble_falls_back_to_an_estimate(tmp_path, mode):
    render(tmp_path, own=FakeOwn(), timer=FakeTimer(mode))
    assert words_json(tmp_path)["timing"] == "estimate"
    check_words(tmp_path)


def test_align_keeps_the_script_spelling_and_fills_gaps():
    timed = [Word("It", 0.0, 0.2), Word("is", 0.2, 0.3), Word("twenty", 0.3, 0.6), Word("twenty-six", 0.6, 1.0),
             Word("now", 1.0, 1.2)]
    out = align(["It", "is", "2026", "now"], timed, 10.0, 11.5)
    assert [w.word for w in out] == ["It", "is", "2026", "now"]
    assert out[0] == Word("It", 10.0, 10.2) and out[3] == Word("now", 11.0, 11.2)
    assert 10.3 <= out[2].start <= out[2].end <= 11.0


def test_align_never_goes_backwards_or_past_the_end():
    timed = [Word("b", 0.5, 0.9), Word("a", 0.1, 0.2), Word("c", 3.0, 9.0)]
    out = align(["a", "b", "c"], timed, 0.0, 2.0)
    last = 0.0
    for w in out:
        assert last <= w.start <= w.end <= 2.0
        last = w.end


def test_script_words_drop_end_punctuation():
    assert script_words("Hi, it's 2026! (Really.)") == ["Hi", "it's", "2026", "Really"]


def test_read_words_refuses_another_version(tmp_path):
    (tmp_path / WORDS_JSON).write_text(json.dumps({"version": 2, "words": []}))
    with pytest.raises(ValueError):
        read_words(tmp_path / WORDS_JSON)


# ---------------------------------------------------------------- loudness and failures


def test_loudnorm_is_asked_for_minus_14_lufs(tmp_path):
    ffmpeg = FakeFfmpeg()
    render(tmp_path, own=FakeOwn(), ffmpeg=ffmpeg)
    [args] = [a for a in ffmpeg.calls if "-af" in a]
    assert args[args.index("-af") + 1] == LOUDNORM and "I=-14" in LOUDNORM and "TP=-1" in LOUDNORM
    assert args[args.index("-ar") + 1] == "48000"


def test_missing_ffmpeg_keeps_the_raw_own_voice(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        made = render(tmp_path, own=FakeOwn(), ffmpeg=FakeFfmpeg(error=FfmpegError("ffmpeg isn't installed")))
    assert made.normalised is False and words_json(tmp_path)["normalised"] is False
    assert "loudness not set" in caplog.text
    check_words(tmp_path)


def test_failed_loudnorm_keeps_the_raw_edge_voice(tmp_path):
    made = render(tmp_path, ffmpeg=FakeFfmpeg(loudnorm_error=FfmpegError("ffmpeg failed (exit code 1)")))
    assert made.normalised is False and made.voice == "edge"


def test_edge_without_ffmpeg_cannot_be_read(tmp_path):
    with pytest.raises(VoiceoverFailed, match="ffmpeg"):
        render(tmp_path, ffmpeg=FakeFfmpeg(error=FfmpegError("ffmpeg isn't installed")))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("lines, reason", [([], "empty"), (["  ", ""], "empty"),
                                           (["x."] * (MAX_LINES + 1), "more than")])
def test_bad_scripts_write_no_files(tmp_path, lines, reason):
    with pytest.raises(VoiceoverFailed, match=reason):
        render(tmp_path, lines=lines, own=FakeOwn())
    assert list(tmp_path.iterdir()) == []


def test_over_a_minute_is_refused_and_keeps_the_old_one(tmp_path):
    render(tmp_path, own=FakeOwn())
    old = (tmp_path / VOICE_WAV).read_bytes()
    with pytest.raises(VoiceoverFailed, match="over 60"):
        render(tmp_path, lines=["x" * 800, "y" * 800], own=FakeOwn())
    assert (tmp_path / VOICE_WAV).read_bytes() == old and not (tmp_path / TMP_DIR).exists()


def test_rendering_does_not_block_the_live_voice(tmp_path):
    """A live `synthesize` gets a turn while a voiceover is being made."""

    class SlowOwn(FakeOwn):
        async def synthesize(self, text):
            await asyncio.sleep(0.01)
            return await super().synthesize(text)

    async def go():
        order = []

        async def live():
            await asyncio.sleep(0.005)
            order.append("live")

        async def short():
            await render_voiceover(LINES, tmp_path, own=SlowOwn(), edge=FakeEdge(), runner=FakeFfmpeg(),
                                   prefer="own")
            order.append("short")

        await asyncio.gather(short(), live())
        return order

    assert asyncio.run(go()) == ["live", "short"]


# ---------------------------------------------------------------- the voice command


def script_json():
    options = {"A": {"hook": "Cats are not clumsy", "title": "Cats"}, "B": {"hook": "Gravity tests", "title": "B"},
               "C": {"hook": "Watch your cat", "title": "C"}}  # every new draft has options A to C (#1052)
    return json.dumps({"hook": "Cats are not clumsy", "point": ["They test gravity."], "end_line": "Watch.",
                       "shots": ["a", "b", "c"], "facts": [], "options": options})


def skill_with_script(tmp_path, own=None, edge=None):
    async def draft(prompt):
        return script_json()

    own = own or FakeOwn()
    edge = edge or FakeEdge()
    return ShortsSkill(root=tmp_path, draft=draft, clock=lambda: datetime(2026, 10, 28, 9, 0),
                       voices=lambda ctx: (own, edge, None), runner=FakeFfmpeg())


def say(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), request)]

    return asyncio.run(go())


@pytest.mark.parametrize("text", ["ARVEX, make the voiceover", "record the voice-over", "voice the Short",
                                  "record the voiceover for this short", "make a voiceover"])
def test_voice_phrases_match(tmp_path, text):
    assert ShortsSkill(root=tmp_path).match(text) == ("voice", "")


@pytest.mark.parametrize("text", ["change voice", "make the voiceover louder", "what voice is this"])
def test_other_phrases_do_not_match(tmp_path, text):
    assert ShortsSkill(root=tmp_path).match(text) is None


def test_voice_command_speaks_the_latest_script(tmp_path):
    own = FakeOwn()
    skill = skill_with_script(tmp_path, own)
    slots.save(tmp_path / "shorts", slots.ShortsSettings(voice="own"))
    asyncio.run(skill.write_quietly(SkillContext(), "cats"))
    out = say(skill, "make the voiceover")
    [folder] = [p for p in (tmp_path / "shorts").iterdir() if p.is_dir()]
    data = words_json(folder)
    assert out == [SAID_VOICED.format(seconds=round(data["seconds"]))]
    assert own.said == ["Cats are not clumsy", "They test gravity.", "Watch."]
    assert [w["word"] for w in data["words"]][:2] == ["Cats", "are"]


def test_voice_command_uses_one_edge_take_by_default(tmp_path):
    own, edge = FakeOwn(), FakeEdge()
    skill = skill_with_script(tmp_path, own, edge)
    asyncio.run(skill.write_quietly(SkillContext(), "cats"))
    out = say(skill, "make the voiceover")
    [folder] = [p for p in (tmp_path / "shorts").iterdir() if p.is_dir()]
    data = words_json(folder)
    assert out == [SAID_VOICED_TAKE.format(seconds=round(data["seconds"]))]
    assert own.said == [] and edge.said == ["Cats are not clumsy\nThey test gravity.\nWatch."]
    assert data["voice"] == "edge" and data["timing"] == "edge"


@pytest.mark.parametrize("own, said", [(FakeOwn(), SAID_VOICED_OWN_FALLBACK), (None, SAID_VOICED_LINES_FALLBACK)])
def test_voice_command_says_which_fallback_spoke(tmp_path, own, said):
    class TakeFails(FakeEdge):
        async def synthesize_with_words(self, text):
            if "\n" in text:
                raise TimeoutError("one take")
            return await super().synthesize_with_words(text)

    async def draft(prompt):
        return script_json()

    skill = ShortsSkill(root=tmp_path, draft=draft, clock=lambda: datetime(2026, 10, 28, 9, 0),
                        voices=lambda ctx: (own, TakeFails(), None), runner=FakeFfmpeg())
    asyncio.run(skill.write_quietly(SkillContext(), "cats"))
    out = say(skill, "make the voiceover")
    [folder] = [p for p in (tmp_path / "shorts").iterdir() if p.is_dir()]
    assert out == [said.format(seconds=round(words_json(folder)["seconds"]))]


def test_voice_command_without_a_script(tmp_path):
    out = say(skill_with_script(tmp_path), "voice the short")
    assert out == [SAID_VOICE_FAILED.format(reason="there's no script yet")]


def test_voice_command_when_both_voices_are_down(tmp_path):
    skill = skill_with_script(tmp_path, FakeOwn("raise"), FakeEdge(fail=True))
    asyncio.run(skill.write_quietly(SkillContext(), "cats"))
    out = say(skill, "make the voiceover")
    assert out == [SAID_VOICE_FAILED.format(reason="the voice service didn't answer")]


def test_live_voices_never_use_the_clone(tmp_path):
    from types import SimpleNamespace

    class Clone:
        engine = "clone"

        async def synthesize(self, text):
            raise AssertionError("the clone spoke a Short")

    skill = ShortsSkill(root=tmp_path)
    skill.setup(SkillContext())
    own, edge, timer = skill._live_voices(SkillContext(assistant=SimpleNamespace(synthesizer=Clone(),
                                                                                 transcriber=object())))
    assert own is None and timer is None and edge.voice == "en-GB-RyanNeural"


def test_the_voiceover_runs_under_run_timeout_not_the_piece_limit(tmp_path, monkeypatch):
    from arvex import skills as skills_pkg

    class SlowOwn(FakeOwn):
        async def synthesize(self, text):
            await asyncio.sleep(0.02)
            return await super().synthesize(text)

    monkeypatch.setattr(skills_pkg, "SKILL_TIMEOUT", 0.01)  # the per-piece limit would cut this off
    skill = skill_with_script(tmp_path, SlowOwn())
    asyncio.run(skill.write_quietly(SkillContext(), "cats"))
    out = say(skill, "make the voiceover")
    assert out[0].startswith("Voiceover done")
    assert ShortsSkill.run_timeout >= 240
