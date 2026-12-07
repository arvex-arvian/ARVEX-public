"""Step 3 of a Short (#843): the voiceover in ARVEX's own voice, `voice.wav`, plus word timings in `words.json`.

By default (#1054) the whole script goes to the Edge voice in one call, so it is one continuous take, timed by
Edge's word boundaries. If that take fails, times out or brings no boundaries, one warning is logged and the
older order below runs instead. `prefer="own"` is that older order straight away.

ARVEX's own voice is the Kokoro voice on this PC, never Dilshan's clone (a public Short is outbound; see
`main.outbound_synthesizer`). It is all or nothing: if any line fails, is empty or runs past its time limit, the
whole script is spoken again by the stock Edge voice, so voices are never mixed. `words.json` records which voice
was used.

Timings come from Edge word boundaries when Edge spoke, otherwise from the local Whisper (`timer`), otherwise an
estimate that splits each line by word length. Loudness is set to -14 LUFS with ffmpeg `loudnorm`; with no ffmpeg
the raw wav is kept and one warning logged. Text never reaches the log.

A two-voice dialogue (#1108, `voices=` and `speakers=`) speaks each line in its speaker's stock Edge voice, in
order, and joins them with the usual pause. It never uses the own voice or the one take, never falls back to one
voice, and is all or nothing: any failing line means no files. `words.json` gets a `speaker` on each word.

Every collaborator (voices, timer, ffmpeg) is passed in, so tests need no network, ffmpeg, model or speakers.

The order of voices lives here; the audio (`voiceover_audio`), the joining (`voiceover_assemble`) and the voices
(`voiceover_voices`) were split out (#1767). Every name that moved is imported back, so
`from arvex.youtube.voiceover import X` works.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from collections.abc import Mapping
from pathlib import Path

from .ffmpeg import Runner, run_ffmpeg
from .voiceover_assemble import LOUDNORM, LOUDNORM_TIMEOUT, MAX_SECONDS, PAUSE_SECONDS, Voiceover, _assemble  # noqa: F401
from .voiceover_audio import (  # noqa: F401
    DECODE_TIMEOUT,
    RATE,
    RAW_WAV,
    TIMER_RATE,
    VOICE_WAV,
    VoiceoverFailed,
    WordTimer,
    _Clip,
    _decode,
    _read_wav,
    _resample,
    _time_line,
    _wav_bytes,
)
from .voiceover_voices import (  # noqa: F401
    DEFAULT_VOICE,
    EDGE_LINE_TIMEOUT,
    Synthesizer,
    _check_voices,
    _ready,
    _speak_edge,
    _speak_edge_line,
    edge_voice,
    own_voice_of,
)

log = logging.getLogger(__name__)

TMP_DIR = ".voice-tmp"
OWN_LINE_TIMEOUT = 15.0  # then the whole script goes to Edge
OWN_TOTAL_TIMEOUT = 120.0
EDGE_TAKE_TIMEOUT = 45.0  # one call for the whole script, then the older order
DIALOGUE_TOTAL_TIMEOUT = 90.0  # a two-voice dialogue (#1108): every line, both voices
MAX_LINES = 12  # a 75-125 word Short has 3 to 7 lines; more means a broken script

_one_at_a_time = asyncio.Lock()


class _OwnFailed(Exception):
    pass


class _TakeFailed(Exception):
    pass


async def _speak_own(own: Synthesizer, lines: list[str]) -> list[_Clip]:
    clips: list[_Clip] = []
    deadline = time.monotonic() + OWN_TOTAL_TIMEOUT
    for n, text in enumerate(lines, 1):
        left = deadline - time.monotonic()
        try:
            audio = await asyncio.wait_for(own.synthesize(text), min(OWN_LINE_TIMEOUT, max(0.0, left)))
        except Exception as exc:
            raise _OwnFailed(f"line {n}: {type(exc).__name__}") from None
        if not audio:
            raise _OwnFailed(f"line {n}: no audio")
        clips.append(_Clip(text, audio))
    return clips


async def _speak_edge_take(edge: Synthesizer, lines: list[str]) -> _Clip:
    """The whole script in one Edge call, lines joined by newlines (Edge pauses there), with its word boundaries.
    Raises _TakeFailed with a reason that holds no script text."""
    with_words = getattr(edge, "synthesize_with_words", None)
    if with_words is None:
        raise _TakeFailed("no word timings")
    text = "\n".join(lines)
    try:
        audio, boundaries = await asyncio.wait_for(with_words(text), EDGE_TAKE_TIMEOUT)
    except Exception as exc:  # a timeout too; never the text
        raise _TakeFailed(type(exc).__name__) from None
    if not audio:
        raise _TakeFailed("no audio")
    if not boundaries:
        raise _TakeFailed("no word boundaries")
    return _Clip(text, audio, list(boundaries))


async def _speak_dialogue(lines: list[str], speakers: list[str], voices: Mapping[str, Synthesizer]) -> list[_Clip]:
    """Each line in its speaker's Edge voice, in order, inside DIALOGUE_TOTAL_TIMEOUT. All or nothing: the first
    line that fails raises, and nothing is written. It never falls back to one voice."""
    async def speak() -> list[_Clip]:
        clips: list[_Clip] = []
        for n, (text, speaker) in enumerate(zip(lines, speakers, strict=True), 1):
            try:
                clips.append(await _speak_edge_line(voices[speaker], text, n))
            except VoiceoverFailed:
                raise VoiceoverFailed("one of the two voices didn't come through") from None
        return clips

    try:
        return await asyncio.wait_for(speak(), DIALOGUE_TOTAL_TIMEOUT)
    except asyncio.TimeoutError:
        log.warning("Short voiceover: the dialogue ran past %d seconds", DIALOGUE_TOTAL_TIMEOUT)
        raise VoiceoverFailed("the dialogue ran past ninety seconds") from None


async def render_voiceover(lines: list[str], folder: Path, *, own: Synthesizer | None, edge: Synthesizer,
                           timer: WordTimer | None = None, runner: Runner = run_ffmpeg,
                           prefer: str = "edge", speakers: list[str] | None = None,
                           voices: Mapping[str, Synthesizer] | None = None) -> Voiceover:
    """Speak `lines` (the script's spoken lines, in order) into `folder/voice.wav` and `folder/words.json`.
    `prefer="edge"` tries one Edge take first; "own" starts with the own voice. One voiceover at a time. An old
    voiceover is replaced only when the new one is complete. Raises VoiceoverFailed with a short reason and
    writes no files.

    With `voices` (speaker name -> Edge voice, #1108) it is a two-voice dialogue: `speakers` names who says each
    line, each line goes to that speaker's voice, and `own`, `edge` and `prefer` are not used. Either voice
    failing fails the whole voiceover."""
    if voices is not None:
        pairs = [(" ".join(line.split()), s) for line, s in zip(lines, speakers or [], strict=False) if line.strip()]
        if speakers is None or len(speakers) != len(lines) or not pairs:
            raise VoiceoverFailed("each spoken line needs a speaker")
        spoken = [text for text, _ in pairs]
        who = [s for _, s in pairs]
    else:
        spoken = [" ".join(line.split()) for line in lines if line and line.strip()]
        who = []
    if not spoken:
        raise VoiceoverFailed("the script is empty")
    if len(spoken) > MAX_LINES:
        raise VoiceoverFailed(f"the script has {len(spoken)} lines, more than {MAX_LINES}")
    if voices is not None:
        _check_voices(who, voices)
    async with _one_at_a_time:
        tmp = folder / TMP_DIR
        await asyncio.to_thread(shutil.rmtree, tmp, True)
        tmp.mkdir(parents=True)
        try:
            if voices is not None:
                clips = await _speak_dialogue(spoken, who, voices)
                ids = {s: voices[s].voice for s in dict.fromkeys(who)}  # type: ignore[attr-defined]
                return await _assemble(clips, "edge", folder, tmp, timer, runner, speakers=who, voice_ids=ids)
            clips, voice, take = None, "edge", ""
            if prefer == "edge":
                try:
                    clip = await _speak_edge_take(edge, spoken)
                    try:  # decoded here, so a take ffmpeg can't read falls back too
                        clip.samples = await _decode(clip, 1, tmp, runner, warn=False)
                    except VoiceoverFailed:
                        raise _TakeFailed("audio couldn't be decoded") from None
                    clips, take = [clip], "ok"
                except _TakeFailed as exc:
                    log.warning("Short voiceover: the one-take Edge voice failed (%s); using the old path", exc)
                    take = "failed"
            if clips is None and _ready(own):
                try:
                    clips, voice = await _speak_own(own, spoken), "own"
                except _OwnFailed as exc:
                    log.warning("Short voiceover: ARVEX's own voice failed (%s); using the Edge voice", exc)
            if clips is None:
                clips = await _speak_edge(edge, spoken)
            return await _assemble(clips, voice, folder, tmp, timer, runner, take)
        finally:
            await asyncio.to_thread(shutil.rmtree, tmp, True)
