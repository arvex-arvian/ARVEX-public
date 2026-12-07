"""The long-video voice and timeline (#1114): per-chapter takes, joined with gaps, and the length check."""

import json

import pytest

from arvex.youtube import longvoice
from arvex.youtube.longvoice import (
    GAP_SECONDS,
    ChapterTime,
    LongVideoError,
    LongVideoRejected,
    Timeline,
    check_length,
    length_hint,
    read_timeline,
    voice_chapters,
)
from arvex.youtube.words import read_words

from .long_helpers import FakeEdge, FakeRunner, make_script


def chapters_script(n=3, steps=False):
    script = make_script(tools=n - 2)
    if steps:
        script["chapters"][1] = {"kind": "steps", "title": "How", "say": script["chapters"][1]["say"], "facts": [],
                                 "data": {"heading": "Three steps", "steps": ["a", "b", "c"]}}
    return script


async def test_each_chapter_is_spoken_once_and_the_gap_belongs_to_the_chapter_before(tmp_path):
    edge = FakeEdge(seconds=[3.0, 4.0, 5.0])
    timeline = await voice_chapters(chapters_script(), tmp_path, edge, runner=FakeRunner())
    assert len(edge.texts) == 3
    starts = [c.start for c in timeline.chapters]
    assert starts[0] == 0.0
    assert starts[1] == pytest.approx(3.0 + GAP_SECONDS, abs=0.01)
    assert starts[2] == pytest.approx(3.0 + 4.0 + 2 * GAP_SECONDS, abs=0.01)
    # a chapter runs until the next one starts; the last runs to the end of the voice
    assert timeline.chapters[0].end == pytest.approx(starts[1])
    assert timeline.chapters[2].end == pytest.approx(timeline.seconds)
    assert timeline.seconds == pytest.approx(12.0 + 2 * GAP_SECONDS, abs=0.01)


async def test_the_files_are_written_and_read_back(tmp_path):
    timeline = await voice_chapters(chapters_script(), tmp_path, FakeEdge(2.0), runner=FakeRunner())
    assert (tmp_path / "voice.wav").is_file() and not (tmp_path / ".longvoice-tmp").exists()
    assert read_timeline(tmp_path / "timeline.json") == Timeline(
        round(timeline.seconds, 3), tuple(ChapterTime(c.n, c.kind, c.title, round(c.start, 3), round(c.end, 3),
                                                      tuple(round(r, 3) for r in c.reveals))
                                          for c in timeline.chapters))
    words = read_words(tmp_path / "words.json")
    assert words and words[0].start >= 0 and words[-1].end <= timeline.seconds + 0.01
    assert all(a.start <= b.start for a, b in zip(words, words[1:], strict=False))


async def test_steps_get_reveal_times_inside_the_chapter(tmp_path):
    timeline = await voice_chapters(chapters_script(steps=True), tmp_path, FakeEdge(12.0), runner=FakeRunner())
    steps = timeline.chapters[1]
    assert steps.kind == "steps" and len(steps.reveals) == 3
    assert steps.reveals[0] >= longvoice.ENTRANCE
    assert all(b - a >= longvoice.REVEAL - 1e-6 for a, b in zip(steps.reveals, steps.reveals[1:], strict=False))
    assert steps.reveals[-1] <= steps.seconds - longvoice.EXIT - longvoice.REVEAL
    assert timeline.chapters[0].reveals == ()


async def test_a_failing_voice_raises_a_plain_error_and_leaves_no_files(tmp_path):
    edge = FakeEdge(2.0, fail_on=1)
    with pytest.raises(LongVideoError) as raised:
        await voice_chapters(chapters_script(), tmp_path, edge, runner=FakeRunner())
    assert "voice service" in str(raised.value)
    assert not (tmp_path / "voice.wav").exists() and not (tmp_path / "timeline.json").exists()
    assert not (tmp_path / ".longvoice-tmp").exists()


async def test_a_chapter_with_nothing_to_say_is_refused(tmp_path):
    script = chapters_script()
    script["chapters"][1]["say"] = "  "
    with pytest.raises(LongVideoError):
        await voice_chapters(script, tmp_path, FakeEdge(2.0), runner=FakeRunner())


async def test_loudness_failing_keeps_the_raw_voice(tmp_path):
    runner = FakeRunner(fail_on="-af")
    await voice_chapters(chapters_script(), tmp_path, FakeEdge(2.0), runner=runner)
    assert (tmp_path / "voice.wav").is_file()
    assert json.loads((tmp_path / "words.json").read_text())["normalised"] is False


def timeline_of(*lengths):
    out, t = [], 0.0
    for n, length in enumerate(lengths):
        out.append(ChapterTime(n, "tool", f"c{n}", t, t + length))
        t += length
    return Timeline(t, tuple(out))


def test_a_voice_of_exactly_5_to_8_minutes_passes():
    check_length(timeline_of(100.0, 100.0, 100.0))  # 300 s
    check_length(timeline_of(160.0, 160.0, 160.0))  # 480 s


def test_a_voice_over_8_minutes_is_rejected_before_any_render_with_a_line_to_speak_and_a_hint():
    with pytest.raises(LongVideoRejected) as raised:
        check_length(timeline_of(173.4, 173.3, 173.3))  # 8:40
    text = str(raised.value)
    assert "8 minutes 40" in text and "over the 8-minute limit" in text and "Nothing was rendered" in text
    assert isinstance(raised.value, LongVideoError)  # the job still treats it as a failure
    assert raised.value.hint == ("The last script took 8 minutes 40 to speak, over the 8-minute limit: write this "
                                 "one about 12% shorter, with fewer spoken words in every chapter.")


def test_a_voice_under_5_minutes_is_rejected_with_a_hint_to_write_longer():
    with pytest.raises(LongVideoRejected) as raised:
        check_length(timeline_of(90.0, 90.0, 90.0))
    assert "under the 5-minute minimum" in str(raised.value)
    assert "4 minutes 30" in raised.value.hint and "longer" in raised.value.hint


def test_a_chapter_under_10_seconds_is_rejected_even_when_the_total_is_fine():
    with pytest.raises(LongVideoRejected) as raised:
        check_length(timeline_of(150.0, 9.9, 150.0))
    assert "Chapter 2 is only 9 seconds" in str(raised.value)
    assert raised.value.hint == ("In the last script chapter 2 took only 9 seconds to speak: give every chapter at "
                                 "least 40 spoken words.")


def test_the_length_hint_names_the_direction_and_is_empty_inside_the_limits():
    assert "shorter" in length_hint(520.0) and "longer" in length_hint(200.0)
    assert length_hint(400.0) == "" and length_hint(0.0) == ""
    assert "sk-" not in length_hint(520.0)  # numbers and fixed words only


async def test_a_real_length_voice_passes_the_length_check(tmp_path):
    """Three chapters of about 101 s each make a 5:03 voice: the check passes and the render may start."""
    timeline = await voice_chapters(chapters_script(), tmp_path, FakeEdge(101.0), runner=FakeRunner())
    check_length(timeline)
    assert 300 < timeline.seconds < 480
