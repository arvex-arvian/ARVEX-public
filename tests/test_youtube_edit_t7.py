"""T7 "stopwatch + N steps" split screen (#1107): the filter graph, N and k/N, the stopwatch and the fallbacks.

Fake ffmpeg `Runner`, no real ffmpeg.
"""

import json
import subprocess
from pathlib import Path

import pytest

from arvex.voices import ffmpeg_path
from arvex.youtube.edit import (
    CAPTION_STYLE,
    TEMPLATE_STYLES,
    make_short,
    stopwatch_text,
    t7_overlays,
)

from .test_youtube_edit import FakeRunner, make_folder, timed

T7_LINES = ["Remove a background in three steps.", "Open the free tool.", "Drop in your photo.", "Save the result.",
            "That was it."]
KINDS = ("face", "screen", "screen", "screen", "face")


def t7_folder(tmp_path, kinds=KINDS, lines=T7_LINES, words=None, template="T7"):
    folder = make_folder(tmp_path, kinds=kinds, lines=lines, words=words)
    data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    (folder.path / "script.json").write_text(json.dumps({**data, "template": template}), encoding="utf-8")
    return folder


def graph_of(args):
    return args[args.index("-filter_complex") + 1]


def events(folder, style):
    lines = (folder.path / "captions.ass").read_text(encoding="utf-8").splitlines()
    return [line.split(",,0,0,0,,", 1)[1] for line in lines if line.startswith("Dialogue") and f",{style}," in line]


def plain(event):
    return event.split("}", 1)[1]


async def test_t7_builds_a_split_screen_with_the_screen_clips_below(tmp_path):
    folder = t7_folder(tmp_path)
    runner = FakeRunner()
    result = await make_short(folder, runner)
    assert result.captions and result.notes == [] and result.clips == 5
    args = runner.calls[0]
    graph = graph_of(args)
    inputs = [Path(args[i + 1]).name for i, a in enumerate(args) if a == "-i"]
    assert inputs == ["line-1-face.mp4", "line-2-screen.mp4", "line-3-screen.mp4", "line-4-screen.mp4", "voice.wav"]
    assert args[args.index("-stream_loop") + 1] == "-1"  # the character loops for the whole Short
    assert float(args[args.index("-t") + 1]) == pytest.approx(timed(T7_LINES)[1], abs=0.01)
    assert "[0:v]scale=1080:880:force_original_aspect_ratio=decrease,pad=1080:880" in graph  # fit, never stretch
    assert "crop=" not in graph
    assert graph.count("color=c=black:s=1080x880") == 2  # the two lines with no screen clip show black
    assert "concat=n=5:v=1:a=0[bottom]" in graph and "overlay=0:1040,ass=" in graph
    assert args[args.index("-map", args.index("-map") + 1) + 1] == "4:a"


async def test_t7_headline_counter_and_stopwatch_reach_the_burned_captions(tmp_path):
    folder = t7_folder(tmp_path)
    await make_short(folder, FakeRunner())
    assert events(folder, "Head") == ["{\\an8\\pos(540,50)}3 STEPS IN 30 SECONDS"]
    assert [plain(e) for e in events(folder, "Step")] == ["STEP 1/3", "STEP 2/3", "STEP 3/3"]
    clock = [plain(e) for e in events(folder, "Clock")]
    assert clock[0] == clock[1] == "0:00.0" and clock[-1] != "0:00.0"
    assert "Style: Head," in (folder.path / "captions.ass").read_text(encoding="utf-8")


def test_t7_stopwatch_starts_at_the_first_screen_line_and_holds_after_the_last():
    spans = [(0.0, 2.0), (2.0, 5.0), (5.0, 8.0), (8.0, 10.0)]
    out = t7_overlays(["face", "screen", "screen", "face"], spans, 10.0)
    clock = [c for c in out if c.style == "Clock"]
    assert (clock[0].start, clock[0].end, clock[0].text) == (0.0, 2.0, "0:00.0")  # waiting, at zero
    assert clock[1].start == 2.0 and clock[1].text == "0:00.0"  # starts with the first screen line
    assert clock[-2].text == "0:05.9" and clock[-2].end == pytest.approx(8.0)  # stops with the last one
    assert (clock[-1].start, clock[-1].end, clock[-1].text) == (8.0, 10.0, "0:06.0")  # then holds
    steps = [(c.text, c.start, c.end) for c in out if c.style == "Step"]
    assert steps == [("STEP 1/2", 2.0, 5.0), ("STEP 2/2", 5.0, 10.0)]
    assert [c.text for c in out if c.style == "Head"] == ["2 STEPS IN 30 SECONDS"]
    assert t7_overlays(["face", "title"], spans[:2], 5.0) == []


def test_stopwatch_text_shows_minutes_seconds_and_tenths():
    assert [stopwatch_text(t) for t in (0, 0.04, 0.06, 59.95, 61.2, -1)] == [
        "0:00.0", "0:00.0", "0:00.1", "1:00.0", "1:01.2", "0:00.0"]


async def test_t7_captions_stay_in_the_band_between_the_halves(tmp_path):
    folder = t7_folder(tmp_path)
    await make_short(folder, FakeRunner())
    text = (folder.path / "captions.ass").read_text(encoding="utf-8")
    assert TEMPLATE_STYLES["T7"] in text and ",1,5,1,5,60,60,0,1" in TEMPLATE_STYLES["T7"]  # centred, margin 0
    assert any(line.startswith("Dialogue") and ",Caption," in line and "Remove" in line for line in text.splitlines())
    assert "Remove a background" in (folder.path / "captions.srt").read_text(encoding="utf-8")


@pytest.mark.parametrize("kinds, why", [(("face", "title", "stock", "face", "title"), "screen recording"),
                                        (("screen",) * 5, "character clip")])
async def test_t7_without_screen_or_character_clips_uses_the_usual_layout(tmp_path, kinds, why):
    folder = t7_folder(tmp_path, kinds=kinds)
    runner = FakeRunner()
    result = await make_short(folder, runner)
    assert why in result.notes[0] and "usual full-frame layout" in result.notes[0] and result.path.is_file()
    graph = graph_of(runner.calls[0])
    assert "crop=1080:1920" in graph and "[bottom]" not in graph
    text = (folder.path / "captions.ass").read_text(encoding="utf-8")
    assert CAPTION_STYLE in text and "STEPS IN" not in text


async def test_t7_without_a_font_keeps_the_split_screen_without_text(tmp_path):
    folder = t7_folder(tmp_path)
    runner = FakeRunner(fail_with_captions=True)
    result = await make_short(folder, runner)
    assert not result.captions and len(runner.calls) == 2 and "captions file" in result.notes[0]
    retry = graph_of(runner.calls[1])
    assert "[bottom]" in retry and "ass=" not in retry
    assert (folder.path / "captions.srt").is_file()


async def test_t7_says_when_the_steps_take_longer_than_thirty_seconds(tmp_path):
    lines = [" ".join([w] * 12) for w in ("Open", "Drop", "Save", "Done", "Bye")]
    folder = t7_folder(tmp_path, lines=lines, words=timed(lines, gap=1.0))
    result = await make_short(folder, FakeRunner())
    assert any("not 30" in n for n in result.notes)


@pytest.mark.skipif(ffmpeg_path() is None, reason="no ffmpeg")
async def test_a_real_ffmpeg_run_makes_a_1080x1920_split_screen(tmp_path):
    exe = ffmpeg_path()
    folder = t7_folder(tmp_path)
    for clip in folder.visuals.iterdir():
        clip.unlink()

    def gen(*args):
        subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", *args], check=True, timeout=60)

    gen("-f", "lavfi", "-i", "color=c=blue:size=720x1280:rate=25", "-t", "1", str(folder.visuals / "line-1-face.mp4"))
    for n in (2, 3, 4):
        gen("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30", "-t", "1",
            str(folder.visuals / f"line-{n}-screen.mp4"))
    gen("-f", "lavfi", "-i", "color=c=red:size=1080x1920:rate=30", "-t", "1", str(folder.visuals / "line-5-face.mp4"))
    _, total = timed(T7_LINES)
    gen("-f", "lavfi", "-i", f"sine=frequency=300:duration={total}", "-ar", "48000", "-ac", "1",
        str(folder.path / "voice.wav"))
    result = await make_short(folder)
    probe = subprocess.run([exe, "-hide_banner", "-i", str(result.path)], capture_output=True, text=True).stderr
    assert "1080x1920" in probe and "h264" in probe and "aac" in probe


async def test_other_templates_keep_the_full_frame_graph(tmp_path):
    folder = t7_folder(tmp_path, template="T3")
    runner = FakeRunner()
    await make_short(folder, runner)
    assert "[bottom]" not in graph_of(runner.calls[0]) and "crop=1080:1920" in graph_of(runner.calls[0])
