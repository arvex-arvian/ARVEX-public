"""Putting a long video together (#1114): chapter timing and rounding, captions, the length and size checks."""

import json

import pytest

from arvex.youtube import longedit
from arvex.youtube.longedit import (
    assemble,
    chapter_lines,
    chapter_problems,
    make_description,
    make_srt,
    mp4_seconds,
    stamp,
)
from arvex.youtube.longvoice import ChapterTime, LongVideoError, LongVideoRejected, Timeline
from arvex.youtube.words import Word, to_json, write_words

from .long_helpers import FakeRunner, make_script, mp4_bytes


def timeline_of(*lengths, start=0.0):
    out, t = [], start
    for n, length in enumerate(lengths):
        out.append(ChapterTime(n, "tool", f"Chapter {n}", t, t + length))
        t += length
    return Timeline(t, tuple(out))


# --- chapters ---

def test_timestamps_are_floored_to_the_whole_second():
    assert [stamp(s) for s in (0.0, 0.99, 1.0, 59.99, 60.0, 125.7, 412.6)] == [
        "0:00", "0:00", "0:01", "0:59", "1:00", "2:05", "6:52"]


def test_the_description_has_chapters_the_first_at_0_00_and_the_ai_line():
    script = make_script(tools=1)
    timeline = timeline_of(21.4, 30.2, 45.9)
    text = make_description(script, timeline)
    lines = text.splitlines()
    chapters = lines[lines.index("Chapters") + 1:lines.index("Chapters") + 4]
    assert chapters == ["0:00 Chapter 0", "0:21 Chapter 1", "0:51 Chapter 2"]
    assert lines[-1] == "Made with AI tools."
    assert "https://alpha.example.com/pricing" in text


def test_each_chapter_stamp_is_within_a_second_of_the_real_cut():
    timeline = timeline_of(21.4, 30.2, 45.9, 12.0, 80.55)
    for chapter in timeline.chapters:
        h = stamp(chapter.start)
        minutes, seconds = h.split(":")
        shown = int(minutes) * 60 + int(seconds)
        assert 0 <= chapter.start - shown < 1


@pytest.mark.parametrize("lengths", [(10.0, 10.0, 10.0), (10.0, 10.99, 10.5), (10.2, 25.9, 10.3, 99.99)])
def test_a_chapter_of_10_seconds_or_more_is_still_10_after_flooring(lengths):
    description = make_description(make_script(tools=1), timeline_of(*lengths, start=0.0))
    assert chapter_problems(description) == []


def test_chapters_under_10_seconds_or_not_starting_at_zero_are_flagged():
    assert chapter_problems("Chapters\n0:00 a\n0:09 b\n0:30 c") == ["a chapter is shorter than 10 seconds"]
    assert chapter_problems("Chapters\n0:01 a\n0:30 b") == ["the first chapter isn't at 0:00"]
    assert chapter_problems("nothing here") == ["the first chapter isn't at 0:00"]


def test_a_title_that_starts_with_a_time_is_not_read_as_a_chapter():
    script = make_script(tools=1, title="9:00 to 5:00 with three free tools")
    description = make_description(script, timeline_of(21.4, 30.2, 45.9))
    assert description.startswith("9:00 to 5:00")
    assert chapter_problems(description) == []
    # only the block after "Chapters" up to the blank line counts; a source line with a time doesn't either
    assert chapter_lines("Title\n\nChapters\n0:00 a\n0:30 b\n\nSources\n- 1:00 note: https://x.example\n") == [
        "0:00 a", "0:30 b"]
    assert chapter_lines("no heading\n0:00 a") == []


# --- captions ---

def words_of(text, step=0.4):
    return [Word(w, i * step, i * step + step - 0.05) for i, w in enumerate(text.split())]


def test_captions_lines_are_42_characters_or_fewer_and_in_order():
    words = words_of("one two three " * 60)
    blocks = make_srt(words).strip().split("\n\n")
    assert len(blocks) > 5
    previous_end = ""
    for number, block in enumerate(blocks, 1):
        index, timing, *text = block.split("\n")
        assert int(index) == number and "-->" in timing
        assert len(text) == 1 and len(text[0]) <= 42
        start, end = timing.split(" --> ")
        assert start <= end and start >= previous_end
        previous_end = start


def test_a_pause_starts_a_new_caption_line_and_a_giant_word_is_cut():
    words = [Word("hello", 0.0, 0.3), Word("there", 0.35, 0.6), Word("later", 3.0, 3.3), Word("x" * 80, 3.4, 3.8)]
    srt = make_srt(words)
    assert "hello there" in srt and "later" in srt
    assert all(len(line) <= 42 for line in srt.splitlines() if line and "-->" not in line and not line.isdigit())


def test_captions_for_no_words_are_empty():
    assert make_srt([]) == ""


# --- the MP4 length ---

def test_mp4_seconds_reads_the_movie_header(tmp_path):
    path = tmp_path / "a.mp4"
    path.write_bytes(mp4_bytes(412.6))
    assert mp4_seconds(path) == pytest.approx(412.6)


def test_mp4_seconds_is_none_for_anything_else(tmp_path):
    for content in (b"", b"not an mp4 at all", b"\0\0\0\x08free"):
        path = tmp_path / "b.mp4"
        path.write_bytes(content)
        assert mp4_seconds(path) is None
    assert mp4_seconds(tmp_path / "missing.mp4") is None


# --- assemble ---

def folder_for_assembly(tmp_path, seconds=(110.0, 100.0, 100.0), scenes=True):
    folder = tmp_path / "2026-11-02-free-ai-tools"
    (folder / "host").mkdir(parents=True)
    script = make_script(tools=1)
    timeline = timeline_of(*seconds)
    (folder / "timeline.json").write_text(json.dumps(timeline.to_json()), encoding="utf-8")
    words = words_of("alpha bravo charlie delta " * 5)
    write_words(folder / "words.json", to_json(folder.name, "edge", "edge", timeline.seconds, 48000, True, words))
    (folder / "voice.wav").write_bytes(b"wav")
    (folder / "host" / "host.txt").write_text("file 'level-0.png'\n", encoding="utf-8")
    if scenes:
        for n in range(len(seconds)):
            (folder / f"scene-{n:02d}.mp4").write_bytes(b"scene")
    return folder, script


async def test_assemble_makes_the_video_captions_and_description(tmp_path):
    folder, script = folder_for_assembly(tmp_path)
    runner = FakeRunner()
    out = await assemble(folder, script, runner)
    assert out == folder / "long.mp4" and out.read_bytes()[:8] == mp4_bytes(1)[:8]
    assert (folder / "captions.srt").read_text().startswith("1\n") and "Made with AI tools." in (
        folder / "description.txt").read_text()
    (args,) = runner.calls
    assert "2.5M" in args and "128k" in args and args[args.index("-crf") + 1] == "23"
    assert "overlay=W-w-28:H-h-28:shortest=1,format=yuv420p[v]" in args[args.index("-filter_complex") + 1]
    assert (folder / "scenes.txt").read_text().splitlines() == [f"file 'scene-0{n}.mp4'" for n in range(3)]
    assert not (folder / ".long.tmp.mp4").exists()


async def test_a_video_over_8_minutes_is_rejected_with_a_note_and_makes_no_long_mp4(tmp_path):
    folder, script = folder_for_assembly(tmp_path)
    with pytest.raises(LongVideoRejected) as raised:  # a fresh script is needed, not a rerun of this folder
        await assemble(folder, script, FakeRunner(mp4_seconds=500.0))
    assert "outside the 5:00 to 8:00" in str(raised.value) and "shorter" in raised.value.hint
    assert not (folder / "long.mp4").exists() and not (folder / "captions.srt").exists()


async def test_a_video_under_5_minutes_is_rejected_too(tmp_path):
    folder, script = folder_for_assembly(tmp_path)
    with pytest.raises(LongVideoRejected) as raised:
        await assemble(folder, script, FakeRunner(mp4_seconds=299.0))
    assert "longer" in raised.value.hint


async def test_exactly_5_and_8_minutes_are_accepted(tmp_path):
    folder, script = folder_for_assembly(tmp_path)
    await assemble(folder, script, FakeRunner(mp4_seconds=300.0))
    await assemble(folder, script, FakeRunner(mp4_seconds=480.0))


async def test_a_video_over_the_size_cap_is_refused_not_cut(tmp_path, monkeypatch):
    folder, script = folder_for_assembly(tmp_path)
    monkeypatch.setattr(longedit, "LONG_VIDEO_MAX", 1000)
    with pytest.raises(LongVideoRejected) as raised:
        await assemble(folder, script, FakeRunner(size=5000))
    assert "300 MB" in str(raised.value) and not (folder / "long.mp4").exists()


async def test_a_failing_ffmpeg_is_a_plain_error_not_a_rejection_and_keeps_the_old_video(tmp_path):
    folder, script = folder_for_assembly(tmp_path)
    (folder / "long.mp4").write_bytes(b"old video")
    with pytest.raises(LongVideoError) as raised:
        await assemble(folder, script, FakeRunner(fail_on="-filter_complex"))
    assert "putting the video together failed" in str(raised.value)
    assert not isinstance(raised.value, LongVideoRejected)  # ffmpeg may work next time: the folder stays resumable
    assert (folder / "long.mp4").read_bytes() == b"old video"


async def test_a_missing_scene_voice_or_timeline_stops_before_ffmpeg(tmp_path):
    folder, script = folder_for_assembly(tmp_path, scenes=False)
    runner = FakeRunner()
    with pytest.raises(LongVideoError):
        await assemble(folder, script, runner)
    (folder / "timeline.json").unlink()
    with pytest.raises(LongVideoError):
        await assemble(folder, script, runner)
    assert runner.calls == []


async def test_a_chapter_under_10_seconds_stops_the_assembly_as_a_rejection(tmp_path):
    folder, script = folder_for_assembly(tmp_path, seconds=(9.0, 150.0, 150.0))
    with pytest.raises(LongVideoRejected) as raised:
        await assemble(folder, script, FakeRunner())
    assert "shorter than 10 seconds" in str(raised.value) and "40 spoken words" in raised.value.hint
