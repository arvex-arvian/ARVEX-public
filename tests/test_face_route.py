"""One face only, on TOP, while the joined wake show is on (#1961): the route's face screen beats
ARVEX_FACE_SCREEN, the laptop without it opens no face window, a missing route screen falls back with one log
line, and with the show off nothing changes. Fake monitors laid out like both laptops; no window opens."""

import json
import logging
import os
from types import SimpleNamespace

import pytest

from arvex.config import Settings
from arvex.monitors import Monitor
from arvex.skills import SkillContext
from arvex.skills._sand_route import ROUTE_FILE
from arvex.skills.face_screen import SAID_ROUTE_FACE, FaceScreenSkill
from arvex.startup import faces
from arvex.startup.face_route import NO_FACE, route_face_screen, solo_face_screen
from arvex.startup.face_wait_start import place_face

from .show_link_helpers import FOLLOWER_IP, LEADER_IP

# The route's screens (config/room-show/screens.json), numbered as Windows might.
PRIVATE = [Monitor(1, 0, 0, 1920, 1080, primary=True), Monitor(2, -1080, -1480, 1080, 2560)]  # LAP, LEN
DILSHAN = [Monitor(1, 0, 0, 1920, 1200, primary=True), Monitor(2, 1907, -1707, 3440, 1440),  # DLAP, TOP
           Monitor(3, 1920, -267, 3440, 1440), Monitor(4, -13, -1080, 1920, 1080)]  # BOT, ACER


@pytest.fixture
def show(monkeypatch, tmp_path):
    """The joined show set up and switched on, as on the PCs, with the old ARVEX_FACE_SCREEN=3 (BOT) left over."""
    monkeypatch.setattr("arvex.skills._show_saved.SETTINGS_FILE", tmp_path / "room_show.json")
    for name, value in {"ARVEX_SHOW_BIND": FOLLOWER_IP, "ARVEX_SHOW_PEER": LEADER_IP, "ARVEX_SHOW_KEY": "q" * 40,
                        "ARVEX_SCENES": "1", "ARVEX_FACE_SCREEN": "3", "ARVEX_DB_PATH": str(tmp_path / "arvex.db")
                        }.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def build(monkeypatch, tmp_path, role, host, monitors):
    monkeypatch.setenv("ARVEX_SHOW_ROLE", role)
    monkeypatch.setenv("ARVEX_SHOW_HOST", host)
    monkeypatch.setattr(faces, "list_monitors", lambda: monitors)
    return faces.build_screens(Settings.from_env(tmp_path / "missing.env"))


def opened_faces(monkeypatch, screens, tmp_path):
    opened, sides = [], []
    monkeypatch.setattr(faces, "open_face", lambda url, fullscreen, position: opened.append(position))
    screens.open_window = lambda url, monitor, profile: sides.append(monitor.number)
    screens.close_all = screens.after_open = None  # no real window is closed or touched
    faces.open_face_on_screens(Settings.from_env(tmp_path / "missing.env"), screens, True)
    return opened, sides


def test_the_follower_opens_the_face_on_top_even_with_face_screen_3(show, tmp_path):
    screens = build(show, tmp_path, "follower", "dilshan", DILSHAN)
    assert screens.plan.face.number == 2 and screens.route_face == "2"  # TOP, not BOT
    opened, sides = opened_faces(show, screens, tmp_path)
    assert len(opened) == 1 and sorted(sides) == [1, 3, 4]


def test_the_route_beats_a_spoken_face_screen_too(show, tmp_path):
    (tmp_path / "screens.json").write_text(json.dumps({"face": 3}), encoding="utf-8")  # "move to screen 3"
    assert build(show, tmp_path, "follower", "dilshan", DILSHAN).plan.face.number == 2


def test_the_leader_opens_no_face_window_only_its_side_screens(show, tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex")
    screens = build(show, tmp_path, "leader", "private", PRIVATE)
    assert screens.plan.face is None and screens.route_face == NO_FACE
    assert sorted(m.number for m in screens.plan.black) == [1, 2]
    opened, sides = opened_faces(show, screens, tmp_path)
    assert opened == [] and sorted(sides) == [1, 2]
    assert "DILSHAN's TOP screen" in caplog.text


@pytest.mark.parametrize("role", ["leader", "follower"])
def test_started_before_the_other_laptop_it_opens_no_face_and_waits(show, tmp_path, caplog, role):
    # #1996: PRIVATE started before DILSHAN got no answer to its one start-up check, played solo and kept its own
    # face all run. Now it starts with background screens only; face_wait.py opens LAP later if DILSHAN never answers.
    caplog.set_level(logging.INFO, "arvex")
    screens = build(show, tmp_path, role, "private", PRIVATE)
    assert screens.plan.face is None and screens.route_face == NO_FACE
    assert screens.solo_face == "1"  # LAP, the route's solo face
    assert "while it waits for DILSHAN's ARVEX" in caplog.text and "didn't answer" not in caplog.text
    opened, sides = opened_faces(show, screens, tmp_path)
    assert opened == [] and sorted(sides) == [1, 2]


def test_a_solo_face_on_the_other_laptop_gives_this_pc_none_and_says_why(tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex")
    route = json.loads(ROUTE_FILE.read_text(encoding="utf-8"))
    route["shows"]["wake"]["solo_face"] = "TOP"  # on DILSHAN, so PRIVATE has no solo face of its own
    (tmp_path / "route.json").write_text(json.dumps(route), encoding="utf-8")
    assert solo_face_screen({"ARVEX_SHOW_HOST": "private"}, PRIVATE, tmp_path / "route.json") is None
    assert "the solo face TOP isn't on this PC" in caplog.text


def test_without_a_solo_face_here_a_late_solo_face_opens_on_face_screen(show, tmp_path):
    show.setattr(faces, "solo_face_screen", lambda env, monitors: None)
    screens = build(show, tmp_path, "leader", "private", PRIVATE)
    assert screens.route_face == NO_FACE and screens.solo_face == "3"  # ARVEX_FACE_SCREEN, as before #1961


def test_a_missing_route_face_screen_falls_back_with_one_log_line(show, tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex")
    no_top = [m for m in DILSHAN if m.number != 2]
    screens = build(show, tmp_path, "follower", "dilshan", no_top)
    assert screens.plan.face.number == 3 and screens.route_face == ""  # ARVEX_FACE_SCREEN, as before
    want = "Wake show: the route's face screen TOP isn't plugged in, so the face opens on ARVEX_FACE_SCREEN as before"
    assert [r.message for r in caplog.records].count(want) == 1


def test_no_usable_route_falls_back_and_says_why(show, tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex")
    show.setenv("ARVEX_SHOW_ROLE", "follower")
    assert route_face_screen(dict(os.environ), DILSHAN, route_file=tmp_path / "none.json") is None
    assert "no usable route, so the face opens on ARVEX_FACE_SCREEN" in caplog.text


def test_an_unknown_host_falls_back_and_says_why(show, tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex")
    unknown = [Monitor(1, 0, 0, 800, 600, primary=True)]
    assert build(show, tmp_path, "follower", "", unknown).route_face == ""
    assert "can't tell which laptop this is" in caplog.text


@pytest.mark.parametrize("off", [{"ARVEX_SCENES": "0"}, {"ARVEX_SHOW_ROLE": ""}, {"ARVEX_SHOW_KEY": "short"}])
def test_with_the_show_off_or_solo_nothing_changes(show, tmp_path, off):
    for name, value in off.items():
        show.setenv(name, value)
    role = off.get("ARVEX_SHOW_ROLE", "follower")
    show.setenv("ARVEX_SHOW_ROLE", role)
    show.setattr(faces, "list_monitors", lambda: DILSHAN)
    screens = faces.build_screens(Settings.from_env(tmp_path / "missing.env"))
    assert screens.plan.face.number == 3 and screens.route_face == ""


async def test_asking_to_move_the_face_says_the_route_decides(show, tmp_path):
    screens = build(show, tmp_path, "follower", "dilshan", DILSHAN)
    moved = []
    assistant = SimpleNamespace(screens=screens, close_windows=lambda: moved.append("close"),
                                open_windows=lambda: moved.append("open"))
    skill, ctx = FaceScreenSkill(read_monitors=lambda: DILSHAN), SkillContext(assistant=assistant)
    request = skill.match("ARVEX, put your face on screen 3")
    assert await skill.run(ctx, request) == SAID_ROUTE_FACE
    assert moved == [] and screens.plan.face.number == 2 and not (tmp_path / "screens.json").exists()


async def test_with_the_show_off_the_face_still_moves_by_voice(show, tmp_path):
    show.setenv("ARVEX_SCENES", "0")
    screens = build(show, tmp_path, "follower", "dilshan", DILSHAN)
    skill = FaceScreenSkill(read_monitors=lambda: DILSHAN)
    ctx = SkillContext(assistant=SimpleNamespace(screens=screens))
    assert await skill.run(ctx, ("move", 2)) == "Saved. I'll open on screen 2 next time."


async def test_after_wake_show_off_the_leader_gets_its_face_back_by_voice(show, tmp_path, monkeypatch):
    screens = build(show, tmp_path, "leader", "private", PRIVATE)
    (tmp_path / "room_show.json").write_text(json.dumps({"v": 1, "scenes": False}), encoding="utf-8")  # said off
    skill = FaceScreenSkill(read_monitors=lambda: PRIVATE)
    ctx = SkillContext(assistant=SimpleNamespace(screens=screens))
    assert await skill.run(ctx, ("move", 1)) == "Saved. I'll open on screen 1 next time."
    assert screens.route_face == "" and screens.plan.face.number == 1
    opened, _ = opened_faces(monkeypatch, screens, tmp_path)
    assert len(opened) == 1  # the next open (waking) brings the face back on this laptop


def test_wake_show_off_said_by_voice_beats_arvex_scenes(show, tmp_path):
    (tmp_path / "room_show.json").write_text(json.dumps({"v": 1, "scenes": False}), encoding="utf-8")
    assert build(show, tmp_path, "follower", "dilshan", DILSHAN).plan.face.number == 3


def test_the_joined_show_uses_all_screens_even_after_single_screen_was_said(show, tmp_path):
    # Dilshan, #1976: every screen shows ARVEX during the show, so a saved "single screen" gives way to all
    (tmp_path / "screens.json").write_text('{"screens": "single"}', encoding="utf-8")
    assert build(show, tmp_path, "follower", "dilshan", DILSHAN).mode == "all"


def test_the_face_of_the_joined_show_waits_for_its_sand(show, tmp_path, monkeypatch):
    urls = []
    screens = build(show, tmp_path, "leader", "dilshan", DILSHAN)
    monkeypatch.setattr(faces, "open_face", lambda url, fullscreen, position: urls.append(url))
    monkeypatch.setattr(screens, "start", lambda: 123)
    faces.open_face_on_screens(Settings.from_env(tmp_path / "missing.env"), screens, True)
    assert "wait=1" in urls[0] and "at=" not in urls[0]


async def test_the_solo_face_opened_later_doesn_t_wait_for_sand_that_never_comes(show, tmp_path, monkeypatch):
    urls, screens = [], build(show, tmp_path, "follower", "private", PRIVATE)
    monkeypatch.setattr(faces, "open_face", lambda url, fullscreen, position: urls.append(url))
    screens.open_window = lambda url, monitor, profile: urls.append(url)
    screens.close_all = screens.after_open = None

    def reopen(wait_sand=None):  # as serving.py sets assistant.open_windows
        faces.open_face_on_screens(Settings.from_env(tmp_path / "missing.env"), screens, True, wait_sand=wait_sand)

    assert await place_face(SimpleNamespace(screens=screens, close_windows=lambda: None, open_windows=reopen), True, 0)
    assert any("static/screen.html" not in url for url in urls) and not any("wait=1" in url for url in urls)
