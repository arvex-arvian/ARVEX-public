"""The raw-clips edit's limits (#2083): the Windows command line, a Whisper timeout, a full inbox, the caption
fallback. Fake ffmpeg and Whisper: no ffmpeg, no model."""

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from arvex.skills.raw_edit_words import done_line
from arvex.youtube import rawedit
from arvex.youtube.rawedit import SAID_SLOW, SAID_TOO_LONG, make_raw_edit
from arvex.youtube.rawedit_commands import render_command
from arvex.youtube.rawedit_cuts import MAX_PIECES, Piece, trim_to
from arvex.youtube.rawedit_files import MAX_CLIPS, RawEditError, inbox_root
from arvex.youtube.words import Word

from .rawedit_helpers import FakeRunner, FakeTimer, put_clips, said, sentence

WINDOWS_LIMIT = 32767


@pytest.fixture
def shorts(tmp_path):
    return tmp_path / "youtube" / "shorts"


def edit(shorts, runner, timer):
    return asyncio.run(make_raw_edit(inbox_root(shorts), shorts, timer, runner))


def tiny_pieces(n, seconds=0.2):
    """`n` one-word pieces, as choppy speech with a filler between every word gives; every 5th ends a sentence."""
    return [Piece(0, k * 0.5, k * 0.5 + seconds, (Word("so." if k % 5 == 4 else "so", k * 0.5, k * 0.5 + 0.15),))
            for k in range(n)]


def test_too_many_pieces_are_trimmed_at_a_sentence_end():
    kept = trim_to(tiny_pieces(400))  # 80 s of 0.2 s pieces: the piece cap bites before the 60 s limit
    assert len(kept) <= MAX_PIECES and kept[-1].words[-1].word == "so."
    assert len(kept) == MAX_PIECES  # piece 150 (k=149) ends a sentence


def test_the_worst_render_command_fits_on_a_windows_command_line():
    folder = Path("C:/Users/a-rather-long-user-name/Documents/ARVEX/data/youtube/shorts/2026-11-26-raw-edit-12")
    clip = Path("C:/Users/a-rather-long-user-name/Documents/ARVEX/data/youtube/raw-inbox/"
                "IMG_1234 a long take name with spaces and more words.MOV")
    pieces = trim_to(tiny_pieces(1000))
    exe = ("C:/Users/a-rather-long-user-name/AppData/Local/Programs/Python/Python312/Lib/site-packages/"
           "imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v7.1.exe")
    args = render_command([clip], pieces, folder / ".raw-graph.tmp.txt", folder / "visuals/.raw.tmp.mp4",
                          folder / ".voice.tmp.wav")
    line = subprocess.list2cmdline([exe, "-hide_banner", "-loglevel", "error", "-y", *args])
    assert len(line) < WINDOWS_LIMIT


class HangingTimer(FakeTimer):
    """Clip `hang` (1-based) never finishes, like a stuck Whisper thread."""

    def __init__(self, hang, *clips):
        super().__init__(*clips)
        self.hang = hang

    async def word_times(self, audio):
        if self.calls + 1 == self.hang:
            self.calls += 1
            await asyncio.Event().wait()
        return await super().word_times(audio)


@pytest.fixture
def quick_whisper(monkeypatch):
    monkeypatch.setattr(rawedit, "WHISPER_TIMEOUT", 0.05)
    monkeypatch.setattr(rawedit, "WHISPER_PER_SECOND", 0.0)


def test_a_whisper_timeout_stops_the_edit_with_what_it_has(shorts, quick_whisper):
    put_clips(inbox_root(shorts), ["a.mp4", "b.mp4", "c.mp4"])
    timer = HangingTimer(2, said(*sentence(1)), said(*sentence(3)))
    result = edit(shorts, FakeRunner({"a.mp4": 5.0, "b.mp4": 5.0, "c.mp4": 5.0}), timer)
    assert timer.calls == 2  # clip 3 never queued behind the stuck one
    assert result.used == 1 and result.notes == ["I stopped at clip 2: Whisper took too long."]


def test_a_whisper_timeout_on_the_first_clip_says_so(shorts, quick_whisper):
    put_clips(inbox_root(shorts), ["a.mp4", "b.mp4"])
    timer = HangingTimer(1, said(*sentence(1)))
    with pytest.raises(RawEditError, match=SAID_SLOW):
        edit(shorts, FakeRunner({"a.mp4": 5.0, "b.mp4": 5.0}), timer)
    assert timer.calls == 1 and not any(p.is_dir() for p in shorts.iterdir())


def test_a_full_inbox_uses_the_oldest_clips_and_says_so(shorts):
    names = [f"{n:02d}.mp4" for n in range(MAX_CLIPS + 2)]
    put_clips(inbox_root(shorts), names)
    timer = FakeTimer(*[said(*sentence(n)) for n in range(MAX_CLIPS)])
    result = edit(shorts, FakeRunner(dict.fromkeys(names, 5.0)), timer)
    assert result.notes == [f"I used the oldest {MAX_CLIPS} of the {MAX_CLIPS + 2} clips in the raw inbox."]
    script = json.loads((result.folder.path / "script.json").read_text(encoding="utf-8"))
    assert [r["name"] for r in script["raw_from"]] == names[:MAX_CLIPS]


def test_captions_that_could_not_be_burned_in_are_spoken(shorts):
    put_clips(inbox_root(shorts), ["a.mp4"])
    result = edit(shorts, FakeRunner({"a.mp4": 5.0}, fail_captions=True), FakeTimer(said(*sentence(1))))
    assert result.edit.captions is False
    assert "captions couldn't be burned in" in done_line(result.seconds, result.notes)


def test_too_long_names_the_clip_that_is(shorts):
    put_clips(inbox_root(shorts), ["broken.mp4", "huge.mp4"])
    with pytest.raises(RawEditError, match=SAID_TOO_LONG.format(n=2)):
        edit(shorts, FakeRunner({"huge.mp4": 601.0}, broken={"broken.mp4"}), FakeTimer())
