"""#1956: the follower's joined show and face cue don't depend on the PC's own `ARVEX_*` settings. The follower is
built the way ARVEX builds it (`build_screens` reading the environment) with DILSHAN-style dummy settings; only the
screens' fakes are swapped in. No window, socket or desk, and no real show key."""

import os

import pytest

from arvex.skills import _show_roles, _show_screens
from arvex.skills._show_roles import build_screens
from arvex.skills._show_screens import SandScreens

from .show_link_helpers import FOLLOWER_IP, LEADER_IP, PORT, follower_idle, wait_for
from .test_sand_route import DILSHAN
from .test_show_follow import Cues, hello, play
from .test_show_screens import Spawner

DILSHAN_ENV = {"ARVEX_SHOW_ROLE": "follower", "ARVEX_SHOW_HOST": "dilshan", "ARVEX_SHOW_BIND": FOLLOWER_IP,
               "ARVEX_SHOW_PEER": LEADER_IP, "ARVEX_SHOW_PORT": str(PORT), "ARVEX_SHOW_KEY": "d" * 40,
               "ARVEX_SCENES": "1", "ARVEX_SHOW_DESK": "1", "ARVEX_DESK_URL": "http://127.0.0.1:9"}  # all dummies


@pytest.fixture(autouse=True)
def _dilshan_settings(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)
    for key in [k for k in os.environ if k.startswith("ARVEX_")]:
        monkeypatch.delenv(key)
    for key, value in DILSHAN_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def spawn(monkeypatch):
    spawn = Spawner()
    monkeypatch.setattr(_show_roles, "SandScreens", lambda host, web=None: SandScreens(
        host=host, spawn=spawn, monitors=lambda: DILSHAN, windows=True, clock=lambda: 1000.0))
    return spawn


async def test_a_follower_set_up_from_dilshans_settings_still_times_the_face(spawn):
    cues = Cues()
    _, role = build_screens(os.environ, os.environ["ARVEX_SHOW_HOST"], lambda: True, cues)
    assert role is not None and not role.link.listening  # a follower, its link still shut
    f = role.follower
    msg, _ = hello(f)
    play(f, msg)
    await wait_for(lambda: cues.seconds)
    await follower_idle()
    assert len(spawn.argvs) == 1 and spawn.argvs[0][-1] == "--joined" and "dilshan" in spawn.argvs[0]
    assert cues.seconds == [pytest.approx(0.5 + 9.8)]  # as with no settings at all
    await f.close()
    assert spawn.procs[0].returncode is not None
