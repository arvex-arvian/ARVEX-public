"""Raw clips to a captioned Short (#2083), with a fake ffmpeg `Runner` and a fake Whisper: no ffmpeg, no model."""

import asyncio
import json
import logging
import time

import pytest

from arvex.youtube import preview
from arvex.youtube.edit import SHORT_MP4
from arvex.youtube.ffmpeg import FIT, FfmpegError
from arvex.youtube.plan import ShortFolder
from arvex.youtube.rawedit import (
    CLIP,
    LOW_PRIORITY,
    SAID_NO_CLIPS,
    SAID_NO_SPEECH,
    SAID_TOO_LONG,
    SAID_UNREADABLE,
    make_raw_edit,
)
from arvex.youtube.rawedit_files import RawEditError, find_clips, inbox_root
from arvex.youtube.words import read_words

from .rawedit_helpers import FakeRunner, FakeTimer, put_clips, said, sentence


@pytest.fixture
def shorts(tmp_path):
    return tmp_path / "youtube" / "shorts"


def edit(shorts, runner, timer):
    return asyncio.run(make_raw_edit(inbox_root(shorts), shorts, timer, runner))


def three_clips(shorts):
    put_clips(inbox_root(shorts), ["a.mp4", "b.MOV", "c.mov"])
    runner = FakeRunner({"a.mp4": 20.0, "b.MOV": 20.0, "c.mov": 20.0})
    timer = FakeTimer(said(*sentence(1), 2.0, "um", *sentence(2)), said(*sentence(3)), said(*sentence(4)))
    return runner, timer


def test_three_clips_make_an_ordinary_draft_short(shorts):
    runner, timer = three_clips(shorts)
    result = edit(shorts, runner, timer)
    folder = result.folder.path
    assert folder.parent == shorts and folder.name.endswith("-raw-edit") and not result.skipped
    assert result.used == 3 and timer.calls == 3
    assert result.edit.notes == [] and result.edit.clips == 1  # one clip for the whole video, no hook note
    for name in (SHORT_MP4, "captions.srt", "voice.wav", "words.json", "script.json", f"visuals/{CLIP}"):
        assert (folder / name).is_file(), name
    script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    assert script["kind"] == "raw" and script["hook_on_screen"] is False and script["hook"] == ""
    assert [r["name"] for r in script["raw_from"]] == ["a.mp4", "b.MOV", "c.mov"]
    assert script["title"] == " ".join(sentence(1))[:60].rsplit(" ", 1)[0]
    words = [w.word for w in read_words(folder / "words.json")]
    assert "um" not in words and len(words) == 32
    assert json.loads((shorts / "latest.json").read_text(encoding="utf-8")) == {"folder": folder.name}
    # the preview page shows it as a current video, and nothing was uploaded or queued here
    page = preview.preview(ShortFolder(folder))
    assert page["video"] is True and page["captions"]


def test_one_render_fits_every_piece_without_stretching(shorts):
    runner, timer = three_clips(shorts)
    edit(shorts, runner, timer)
    (render,) = runner.renders()
    assert "-/filter_complex" in render  # the graph is read from a file, not passed on the command line
    (graph,) = runner.graphs
    assert graph.count(FIT) == 4  # clip 1 has two pieces around its silence and filler
    assert "force_original_aspect_ratio=decrease" in FIT and "pad=" in FIT
    assert "concat=n=4:v=1:a=1" in graph
    # the edit's own Short is then made from the one fitted clip, 1080x1920 H.264 + AAC
    final = runner.calls[-1]
    assert "libx264" in final and "aac" in final


def test_ffmpeg_runs_below_normal_priority_by_default():
    assert LOW_PRIORITY.keywords == {"low_priority": True}
    assert make_raw_edit.__defaults__[0] is LOW_PRIORITY


def test_longer_footage_is_trimmed_to_60_seconds_at_a_sentence_end(shorts):
    put_clips(inbox_root(shorts), ["long.mp4"])
    words = [w for n in range(25) for w in sentence(n)]  # 100 s of speech
    result = edit(shorts, FakeRunner({"long.mp4": 101.0}), FakeTimer(said(*words)))
    data = json.loads((result.folder.path / "words.json").read_text(encoding="utf-8"))
    assert data["seconds"] <= 60.0 and result.seconds <= 60.0
    lines = json.loads((result.folder.path / "script.json").read_text(encoding="utf-8"))["point"]
    assert lines[-1].endswith(".")


@pytest.mark.parametrize("make", [False, True])
def test_an_empty_or_missing_inbox_says_so(shorts, make):
    if make:
        inbox_root(shorts).mkdir(parents=True)
        (inbox_root(shorts) / "notes.txt").write_text("not a clip", encoding="utf-8")
    with pytest.raises(RawEditError, match=SAID_NO_CLIPS):
        edit(shorts, FakeRunner({}), FakeTimer())
    assert not shorts.exists() or not any(shorts.iterdir())


def test_an_unreadable_clip_is_skipped_and_named_by_number(shorts):
    put_clips(inbox_root(shorts), ["a.mp4", "broken.mp4", "c.mp4"])
    runner = FakeRunner({"a.mp4": 5.0, "c.mp4": 5.0}, broken={"broken.mp4"})
    result = edit(shorts, runner, FakeTimer(said(*sentence(1)), said(*sentence(2))))
    assert result.used == 2 and result.notes == ["I skipped clip 2: I couldn't read it."]


def test_whisper_failing_on_one_clip_skips_only_that_clip(shorts):
    put_clips(inbox_root(shorts), ["a.mp4", "b.mp4"])
    result = edit(shorts, FakeRunner({"a.mp4": 5.0, "b.mp4": 5.0}),
                  FakeTimer(RuntimeError("cuda"), said(*sentence(1))))
    assert result.used == 1 and "clip 1" in result.notes[0]


def test_no_readable_clip_leaves_no_folder(shorts):
    put_clips(inbox_root(shorts), ["a.mp4", "b.mp4"])
    with pytest.raises(RawEditError, match=SAID_UNREADABLE):
        edit(shorts, FakeRunner({}, broken={"a.mp4", "b.mp4"}), FakeTimer())
    assert not any(p.is_dir() for p in shorts.iterdir())


def test_silent_clips_say_there_is_no_speech(shorts):
    put_clips(inbox_root(shorts), ["a.mp4"])
    with pytest.raises(RawEditError, match=SAID_NO_SPEECH):
        edit(shorts, FakeRunner({"a.mp4": 5.0}), FakeTimer(said("um", "uh")))


def test_a_first_clip_over_ten_minutes_is_refused_before_whisper(shorts):
    put_clips(inbox_root(shorts), ["huge.mp4"])
    timer = FakeTimer()
    with pytest.raises(RawEditError, match=SAID_TOO_LONG.format(n=1)):
        edit(shorts, FakeRunner({"huge.mp4": 601.0}), timer)
    assert timer.calls == 0


def test_the_originals_are_never_changed(shorts):
    paths = put_clips(inbox_root(shorts), ["a.mp4", "b.mp4", "c.mp4"])
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    runner, timer = FakeRunner({p.name: 5.0 for p in paths}), FakeTimer(*[said(*sentence(n)) for n in range(3)])
    edit(shorts, runner, timer)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths} == before
    assert sorted(p.name for p in inbox_root(shorts).iterdir()) == ["a.mp4", "b.mp4", "c.mp4"]
    assert not any(str(inbox_root(shorts)) in a for call in runner.calls for a in call if a.endswith(".tmp.wav")
                   or a.endswith(".tmp.mp4"))


def test_the_same_clips_are_not_edited_twice(shorts):
    runner, timer = three_clips(shorts)
    first = edit(shorts, runner, timer)
    again = edit(shorts, runner, FakeTimer())
    assert again.skipped and again.folder.path == first.folder.path


def test_a_failed_render_is_redone_in_the_same_folder(shorts):
    runner, timer = three_clips(shorts)
    runner.fail_render = True
    with pytest.raises(FfmpegError):
        edit(shorts, runner, timer)
    (left,) = [p for p in shorts.iterdir() if p.is_dir()]
    assert not (left / SHORT_MP4).exists()
    runner.fail_render = False
    timer = FakeTimer(said(*sentence(1)), said(*sentence(3)), said(*sentence(4)))
    assert edit(shorts, runner, timer).folder.path == left
    assert (left / SHORT_MP4).is_file()


def test_the_inbox_order_settle_time_and_cap(tmp_path):
    inbox = tmp_path / "raw-inbox"
    put_clips(inbox, [f"{n:02d}.mp4" for n in range(12, 0, -1)] + ["x.mkv", "empty.mov"])
    (inbox / "empty.mov").write_bytes(b"")
    found = find_clips(inbox, time.time())
    assert [p.name for p in found] == [f"{n:02d}.mp4" for n in range(12, 0, -1)]  # the edit caps them (MAX_CLIPS)
    put_clips(inbox, ["fresh.mp4"], age=1.0)
    assert "fresh.mp4" not in [p.name for p in find_clips(tmp_path / "raw-inbox", time.time())]


def test_no_transcript_text_reaches_the_log(shorts, caplog):
    put_clips(inbox_root(shorts), ["secret-plan.mp4", "broken.mp4"])
    caplog.set_level(logging.DEBUG)
    runner = FakeRunner({"secret-plan.mp4": 5.0}, broken={"broken.mp4"})
    edit(shorts, runner, FakeTimer(said("Pineapple", "confidential", "words.")))
    text = caplog.text.lower()
    assert caplog.records and "pineapple" not in text and "confidential" not in text and "secret-plan" not in text
