"""The Short edit step: clips + voiceover + captions into one short.mp4. Fakes for ffmpeg, plus one real run."""

import json
import os
import subprocess

import pytest

from arvex.skills import SkillContext
from arvex.skills.youtube_visuals import YoutubeVisualsSkill
from arvex.voices import ffmpeg_path
from arvex.youtube.edit import (
    SAID_FAILED,
    SAID_NO_CLIPS,
    SAID_NO_VOICE,
    Caption,
    EditError,
    build_command,
    captions,
    clips_in,
    line_spans,
    make_short,
    write_captions,
)
from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.plan import ShortFolder
from arvex.youtube.render import RENDER, check
from arvex.youtube.words import Word

LINES = ["Copy ten things at once.", "Press Windows and V.", "Pick any one.", "That's the tip."]


def timed(lines, gap=0.4):
    words, t = [], 0.0
    for line in lines:
        for w in line.rstrip(".").split():
            words.append(Word(w.strip(".'"), t, t + gap))
            t += gap
        t += 0.3
    return words, t


def make_folder(tmp_path, kinds=("stock", "title", "face", "title"), voice=True, words=None, lines=LINES):
    folder = ShortFolder(tmp_path / "2026-10-28-tip")
    (folder.path / "visuals").mkdir(parents=True)
    (folder.path / "script.json").write_text(json.dumps(
        {"hook": lines[0], "point": lines[1:-1], "end_line": lines[-1]}), encoding="utf-8")
    for n, kind in enumerate(kinds, 1):
        (folder.visuals / f"line-{n}-{kind}.mp4").write_bytes(b"clip")
    words, total = words or timed(lines)
    (folder.path / "words.json").write_text(json.dumps({"version": 1, "seconds": total, "words": [
        {"word": w.word, "start": w.start, "end": w.end} for w in words]}), encoding="utf-8")
    if voice:
        (folder.path / "voice.wav").write_bytes(b"RIFF")
    return folder


class FakeRunner:
    def __init__(self, fail_with_captions=False):
        self.calls = []
        self.fail_with_captions = fail_with_captions

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if self.fail_with_captions and any("ass=" in a for a in args):
            raise FfmpegError("no font")
        with open(args[-1], "wb") as f:
            f.write(b"video")


async def test_each_clip_sits_under_its_spoken_line(tmp_path):
    folder = make_folder(tmp_path)
    runner = FakeRunner()
    result = await make_short(folder, runner)
    assert result.path.read_bytes() == b"video" and result.clips == 4 and result.captions and result.notes == []
    args = runner.calls[0]
    durations = [float(args[i + 1]) for i, a in enumerate(args) if a == "-t"][:4]
    words, total = timed(LINES)
    assert durations[0] == pytest.approx(words[5].start, abs=0.01)  # the hook has five words
    assert sum(durations) == pytest.approx(total, abs=0.05)
    graph = args[args.index("-filter_complex") + 1]
    assert "concat=n=4:v=1:a=0" in graph and "ass=" in graph and "crop=1080:1920" in graph
    assert args[args.index("-map", args.index("-map") + 1) + 1] == "4:a"
    assert not (folder.path / ".short.tmp.mp4").exists()
    srt = (folder.path / "captions.srt").read_text(encoding="utf-8")
    assert srt.startswith("1\n00:00:00,000 --> ") and "Copy ten things" in srt


async def test_without_a_font_it_makes_the_video_without_burned_captions(tmp_path):
    folder = make_folder(tmp_path)
    runner = FakeRunner(fail_with_captions=True)
    result = await make_short(folder, runner)
    assert not result.captions and len(runner.calls) == 2 and "captions file" in result.notes[0]
    assert (folder.path / "captions.srt").is_file() and result.path.is_file()


async def test_missing_voice_or_clips_and_uneven_counts(tmp_path):
    with pytest.raises(EditError, match="voiceover"):
        await make_short(make_folder(tmp_path / "a", voice=False), FakeRunner())
    with pytest.raises(EditError) as no_clips:
        await make_short(make_folder(tmp_path / "b", kinds=()), FakeRunner())
    assert str(no_clips.value) == SAID_NO_CLIPS
    result = await make_short(make_folder(tmp_path / "c", kinds=("stock", "title")), FakeRunner())
    assert result.clips == 2 and "even share" in result.notes[0]


async def test_a_failed_edit_leaves_no_half_video(tmp_path):
    folder = make_folder(tmp_path)

    async def broken(args, timeout):
        with open(args[-1], "wb") as f:
            f.write(b"half")
        raise FfmpegError("crashed")

    with pytest.raises(FfmpegError):
        await make_short(folder, broken)
    assert not (folder.path / "short.mp4").exists() and not (folder.path / ".short.tmp.mp4").exists()


def test_captions_group_a_few_words_and_cannot_inject_ass_codes(tmp_path):
    words = [Word("Press", 0.0, 0.3), Word("Windows", 0.3, 0.7), Word("and", 0.7, 0.9), Word("V", 0.9, 1.1),
             Word("{\\b1}x", 1.1, 1.4)]
    caps = captions(words)
    assert [c.text for c in caps] == ["Press Windows and", "V {\\b1}x"]
    assert caps[0].end == caps[1].start and caps[-1].end == 1.4
    folder = ShortFolder(tmp_path)
    ass, srt = write_captions(folder, caps)
    dialogue = [line for line in ass.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue")]
    assert dialogue[1].endswith(",V (/b1)x") and "PlayResY: 1920" in ass.read_text(encoding="utf-8")
    assert "00:00:00,900 --> 00:00:01,400" in srt.read_text(encoding="utf-8")


def test_line_spans_start_at_zero_and_end_at_the_voice_end():
    words, total = timed(LINES)
    spans = line_spans(LINES, words, total)
    assert spans[0][0] == 0.0 and spans[-1][1] == total
    assert all(a[1] == pytest.approx(b[0]) for a, b in zip(spans, spans[1:], strict=False))


def test_clips_pick_one_per_line(tmp_path):
    folder = make_folder(tmp_path, kinds=("stock", "title"))
    (folder.visuals / "line-1-title.mp4").write_bytes(b"newer")
    os.utime(folder.visuals / "line-1-stock.mp4", (1_000_000, 1_000_000))  # clearly older: some file systems
    os.utime(folder.visuals / "line-1-title.mp4", (2_000_000, 2_000_000))  # give two quick writes the same time
    (folder.visuals / "notes.txt").write_text("x")
    assert [p.name for p in clips_in(folder)] == ["line-1-title.mp4", "line-2-title.mp4"]


def test_the_command_has_no_shell_and_quotes_the_captions_path(tmp_path):
    ass = tmp_path / "it's" / "captions.ass"
    cmd = build_command([tmp_path / "a.mp4"], [(0.0, 2.0)], tmp_path / "v.wav", tmp_path / "o.mp4", ass)
    assert "\\'" in cmd[cmd.index("-filter_complex") + 1] and cmd[-1].endswith("o.mp4")


@pytest.mark.skipif(ffmpeg_path() is None, reason="no ffmpeg")
async def test_a_real_ffmpeg_run_makes_a_1080x1920_short(tmp_path):
    exe = ffmpeg_path()
    folder = make_folder(tmp_path, kinds=())

    def gen(*args):
        subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", *args], check=True, timeout=60)

    gen("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30", "-t", "1", str(folder.visuals / "line-1-stock.mp4"))
    gen("-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=25", "-t", "4", str(folder.visuals / "line-2-title.mp4"))
    gen("-f", "lavfi", "-i", "color=c=blue:size=1080x1920:rate=30", "-t", "1",
        str(folder.visuals / "line-3-face.mp4"))
    gen("-f", "lavfi", "-i", "color=c=red:size=1080x1920:rate=30", "-t", "1",
        str(folder.visuals / "line-4-title.mp4"))
    _, total = timed(LINES)
    gen("-f", "lavfi", "-i", f"sine=frequency=300:duration={total}", "-ar", "48000", "-ac", "1",
        str(folder.path / "voice.wav"))
    result = await make_short(folder)
    probe = subprocess.run([exe, "-hide_banner", "-i", str(result.path)], capture_output=True, text=True).stderr
    assert "1080x1920" in probe and "h264" in probe and "aac" in probe
    m = __import__("re").search(r"Duration: 00:00:(\d+\.\d+)", probe)
    assert m and float(m.group(1)) == pytest.approx(total, abs=0.3)
    # The render record (#1492) reads the same numbers from the real file as ffmpeg does.
    record = json.loads((folder.path / RENDER).read_text(encoding="utf-8"))
    kbps = __import__("re").search(r"Video: h264.*?, (\d+) kb/s", probe)
    assert (record["width"], record["height"], record["size"]) == (1080, 1920, result.path.stat().st_size)
    assert kbps and record["bitrate"] / 1000 == pytest.approx(int(kbps.group(1)), rel=0.05)
    assert check(result.path) is None


def test_caption_dataclass_is_plain():
    assert Caption(0.0, 1.0, "x").text == "x"


# --- the voice command ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["ARVEX, put the Short together.", "edit the short", "make the Short video",
                                  "make the video for this Short"])
def test_the_edit_phrases(text):
    assert YoutubeVisualsSkill().match(text) == ("edit", 0)


@pytest.mark.parametrize("text", ["edit the shopping list", "make the video call", "put the kettle on"])
def test_other_phrases_are_left_alone(text):
    assert YoutubeVisualsSkill().match(text) is None


async def test_the_skill_says_how_long_the_short_is_and_any_note(tmp_path):
    folder = make_folder(tmp_path / "shorts")
    folder.script.write_text("# tip", encoding="utf-8")
    skill = YoutubeVisualsSkill()
    skill.root = folder.path.parent

    async def edit(f):
        return await make_short(f, FakeRunner(fail_with_captions=True))

    skill.edit = edit
    said = await skill.run(SkillContext(), ("edit", 0))
    assert said.startswith("The Short is ready: 7 seconds from 4 clips. The captions couldn't be burned in")
    (folder.path / "voice.wav").unlink()
    assert await skill.run(SkillContext(), ("edit", 0)) == SAID_NO_VOICE

    async def crash(f):
        raise FfmpegError("boom")

    skill.edit = crash
    assert await skill.run(SkillContext(), ("edit", 0)) == SAID_FAILED
