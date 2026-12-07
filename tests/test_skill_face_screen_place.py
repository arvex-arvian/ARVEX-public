"""Move the face by place ("the top screen") or nickname ("the laptop"); which screen says both (#1964)."""

from types import SimpleNamespace

import pytest

from arvex import commands
from arvex.monitors import Monitor
from arvex.screens import Screens, load_saved_face, plan_screens
from arvex.skills import SkillContext, discover
from arvex.skills.face_screen import FaceScreenSkill

from .test_skill_face_screen import DILSHAN

# Dilshan's desk: 1 on the left, 2 (top) above 3 (bottom), 4 the laptop.
DESK_NAMES = "4:laptop,5:tv"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0)


def make_desk(tmp_path, face="3", names=DESK_NAMES, layout=None, mode="all"):
    """The skill set up as at start-up on Dilshan's desk; `opened` lists each screen a side window opens on."""
    monitors = layout or DILSHAN
    opened: list[int] = []

    def open_window(url, monitor, profile):
        opened.append(monitor.number)
        return SimpleNamespace(terminate=lambda: None, poll=lambda: None)

    screens = Screens("http://127.0.0.1:8765", plan_screens(monitors, face), open_window, mode,
                      saved_path=tmp_path / "screens.json")
    calls = []

    def reopen():
        calls.append(("open", screens.plan.face.number))
        screens.start()

    def close():
        calls.append("close")
        screens.close()

    assistant = SimpleNamespace(screens=screens, close_windows=close, open_windows=reopen)
    skill = FaceScreenSkill(read_monitors=lambda: list(monitors))
    ctx = SkillContext(settings=SimpleNamespace(monitor_names=names, db_path=tmp_path / "arvex.db",
                                                screen_numbers=""), assistant=assistant)
    assert skill.setup(ctx)
    return skill, ctx, screens, calls, opened


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, move your face to the top screen.", ("place", "top")), ("face on the bottom screen", ("place", "bottom")),
    ("put your face on the left screen", ("place", "left")), ("go to the laptop screen", ("place", "laptop")),
    ("go to the laptop", ("place", "laptop")), ("move your face to the top middle monitor", ("place", "top middle")),
    ("switch to my laptop display", ("place", "laptop")), ("move to screen 3", ("move", 3)),
    ("which screen is your face on?", "which"), ("go to the TV screen", "tv"), ("move to the TV", "tv"),
])
def test_place_and_nickname_matches(tmp_path, text, wanted):
    skill, *_ = make_desk(tmp_path)
    assert skill.match(text) == wanted


@pytest.mark.parametrize("text", [
    "go to the top", "move to the left", "go to the kitchen screen", "move the file to the top screen",
    "go to the big screen", "put the face on the top left middle screen", "face on screen ten", "go to the tv show",
])
def test_place_does_not_match(tmp_path, text):
    skill, *_ = make_desk(tmp_path)
    assert skill.match(text) is None


def test_a_bare_nickname_is_only_ours_when_it_is_configured():
    assert FaceScreenSkill().match("go to the laptop") is None
    assert FaceScreenSkill().match("go to the laptop screen") is None  # not a place either


@pytest.mark.parametrize("text", ["move your face to the top screen", "face on the bottom screen",
                                  "put your face on the left screen", "go to the laptop screen"])
def test_place_phrases_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


@pytest.mark.parametrize("text", ["move your face to the top screen", "face on the bottom screen",
                                  "put your face on the left screen", "go to the laptop screen",
                                  "move to the top screen", "switch to the left screen"])
def test_place_phrases_not_taken_by_skills_asked_first(text):
    for cls in discover():
        skill = cls()
        if (skill.order, skill.name) < (FaceScreenSkill.order, FaceScreenSkill.name):
            assert not skill.match(text), skill.name


@pytest.mark.parametrize("word, number", [("top", 2), ("bottom", 3), ("left", 1), ("laptop", 4)])
async def test_each_screen_takes_the_face_by_place_and_by_number(tmp_path, word, number):
    start = "4" if number != 4 else "1"
    skill, ctx, screens, calls, _ = make_desk(tmp_path, face=start)
    said = await skill.run(ctx, skill.match(f"move your face to the {word} screen"))
    assert said == f"Moving to the {word} screen."
    await skill.moved()
    assert calls == ["close", ("open", number)] and screens.plan.face.number == number
    assert load_saved_face(tmp_path / "screens.json") == number
    assert (await skill.run(ctx, "which")).startswith(f"I'm on screen {number}, the ")

    (tmp_path / "n").mkdir()
    skill, ctx, screens, _, _ = make_desk(tmp_path / "n", face=start)
    assert await skill.run(ctx, skill.match(f"move to screen {number}")) == f"Moving to screen {number}."
    await skill.moved()
    assert screens.plan.face.number == number


@pytest.mark.parametrize("face, said", [
    ("1", "I'm on screen 1, the left one."), ("2", "I'm on screen 2, the top middle one."),
    ("3", "I'm on screen 3, the bottom middle one."), ("4", "I'm on screen 4, the laptop screen."),
])
async def test_which_screen_says_the_number_and_the_place_or_nickname(tmp_path, face, said):
    skill, ctx, *_ = make_desk(tmp_path, face=face)
    assert await skill.run(ctx, skill.match("which screen is your face on?")) == said


async def test_which_screen_on_the_only_screen(tmp_path):
    skill, ctx, *_ = make_desk(tmp_path, face="1", layout=[Monitor(1, 0, 0, 1920, 1080)])
    assert await skill.run(ctx, "which") == "I'm on screen 1."


async def test_already_on_that_place(tmp_path):
    skill, ctx, _, calls, _ = make_desk(tmp_path, face="2")
    assert await skill.run(ctx, skill.match("move your face to the top screen")) == "I'm already on the top screen."
    assert calls == []


TWO_BY_TWO = [Monitor(1, 0, 0, 1920, 1080), Monitor(2, 1920, 0, 1920, 1080),
              Monitor(3, 0, 1080, 1920, 1080, primary=True), Monitor(4, 1920, 1080, 1920, 1080)]


@pytest.mark.parametrize("layout, text", [
    (TWO_BY_TWO, "move your face to the top screen"),  # two top screens
    (DILSHAN, "move your face to the middle screen"),  # top middle and bottom middle
    (DILSHAN, "move your face to the top right screen"),  # no such screen
])
async def test_a_place_that_fits_several_screens_or_none_moves_nothing(tmp_path, layout, text):
    skill, ctx, screens, calls, _ = make_desk(tmp_path, layout=layout)
    assert await skill.run(ctx, skill.match(text)) == "I see screen 1, screen 2, screen 3 and laptop."
    assert calls == [] and screens.plan.face.number == 3
    assert not (tmp_path / "screens.json").exists()


async def test_the_old_face_screen_gets_a_side_window_in_all_screens_mode(tmp_path):
    skill, ctx, screens, _, opened = make_desk(tmp_path, face="2")
    screens.start()
    assert sorted(opened) == [1, 3, 4]
    opened.clear()
    await skill.run(ctx, skill.match("face on the bottom screen"))
    await skill.moved()
    assert sorted(opened) == [1, 2, 4]  # no screen left empty


async def test_the_spoken_face_beats_the_env_screen_after_a_restart(tmp_path, monkeypatch):
    from arvex.startup import faces

    monkeypatch.setattr(faces, "list_monitors", lambda: list(DILSHAN))
    settings = SimpleNamespace(screen_numbers="", screen_order="", face_screen="3", db_path=tmp_path / "arvex.db",
                               ui_url="http://127.0.0.1:8765", screens="all", console_at_start=False)
    assert faces.build_screens(settings).plan.face.number == 3  # nothing said yet: ARVEX_FACE_SCREEN
    skill, ctx, *_ = make_desk(tmp_path, face="3")
    await skill.run(ctx, skill.match("move your face to the top screen"))
    await skill.moved()
    assert faces.build_screens(settings).plan.face.number == 2  # after a restart
