"""The scenes and the corner host of a long video (#1114): motion windows, held frames, safe data, no outside
requests, the host's levels. No browser: the real renderer's drawing is replaced, its plan and encoding are tested."""

import re
import wave
from pathlib import Path

import numpy as np
import pytest

from arvex.youtube import host, scenes
from arvex.youtube.longvoice import ChapterTime
from arvex.youtube.scenes import (
    EdgeRenderer,
    SceneError,
    allowed_url,
    frame_durations,
    frame_times,
    plan_windows,
    scene_data,
)

from .long_helpers import FakeRunner, make_script

TEMPLATES = sorted((Path(scenes.__file__).parents[2] / "web" / "youtube" / "scenes").glob("*.html"))


# --- motion windows and held frames ---

def test_a_scene_moves_only_at_the_start_the_reveals_and_the_end():
    assert plan_windows(30.0, (3.0, 8.0)) == [(0, 1500), (3000, 3600), (8000, 8600), (29600, 30000)]


def test_touching_windows_merge_and_nothing_runs_past_the_end():
    assert plan_windows(10.0, (1.0,)) == [(0, 1600), (9600, 10000)]  # the reveal starts inside the entrance
    assert plan_windows(2.0, (1.9,))[-1][1] == 2000


def test_the_first_window_always_starts_at_zero_so_the_first_frame_exists():
    assert plan_windows(20.0)[0][0] == 0


def test_frames_are_taken_only_inside_windows_and_none_at_the_very_end():
    windows = plan_windows(30.0, (3.0,))
    times = frame_times(windows, 30.0)
    assert times == sorted(times) and times[0] == 0.0 and max(times) < 30000
    assert not any(1600 < t < 2999 for t in times)  # held, not captured
    assert 50 < len(times) < 120  # about a hundred screenshots, not 900


def test_an_8_minute_video_needs_about_a_thousand_screenshots_not_14400():
    total = 0
    for _ in range(12):
        total += len(frame_times(plan_windows(40.0, (3.0, 6.0)), 40.0))
    assert total < 1500


def test_durations_hold_each_frame_until_the_next_and_add_up_to_the_scene():
    times = frame_times(plan_windows(30.0, (3.0,)), 30.0)
    durations = frame_durations(times, 30.0)
    assert sum(durations) == pytest.approx(30.0)
    held = max(durations)
    assert held > 1.0  # the quiet part between the entrance and the reveal
    assert all(d > 0 for d in durations)


# --- data and the browser sandbox ---

def chapter_time(kind="tool", n=1, seconds=30.0, reveals=()):
    return ChapterTime(n, kind, "t", 0.0, seconds, tuple(reveals))


def test_scene_data_keeps_only_the_known_fields_as_plain_text():
    script = make_script(tools=2)
    script["chapters"][1]["data"]["name"] = '<img src=x onerror="alert(1)">'
    script["chapters"][1]["data"]["extra"] = "<script>bad()</script>"
    script["chapters"][1]["say"] = "never sent to the scene"
    data = scene_data(script, chapter_time("tool", 1))
    assert data["name"] == '<img src=x onerror="alert(1)">'  # a plain string: the template sets textContent
    assert "extra" not in data and "say" not in data and "facts" not in data
    assert data["position"] == {"chapter": 2, "chapters": 4, "tool": 1, "tools": 2, "n": 1}
    assert data["timing"] == {"reveals": [], "exitAt": 29600, "seconds": 30.0}


def test_steps_and_outro_carry_their_lists_and_reveals_in_milliseconds():
    script = make_script(tools=1)
    script["chapters"][1] = {"kind": "steps", "title": "How", "say": "x", "facts": [],
                             "data": {"heading": "H", "steps": ["one", "two"]}}
    data = scene_data(script, chapter_time("steps", 1, reveals=(2.5, 4.0)))
    assert data["steps"] == ["one", "two"] and data["timing"]["reveals"] == [2500, 4000]
    outro = scene_data(script, chapter_time("outro", 2))
    assert outro["recap"] == ["Alpha"] and outro["line"].startswith("Which one")


def test_only_the_template_file_and_data_urls_may_be_requested():
    own = "file:///repo/web/youtube/scenes/tool.html"
    assert allowed_url(own, own) and allowed_url("data:image/png;base64,AAAA", own)
    for url in ("https://evil.example.com/x.js", "http://127.0.0.1:8765/api", "file:///etc/passwd",
                "file:///repo/web/youtube/scenes/steps.html", "ws://127.0.0.1/ws", "ftp://x/y"):
        assert not allowed_url(url, own)


def test_an_unknown_scene_kind_is_refused():
    with pytest.raises(SceneError):
        scenes.template_path("../../etc/passwd")


def test_the_four_templates_exist_and_share_one_token_block():
    assert [t.stem for t in TEMPLATES] == ["outro", "steps", "title", "tool"]
    blocks = {re.search(r":root\{.*?\n\}", t.read_text(encoding="utf-8"), re.S).group(0) for t in TEMPLATES}
    assert len(blocks) == 1
    assert "--v-host-x:1480px" in blocks.pop()


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.stem)
def test_templates_set_text_with_textcontent_only_and_load_nothing(template):
    text = template.read_text(encoding="utf-8")
    assert "textContent" in text
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                   "fetch(", "XMLHttpRequest", "WebSocket", "import(", "setTimeout", "setInterval",
                   "requestAnimationFrame", ".src", ".href", "setAttribute"):
        assert banned not in text, banned
    assert "<link" not in text and "<img" not in text and "@import" not in text and "url(" not in text
    assert 'content="default-src \'none\'' in text and "window.arvexSeek" in text and "window.fill" in text
    assert "<script src" not in text


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.stem)
def test_templates_keep_no_continuous_motion(template):
    text = template.read_text(encoding="utf-8")
    assert "infinite" not in text and "@keyframes" not in text and "animation:" not in text


# --- the renderer: drawing is replaced, planning and encoding are real ---

async def test_the_renderer_encodes_held_frames_and_cleans_up(tmp_path, monkeypatch):
    runner = FakeRunner()
    renderer = EdgeRenderer(runner)
    drawn = {}

    async def fake_shoot(self, template_url, data, times, frames):
        drawn.update(url=template_url, data=data, count=len(times))
        for n in range(len(times)):
            (frames / f"frame-{n:05d}.jpg").write_bytes(b"jpg")

    monkeypatch.setattr(EdgeRenderer, "_shoot", fake_shoot)
    out = tmp_path / "scene-00.mp4"
    windows = plan_windows(20.0, ())
    await renderer.render("title", {"title": "Hi"}, windows, 20.0, out)
    assert out.is_file() and not list(tmp_path.glob(".*-frames"))
    assert drawn["url"].startswith("file://") and drawn["url"].endswith("/title.html") and drawn["count"] > 40
    (args,) = runner.calls
    assert "fps=30" in args[args.index("-vf") + 1] and "scale=1920:1080" in args[args.index("-vf") + 1]
    assert "-an" in args and "libx264" in args


async def test_a_failing_shoot_leaves_no_clip_and_no_frames(tmp_path, monkeypatch):
    async def broken(self, *args):
        raise SceneError("the browser couldn't draw a scene")

    monkeypatch.setattr(EdgeRenderer, "_shoot", broken)
    out = tmp_path / "scene-00.mp4"
    with pytest.raises(SceneError):
        await EdgeRenderer(FakeRunner()).render("tool", {}, plan_windows(20.0), 20.0, out)
    assert not out.exists() and not list(tmp_path.glob(".*-frames"))


async def test_a_scene_that_takes_too_long_is_a_plain_error(tmp_path, monkeypatch):
    import asyncio

    async def hang(self, *args):
        await asyncio.sleep(30)

    monkeypatch.setattr(EdgeRenderer, "_shoot", hang)
    monkeypatch.setattr(scenes, "RENDER_TIMEOUT", 0.05)
    with pytest.raises(SceneError) as raised:
        await EdgeRenderer(FakeRunner()).render("tool", {}, plan_windows(20.0), 20.0, tmp_path / "s.mp4")
    assert "too long" in str(raised.value)


def test_without_the_browser_pieces_the_reason_is_a_short_line(monkeypatch):
    monkeypatch.setattr(scenes, "_browser_exe", lambda: None)
    assert scenes.missing_reason() in {"Playwright isn't installed", "Edge isn't installed"}


def test_lowering_priority_touches_only_the_new_children_and_survives_errors():
    class Error(Exception):
        pass

    class Child:
        def __init__(self, pid, fail=False):
            self.pid, self.fail, self.set = pid, fail, None

        def nice(self, value):
            if self.fail:
                raise Error("denied")
            self.set = value

    face = Child(100)  # the face window, there before the browser started
    kids = [face]
    ps_error = Error

    class Psutil:
        Error = ps_error

        class Process:
            def children(self, recursive):
                assert recursive
                return kids

    before = scenes.child_pids(Psutil)
    assert before == frozenset({100})
    kids += [Child(201), Child(202, fail=True), Child(203)]  # the browser's processes
    assert scenes.lower_priority(Psutil, before) == 2
    assert face.set is None  # the face keeps its priority
    assert kids[1].set == scenes.BELOW_NORMAL_PRIORITY_CLASS and kids[2].set is None and kids[3].set is not None
    assert scenes.lower_priority(Psutil) == 3  # with no snapshot every child is lowered, as before


def test_priority_helpers_return_nothing_when_psutil_cannot_list_the_children():
    class Gone(Exception):
        pass

    class Psutil:
        Error = Gone

        class Process:
            def children(self, recursive):
                raise Gone("gone")

    assert scenes.child_pids(Psutil) == frozenset() and scenes.lower_priority(Psutil) == 0


# --- the corner host ---

def write_wav(path, samples, rate=16000):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def test_the_envelope_follows_the_voice_and_silence_is_level_zero():
    rate = 16000
    loud = np.sin(np.linspace(0, 2000 * np.pi, rate * 2)) * 0.6
    samples = np.concatenate([loud, np.zeros(rate * 2), loud])
    env = host.envelope(samples, rate, 6.0)
    assert len(env) == 180 and env[:50].mean() > 0.8 and env[70:110].max() == 0.0
    levels = host.levels_of(env)
    assert max(levels[:60]) == 3 and levels[100] == 0


def test_silence_alone_has_no_levels_above_zero():
    env = host.envelope(np.zeros(16000 * 2), 16000, 2.0)
    assert set(host.levels_of(env)) == {0}


def test_a_value_hovering_at_a_level_edge_does_not_flicker():
    env = np.array([0.5, 0.52, 0.48, 0.51, 0.49] * 12)
    changes = sum(1 for a, b in zip(host.levels_of(env), host.levels_of(env)[1:], strict=False) if a != b)
    assert changes <= 1


def test_the_release_is_slower_than_the_attack():
    env = np.array([1.0] * 5 + [0.0] * 25)
    levels = host.levels_of(env)
    assert levels[0] == 3 and levels[5] >= 2 and levels[-1] == 0  # it lets go over several frames, not at once


def test_runs_merge_equal_neighbours():
    assert host.runs([0, 0, 1, 1, 1, 0]) == [(0, 2), (1, 3), (0, 1)]


def test_the_badge_is_drawn_without_a_picture_and_levels_share_one_size(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    paths = host.draw_levels(tmp_path / "missing.png", tmp_path / "host")
    sizes = {Image.open(p).size for p in paths}
    assert len(paths) == 4 and len(sizes) == 1
    width, height = sizes.pop()
    assert width <= 400 and height <= 400  # about 18% of 1920 plus the glow
    badge = Image.open(paths[0])
    assert badge.mode == "RGBA" and badge.getpixel((width - 21 - 140, height - 21 - 140))[3] == 255  # the disc
    assert badge.getpixel((2, 2))[3] == 0  # transparent around it


def test_a_picture_of_nova_is_scaled_to_the_host_width_and_anchored_bottom_right(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    picture = tmp_path / "host.png"
    Image.new("RGBA", (1000, 1500), (200, 50, 50, 255)).save(picture)
    paths = host.draw_levels(picture, tmp_path / "host")
    big = Image.open(paths[3])
    # at the largest scale the picture touches the glow padding at the right and the bottom
    assert big.getpixel((big.width - host.GLOW_PAD - 3, big.height - host.GLOW_PAD - 3))[3] == 255
    # a bigger level grows up and to the left, never past the bottom-right corner
    small = Image.open(paths[0])
    assert small.getpixel((small.width - host.GLOW_PAD - 3, small.height - host.GLOW_PAD - 3))[3] == 255
    assert small.getpixel((small.width - 2, small.height - 2))[3] == 0


def test_a_broken_picture_falls_back_to_the_badge(tmp_path):
    pytest.importorskip("PIL.Image")
    bad = tmp_path / "host.png"
    bad.write_bytes(b"not a png")
    paths = host.draw_levels(bad, tmp_path / "host")
    assert len(paths) == 4


def test_the_overlay_list_covers_the_whole_voice(tmp_path):
    pytest.importorskip("PIL.Image")
    voice = tmp_path / "voice.wav"
    write_wav(voice, np.sin(np.linspace(0, 4000 * np.pi, 16000 * 4)) * 0.5)
    listing = host.write_overlay(voice, None, tmp_path, 4.0)
    lines = listing.read_text().splitlines()
    total = sum(float(line.split()[1]) for line in lines if line.startswith("duration"))
    assert total == pytest.approx(4.0, abs=0.05)
    assert lines[0].startswith("file 'level-") and lines[-1].startswith("file 'level-")


def test_an_unreadable_voice_is_a_value_error(tmp_path):
    bad = tmp_path / "voice.wav"
    bad.write_bytes(b"nope")
    with pytest.raises(ValueError):
        host.write_overlay(bad, None, tmp_path, 4.0)
