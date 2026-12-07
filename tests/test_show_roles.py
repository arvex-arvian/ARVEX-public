"""Which part this PC plays in the room show (#1719 part C2): the role from the settings, no socket when they're
incomplete, the follower listening only while the show is on, and the joined timeline both laptops share."""

import logging
import socket

import pytest

from arvex.skills import SkillContext, _show_roles, _show_screens, _show_udp
from arvex.skills._sand_draw import SandArt
from arvex.skills._sand_route import load_route, show_model
from arvex.skills._show_joined import JoinedScreens
from arvex.skills._show_roles import build_screens
from arvex.skills._show_screens import NO_LINK, SandScreens
from arvex.skills.room_show import RoomShowSkill

from .show_link_helpers import FOLLOWER_IP, LEADER_IP, PORT, FakeNet, wait_for

ENV = {"ARVEX_SHOW_BIND": FOLLOWER_IP, "ARVEX_SHOW_PEER": LEADER_IP, "ARVEX_SHOW_KEY": "q" * 40}


@pytest.fixture(autouse=True)
def _tkinter_found(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)
    real = _show_roles.BlackScreens
    monkeypatch.setattr(_show_roles, "BlackScreens", lambda: real(windows=False))  # no real black-screen helper
    windows = _show_screens._why_not
    monkeypatch.setattr(_show_screens, "_why_not", lambda cfg, _win: windows(cfg, True))  # available, as on the PCs


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(_show_udp, "udp_endpoint", fake.endpoint)
    return fake


def no_socket(*a, **kw):
    pytest.fail("no socket when the link settings are incomplete")


@pytest.mark.parametrize("env", [{}, {"ARVEX_SHOW_ROLE": "leader"}, {**ENV, "ARVEX_SHOW_ROLE": "follower",
                                                                    "ARVEX_SHOW_BIND": "0.0.0.0"},
                                 {**ENV, "ARVEX_SHOW_ROLE": "leader", "ARVEX_SHOW_KEY": "short"}])
async def test_blank_or_incomplete_settings_play_solo_with_no_socket(env, monkeypatch, caplog):
    monkeypatch.setattr(socket, "socket", no_socket)
    screens, role = build_screens(env, "", lambda: True, None)
    assert type(screens) is SandScreens and role is None
    assert await screens.peer_check() == NO_LINK
    if env:
        assert "ARVEX_SHOW_" in caplog.text and "q" * 40 not in caplog.text


def test_the_roles():
    screens, role = build_screens({**ENV, "ARVEX_SHOW_ROLE": "leader"}, "", lambda: True, None)
    assert isinstance(screens, JoinedScreens) and role is None
    screens, role = build_screens({**ENV, "ARVEX_SHOW_ROLE": "follower"}, "", lambda: True, None)
    assert type(screens) is SandScreens and role is not None and role.follower.screens is screens


def test_a_follower_that_cant_draw_does_not_follow(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: False)
    assert build_screens({**ENV, "ARVEX_SHOW_ROLE": "follower"}, "", lambda: True, None)[1] is None


async def test_the_follower_listens_only_while_the_wake_show_is_on(net, monkeypatch, tmp_path):
    for key, value in {**ENV, "ARVEX_SHOW_ROLE": "follower"}.items():
        monkeypatch.setenv(key, value)
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    skill.setup(SkillContext())
    assert skill.show.follows and skill.role._switching is None  # setup started no switch that could bind later
    assert net.bound == {}  # off by default: no socket
    await skill.run(SkillContext(), ("scenes", True))
    assert list(net.bound) == [(FOLLOWER_IP, PORT)]
    await skill.run(SkillContext(), ("scenes", False))
    assert net.bound == {}
    await skill.close()


async def test_a_follower_set_up_with_the_show_on_listens_at_once(net, monkeypatch, tmp_path):
    for key, value in {**ENV, "ARVEX_SHOW_ROLE": "follower", "ARVEX_SCENES": "true"}.items():
        monkeypatch.setenv(key, value)
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    skill.setup(SkillContext())
    await wait_for(lambda: list(net.bound) == [(FOLLOWER_IP, PORT)])
    await skill.close()
    assert net.bound == {}


def test_a_leader_set_up_opens_no_socket(net, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    for key, value in {**ENV, "ARVEX_SHOW_ROLE": "leader", "ARVEX_SCENES": "true"}.items():
        monkeypatch.setenv(key, value)
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    skill.setup(SkillContext())
    assert not skill.show.follows and net.binds == [] and "leading the show" in caplog.text


def segs(model):
    return {s["screen"]: round(s["t0"], 3) for s in model.segs}


def test_joined_wake_runs_the_whole_route_and_the_face_forms_only_on_top():
    cfg = load_route()
    private, dilshan = show_model(cfg, "wake", {"LAP", "LEN"}, True), show_model(cfg, "wake", {"BOT", "TOP"}, True)
    assert segs(private) == segs(dilshan) and segs(dilshan)["BOT"] == 3.1  # after LAP and LEN, not at 0
    assert private.face == dilshan.face == "TOP" and dilshan.face_at == pytest.approx(9.8)
    assert SandArt(private, {"LAP": (1920, 1080), "LEN": (1080, 2560)}).face_pts == []  # no face on LAP
    assert show_model(cfg, "wake", {"BOT", "TOP"}, False).segs[0]["t0"] == 0.0  # solo is unchanged (C1)


def test_joined_sleep_has_one_timeline_ending_on_lap():
    cfg = load_route()
    private, dilshan = show_model(cfg, "sleep", {"LAP", "LEN"}, True), show_model(cfg, "sleep", {"BOT", "TOP"}, True)
    assert segs(private) == segs(dilshan)
    assert segs(private)["LEN"] == pytest.approx(1.4 + (2.2 + 1.7 + 1.1 + 1.7) / 1.9, abs=0.01)
    assert private.segs[-1]["screen"] == "LAP"
