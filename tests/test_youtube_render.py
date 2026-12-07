"""The render record (#1492): a squeezed copy of a Short is refused before upload. Fake MP4 boxes, fake HTTP, no
ffmpeg, no network.

Mistake Guardian (#1450): `test_replay_a_squeezed_19_mb_short_is_never_uploaded` replays the Revo brake Short,
which went up as a 9 MB copy squeezed under a 10 MB limit instead of the full 19 MB render.
"""

import asyncio
import json
import os
from pathlib import Path

import pytest

from arvex.youtube import render
from arvex.youtube.cut import reframe_command
from arvex.youtube.edit import build_command, build_split_command
from arvex.youtube.render import CANT_READ, NOT_FULL_QUALITY, RENDER, TOO_SMALL, Probe, check, probe, save
from arvex.youtube.review import Review
from arvex.youtube.upload import VIDEO, UploadError, next_upload, ready, upload, upload_for

from .fakes import mp4_bytes
from .test_youtube_review import make_short, voice_short
from .test_youtube_upload import NOW, TOKEN, FakeHttp, skill_for, upload_by_voice

MB = 1024 * 1024
FULL = 19 * MB
SQUEEZED = 9 * MB


def approve(folder):
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()


def rendered_short(root, data, record=True, name="2026-11-10-revo-brake"):
    """An approved Short whose `short.mp4` is `data`, with the edit step's `render.json` when `record`."""
    folder = make_short(root, name)
    voice_short(folder)
    video = folder.path / VIDEO
    video.write_bytes(data)
    if record:
        assert save(video)
    past = video.stat().st_mtime - 60
    os.utime(folder.path / "words.json", (past - 1, past - 1))
    os.utime(video, (past, past))
    approve(folder)
    return folder


def swap_keeping_time(folder, data):
    """Put another file in place of `short.mp4` with the old mtime, as a copy tool that keeps times would."""
    video = folder.path / VIDEO
    st = video.stat()
    video.write_bytes(data)
    os.utime(video, ns=(st.st_atime_ns, st.st_mtime_ns))


# ---------------------------------------------------------------- the probe reads the MP4's own boxes


def test_probe_reads_size_resolution_and_video_bitrate(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(mp4_bytes(size=5000, width=1080, height=1920, bitrate=6_000_000))
    assert probe(video) == Probe(5000, 1080, 1920, 6_000_000)


@pytest.mark.parametrize("data", [b"", b"video", b"\x00" * 1000, mp4_bytes()[:200]], ids=["empty", "text", "zeros",
                                                                                            "cut-off"])
def test_probe_of_a_file_that_isnt_an_mp4_is_none(tmp_path, data):
    video = tmp_path / "short.mp4"
    video.write_bytes(data)
    assert probe(video) is None
    assert probe(tmp_path / "missing.mp4") is None


def test_an_mp4_with_no_video_track_is_none(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(mp4_bytes().replace(b"vide", b"soun"))
    assert probe(video) is None


# ---------------------------------------------------------------- the edit step saves the record


def test_save_writes_size_resolution_bitrate_and_sha(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(mp4_bytes(size=4000, bitrate=5_000_000))
    assert save(video)
    record = json.loads((tmp_path / RENDER).read_text(encoding="utf-8"))
    assert record == {"size": 4000, "width": 1080, "height": 1920, "bitrate": 5_000_000,
                      "sha256": render.sha256(video)}
    assert not (tmp_path / (RENDER + ".tmp")).exists()


def test_a_video_that_cant_be_read_leaves_no_old_record(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(mp4_bytes())
    assert save(video)
    video.write_bytes(b"not an mp4")
    assert not save(video)
    assert not (tmp_path / RENDER).exists()


async def test_make_short_saves_the_render_record(tmp_path):
    from .test_youtube_edit import make_folder

    folder = make_folder(tmp_path)

    async def runner(args, timeout):
        Path(args[-1]).write_bytes(mp4_bytes(size=3000))

    from arvex.youtube.edit import make_short as edit_short

    result = await edit_short(folder, runner)
    record = json.loads((folder.path / RENDER).read_text(encoding="utf-8"))
    assert record["size"] == 3000 and (record["width"], record["height"]) == (1080, 1920)
    assert check(result.path) is None


def test_no_shorts_step_squeezes_a_video_to_fit_a_size(tmp_path):
    """Every Short is encoded for quality (CRF), never to a size or bitrate cap."""
    clips, spans, out = [tmp_path / "a.mp4", tmp_path / "b.mp4"], [(0.0, 2.0), (2.0, 4.0)], tmp_path / "o.mp4"
    commands = [build_command(clips, spans, tmp_path / "v.wav", out, None),
                build_split_command(clips, spans, tmp_path / "v.wav", out, None, 4.0),
                reframe_command(tmp_path / "long.mp4", 1.0, 30.0, out)]
    for args in commands:
        assert "-crf" in args
        assert not {"-fs", "-b:v", "-maxrate", "-bufsize", "-crf 51"} & set(args)


# ---------------------------------------------------------------- the check before upload


def test_a_matching_render_passes(tmp_path):
    folder = rendered_short(tmp_path, mp4_bytes(size=2000))
    assert check(folder.path / VIDEO) is None
    assert ready(folder) is None


@pytest.mark.parametrize("found", [
    Probe(2000, 1080, 1920, 1_000_000),  # lower bitrate
    Probe(2000, 720, 1280, 2_000_000),  # lower resolution
    Probe(1500, 1080, 1920, 2_000_000),  # smaller file
], ids=["bitrate", "resolution", "size"])
def test_a_lower_bitrate_resolution_or_size_fails(tmp_path, monkeypatch, found):
    folder = rendered_short(tmp_path, mp4_bytes(size=2000, bitrate=2_000_000))
    monkeypatch.setattr(render, "probe", lambda path: found)
    assert check(folder.path / VIDEO) == NOT_FULL_QUALITY
    assert ready(folder) == NOT_FULL_QUALITY


def test_other_bytes_with_the_same_numbers_fail_on_the_sha(tmp_path):
    folder = rendered_short(tmp_path, mp4_bytes(size=2000))
    swap_keeping_time(folder, mp4_bytes(size=2000, fill=b"\x01"))
    assert check(folder.path / VIDEO) == NOT_FULL_QUALITY


def test_a_broken_record_is_refused(tmp_path):
    folder = rendered_short(tmp_path, mp4_bytes(size=2000))
    for text in ("{", "[]", json.dumps({"size": "2000", "width": 1080, "height": 1920, "bitrate": 1, "sha256": "x"})):
        (folder.path / RENDER).write_text(text, encoding="utf-8")
        assert check(folder.path / VIDEO) == NOT_FULL_QUALITY


def test_an_unreadable_video_is_refused(tmp_path):
    folder = rendered_short(tmp_path, mp4_bytes(size=2000))
    swap_keeping_time(folder, b"\x00" * 2000)
    assert check(folder.path / VIDEO) == CANT_READ


def test_an_older_short_with_no_record_needs_1080x1920(tmp_path):
    full = rendered_short(tmp_path / "a", mp4_bytes(size=2000), record=False)
    assert not (full.path / RENDER).exists()
    assert ready(full) is None
    small = rendered_short(tmp_path / "b", mp4_bytes(size=2000, width=720, height=1280), record=False)
    assert ready(small) == TOO_SMALL
    landscape = rendered_short(tmp_path / "c", mp4_bytes(size=2000, width=1920, height=1080), record=False)
    assert ready(landscape) == TOO_SMALL


# ---------------------------------------------------------------- the Mistake Guardian's replay (#1450, #1492)


def test_replay_a_squeezed_19_mb_short_is_never_uploaded(tmp_path):
    """The Revo brake Short: a 19 MB render, swapped for a 9 MB 720p re-encode to fit a 10 MB limit. The copy is
    refused and YouTube gets no call at all; the untouched 19 MB file goes up whole."""
    full = mp4_bytes(size=FULL, bitrate=2_500_000, seconds=60)
    squeezed = mp4_bytes(size=SQUEEZED, width=720, height=1280, bitrate=1_200_000, seconds=60, fill=b"\x01")
    folder = rendered_short(tmp_path, full)
    item = upload_for(folder, tmp_path, NOW)

    # 1. Swapped after the approval: the approval holds the render's bytes (#1053), so it is refused already.
    swap_keeping_time(folder, squeezed)
    assert ready(folder) is not None
    http = FakeHttp()
    with pytest.raises(UploadError):
        asyncio.run(upload(item, TOKEN, http, tmp_path, NOW))
    assert http.calls == []

    # 2. The copy approved as if it were the Short: only the render record can tell, and it does.
    os.utime(folder.path / VIDEO)
    approve(folder)
    assert Review(folder).approved()
    assert ready(folder) == NOT_FULL_QUALITY
    assert next_upload(tmp_path, NOW) is None
    with pytest.raises(UploadError, match="full-quality render"):
        asyncio.run(upload(item, TOKEN, http, tmp_path, NOW))
    assert http.calls == []

    # 3. The untouched render uploads at its full 19 MB.
    folder = rendered_short(tmp_path / "again", full)
    item = next_upload(tmp_path / "again", NOW)
    assert item is not None and item.folder.path == folder.path
    assert asyncio.run(upload(item, TOKEN, http, tmp_path / "again", NOW)) == "vid123"
    (_, _, start_headers, _), (method, _, _, sent) = http.calls
    assert method == "PUT" and len(sent) == FULL and sent == full
    assert start_headers["X-Upload-Content-Length"] == str(FULL)


def test_upload_the_short_says_why_it_refused_a_squeezed_copy(tmp_path):
    folder = rendered_short(tmp_path, mp4_bytes(size=4000))
    (folder.path / VIDEO).write_bytes(mp4_bytes(size=3000, width=720, height=1280))
    approve(folder)  # the squeezed copy approved
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    asked, answered, _ = upload_by_voice(skill)
    assert answered is None and http.calls == []
    assert len(asked) == 1 and "full-quality render" in asked[0] and "put the Short together again" in asked[0]


def test_a_remade_short_uploads_after_a_squeezed_copy_was_refused(tmp_path):
    """The refusal names the way out, and taking it works: a fresh render and a fresh approval go up."""
    full = mp4_bytes(size=4000)
    folder = rendered_short(tmp_path, full)
    (folder.path / VIDEO).write_bytes(mp4_bytes(size=3000, width=720, height=1280))
    approve(folder)
    assert ready(folder) == NOT_FULL_QUALITY and render.REMAKE in NOT_FULL_QUALITY

    (folder.path / VIDEO).write_bytes(full)  # "put the Short together": a new render and its record
    assert save(folder.path / VIDEO)
    approve(folder)
    assert ready(folder) is None
    http = FakeHttp()
    assert asyncio.run(upload(next_upload(tmp_path, NOW), TOKEN, http, tmp_path, NOW)) == "vid123"
    assert http.calls[-1][3] == full


async def test_a_stop_between_the_new_video_and_its_record_leaves_no_old_record(tmp_path, monkeypatch):
    """If ARVEX stops after the new `short.mp4` is in place but before its record is saved, the old record must not
    stand for the new video (it would refuse a good render); with no record the 1080x1920 rule applies."""
    from arvex.youtube.edit import make_short as edit_short

    from .test_youtube_edit import make_folder

    folder = make_folder(tmp_path)
    (folder.path / VIDEO).write_bytes(mp4_bytes(size=3000))
    assert save(folder.path / VIDEO)

    async def runner(args, timeout):
        Path(args[-1]).write_bytes(mp4_bytes(size=5000))

    class Stopped(Exception):
        pass

    def stopped(video):
        raise Stopped

    monkeypatch.setattr(render, "save", stopped)
    with pytest.raises(Stopped):
        await edit_short(folder, runner)
    assert (folder.path / VIDEO).stat().st_size == 5000
    assert not (folder.path / RENDER).exists()
    assert check(folder.path / VIDEO) is None
