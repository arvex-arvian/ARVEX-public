"""Accent check: how many words does ARVEX get wrong when Dilshan reads real commands? (#679)

    python -m arvex.accent record                   read ~25 short lines; saves data/accent/NN.wav
    python -m arvex.accent check [--models a,b,c]   decode them with each Whisper model and score
    python -m arvex.accent check --apply            ...then ask before adding suggested words

Everything stays on this PC under `<data>/accent/` (git-ignored). Nothing is uploaded. The only
download is Whisper model weights, the same way `stt.py` gets them. `sounddevice` and
`faster_whisper` are imported only when recording or checking, so tests never load them.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys
from collections.abc import Callable

# The check moved to accent_<part>.py in #1728; every name other code imports is re-exported here.
from .accent_models import Clip, ModelRow, Result, Transcriber, recommend, run_check  # noqa: F401
from .accent_record import accent_folder, arvex_is_running, load_clips, read_lines, record, save_clip  # noqa: F401
from .accent_report import _focus, read_result, recommendation_text, render_report, write_report, write_session  # noqa: F401
from .accent_score import (  # noqa: F401
    DEFAULT_MODELS,
    FALLBACK_MODEL,
    FOLDER,
    LINES_SOURCE,
    MAX_PAIR_WORDS,
    MAX_SECONDS_PER_SENTENCE,
    MIN_REPEATS,
    RECORD_TIMEOUT,
    REPORT_JSON,
    REPORT_MD,
    SESSION_JSON,
    TIE_POINTS,
    WORST_LINES,
    align,
    normalise,
    score,
    wer,
    word_pair,
)
from .accent_suggest import Suggestions, apply, new_suggestions, suggest  # noqa: F401
from .audio import SAMPLE_RATE, Microphone, SegmenterConfig, SpeechSegmenter, check_mic, silent_mic_advice  # noqa: F401
from .config import Settings
from .stt import DEFAULT_VOCABULARY, load_fixups, load_vocabulary  # noqa: F401
from .voiceid import VoiceIdError, _write_atomic, load_wav  # noqa: F401

# ---------------------------------------------------------------- command line

def _whisper(settings: Settings) -> Callable[[str], Transcriber]:
    def make(name: str) -> Transcriber:
        from .stt import WhisperTranscriber

        return WhisperTranscriber(name, settings.whisper_device, settings.whisper_compute_type,
                                  beam_size=settings.whisper_beam_size, retry=False)

    return make


async def check(settings: Settings, models: list[str], do_apply: bool, ask: Callable[[str], str] = input,
                say: Callable[[str], None] = print, make: Callable[[str], Transcriber] | None = None) -> int:
    folder = accent_folder(settings)
    clips = load_clips(folder)
    if not clips:
        say("No recordings yet. Run: python -m arvex.accent record")
        return 1
    data = settings.db_path.parent
    vocabulary, fixups = load_vocabulary(data / "vocabulary.txt"), load_fixups(data / "fixups.txt")
    say(f"Checking {len(clips)} lines with {', '.join(models)}. The first run of a model downloads it.")
    rows = await run_check(clips, models, make or _whisper(settings), vocabulary, fixups, progress=say)
    recommended = recommend(rows)
    focus = _focus(rows, recommended)
    suggestions = suggest(focus.results, vocabulary, fixups) if focus else Suggestions()
    path = write_report(folder, rows, recommended, suggestions)
    say("\n" + render_report(rows, recommended, suggestions, datetime.date.today()))
    say(f"Saved {path}")
    if do_apply:
        apply(suggestions, data, ask, say)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m arvex.accent", description="How well does ARVEX hear you?")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("record", help="read the lines aloud and save them under data/accent")
    check_parser = sub.add_parser("check", help="score Whisper models on your recordings")
    check_parser.add_argument("--models", default=",".join(DEFAULT_MODELS), help="comma-separated Whisper models")
    check_parser.add_argument("--apply", action="store_true", help="ask, then add suggested words to your files")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    try:
        if args.command == "record":
            return asyncio.run(record(settings))
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        return asyncio.run(check(settings, models, args.apply)) if models else 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
