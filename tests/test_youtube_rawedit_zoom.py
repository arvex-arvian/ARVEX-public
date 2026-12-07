"""Zoom cuts and one lossy encode in a raw-clips edit (#2189), with a fake ffmpeg `Runner`: no ffmpeg, no model."""

import asyncio

from arvex.youtube.ffmpeg import FIT
from arvex.youtube.rawedit import make_raw_edit
from arvex.youtube.rawedit_commands import INTERMEDIATE, ZOOM, ZOOM_SIZE, render_command, render_graph, zoomed
from arvex.youtube.rawedit_cuts import Piece
from arvex.youtube.rawedit_files import inbox_root

from .rawedit_helpers import FakeRunner, FakeTimer, put_clips, said, sentence


def piece(clip, start=0.0, end=2.0):
    return Piece(clip, start, end, ())


def test_every_other_jump_cut_of_a_clip_is_zoomed_and_a_new_clip_starts_wide():
    pieces = [piece(0), piece(0, 3, 5), piece(0, 6, 8), piece(1), piece(1, 3, 5), piece(2)]
    assert zoomed(pieces) == [False, True, False, False, True, False]
    assert zoomed([]) == [] and zoomed([piece(0)]) == [False]


def test_the_zoom_is_light_centred_and_keeps_the_frame_size():
    w, h = ZOOM_SIZE
    assert w % 2 == 0 and h % 2 == 0  # 4:2:0 needs even sizes
    assert 1.05 <= w / 1080 <= 1.2 and abs(w / 1080 - h / 1920) < 0.01  # light, and the same both ways
    assert ZOOM.endswith("crop=1080:1920")  # crop's default position is the centre


def test_the_graph_zooms_only_the_alternate_pieces_after_fitting():
    graph = render_graph([piece(0), piece(0, 3, 5), piece(1)]).split(";")
    assert graph[0] == f"[0:v:0]setpts=PTS-STARTPTS,{FIT},setsar=1[v0]"
    assert graph[2] == f"[1:v:0]setpts=PTS-STARTPTS,{FIT},{ZOOM},setsar=1[v1]"
    assert ZOOM not in graph[4]
    assert graph[-1].endswith("concat=n=3:v=1:a=1[v][a]")


def test_the_render_is_lossless_so_only_the_caption_burn_is_lossy(tmp_path):
    args = render_command([tmp_path / "a.mp4"], [piece(0)], tmp_path / "g.txt", tmp_path / "v.mp4", tmp_path / "w.wav")
    video = args[args.index("[v]"):args.index(str(tmp_path / "v.mp4"))]
    assert INTERMEDIATE == ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0"]
    assert all(a in video for a in INTERMEDIATE) and "-crf" not in video


def test_a_whole_edit_runs_one_lossy_video_encode(tmp_path):
    shorts = tmp_path / "youtube" / "shorts"
    put_clips(inbox_root(shorts), ["a.mp4", "b.mp4"])
    runner = FakeRunner({"a.mp4": 20.0, "b.mp4": 20.0})
    timer = FakeTimer(said(*sentence(1), 2.0, "um", *sentence(2)), said(*sentence(3)))
    asyncio.run(make_raw_edit(inbox_root(shorts), shorts, timer, runner))
    (render,) = runner.renders()
    assert "-qp" in render and "-crf" not in render
    lossy = [c for c in runner.calls if "libx264" in c and "-crf" in c]
    assert len(lossy) == 1 and lossy[0] is runner.calls[-1]  # the caption burn, last
    (graph,) = runner.graphs
    assert graph.count(ZOOM) == 1  # clip a has two pieces: the second is the zoom cut
