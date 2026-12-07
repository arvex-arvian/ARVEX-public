"""Move the face to another screen, ask which screen it's on, and remember the choice (#236, #237)."""

import json
from types import SimpleNamespace

import pytest

from arvex import commands
from arvex.monitors import Monitor, nickname_numbers
from arvex.screens import Screens, load_saved_face, load_saved_tv, plan_screens, save_choice
from arvex.skills import SkillContext, discover
from arvex.skills.face_screen import SAID_TV_MISSING, SAID_TV_UNKNOWN, FaceScreenSkill

DILSHAN = [Monitor(1, -1920, 540, 1920, 1080), Monitor(2, 0, 0, 1920, 1080),
           Monitor(3, 0, 1080, 2560, 1440, primary=True), Monitor(4, 2560, 0, 1080, 1920)]


def make(tmp_path, face="2", windows=True):
    screens = Screens("http://127.0.0.1:8765", plan_screens(DILSHAN, face), lambda *a: None,
                      saved_path=tmp_path / "screens.json")
    calls = []
    assistant = SimpleNamespace(screens=screens)
    if windows:
        assistant.close_windows = lambda: calls.append("close")
        assistant.open_windows = lambda: calls.append(("open", screens.plan.face.number))
    return FaceScreenSkill(), SkillContext(assistant=assistant), screens, calls


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0)


def test_discovered():
    assert FaceScreenSkill in discover()


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, move to screen 2.", ("move", 2)), ("move your face to screen four", ("move", 4)),
    ("go to monitor 1", ("move", 1)), ("put your face on display three", ("move", 3)),
    ("Which screen are you on?", "which"), ("which monitor is your face on", "which"),
])
def test_matches(text, wanted):
    assert FaceScreenSkill().match(text) == wanted


@pytest.mark.parametrize("text", ["move the file to screen 2", "open YouTube on screen 2", "use all screens",
                                  "which screen is best for games", "move to screen 10", "what's on screen 3"])
def test_does_not_match(text):
    assert FaceScreenSkill().match(text) is None


@pytest.mark.parametrize("text", ["move to screen 2", "which screen are you on"])
def test_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


async def test_which_screen(tmp_path):
    skill, ctx, _, _ = make(tmp_path)
    assert await skill.run(ctx, "which") == "I'm on screen 2, the top middle one."


async def test_move_reopens_the_face_there_and_remembers_it(tmp_path):
    skill, ctx, screens, calls = make(tmp_path)
    assert await skill.run(ctx, ("move", 4)) == "Moving to screen 4."
    await skill.moved()
    assert calls == ["close", ("open", 4)]
    assert 2 in {m.number for m in screens.plan.black} and screens.plan.face.number == 4
    assert load_saved_face(tmp_path / "screens.json") == 4
    assert await skill.run(ctx, "which") == "I'm on screen 4, the right one."


async def test_already_there_and_missing_screens(tmp_path):
    skill, ctx, _, calls = make(tmp_path)
    assert await skill.run(ctx, ("move", 2)) == "I'm already on screen 2."
    assert await skill.run(ctx, ("move", 7)) == "I only see screens 1 to 4."
    assert calls == []


async def test_without_a_face_window_the_choice_is_saved(tmp_path):
    skill, ctx, _, _ = make(tmp_path, windows=False)
    assert await skill.run(ctx, ("move", 3)) == "Saved. I'll open on screen 3 next time."
    assert load_saved_face(tmp_path / "screens.json") == 3


async def test_a_failing_window_move_still_keeps_the_choice(tmp_path):
    skill, ctx, _, _ = make(tmp_path)

    def broken():
        raise OSError("no browser")

    ctx.assistant.close_windows = broken
    said = await skill.run(ctx, ("move", 1))
    assert said == "I couldn't move my window, but I'll open on screen 1 next time."
    assert load_saved_face(tmp_path / "screens.json") == 1


async def test_no_screens_at_all():
    assert await FaceScreenSkill().run(SkillContext(assistant=SimpleNamespace()), "which") == \
        "I can't see your screens from here."


def test_the_face_choice_and_the_screens_mode_are_kept_together(tmp_path):
    path = tmp_path / "screens.json"
    save_choice(path, mode="single")
    save_choice(path, face=3)
    assert json.loads(path.read_text(encoding="utf-8")) == {"screens": "single", "face": 3}
    save_choice(path, mode="all")
    assert load_saved_face(path) == 3
    path.write_text('{"face": "two"}', encoding="utf-8")
    assert load_saved_face(path) is None
    path.write_text("{broken", encoding="utf-8")
    assert load_saved_face(path) is None


# The TV (#82): screen 5, plugged in by HDMI or Win+K after ARVEX started.
TV = Monitor(5, 3640, 0, 3840, 2160)


def make_tv(tmp_path, names="", face="2", read=None, saved_tv=None):
    """The skill set up as at start-up; `layout["now"]` stands in for the monitor list read on each move."""
    if saved_tv is not None:
        save_choice(tmp_path / "screens.json", tv=saved_tv)
    layout = {"now": list(DILSHAN)}
    skill = FaceScreenSkill(read_monitors=read or (lambda: layout["now"]))
    screens = Screens("http://127.0.0.1:8765", plan_screens(DILSHAN, face), lambda *a: None,
                      saved_path=tmp_path / "screens.json")
    calls = []
    assistant = SimpleNamespace(screens=screens, close_windows=lambda: calls.append("close"),
                                open_windows=lambda: calls.append(("open", screens.plan.face.number)))
    settings = SimpleNamespace(monitor_names=names, db_path=tmp_path / "arvex.db", screen_numbers="")
    ctx = SkillContext(settings=settings, assistant=assistant)
    assert skill.setup(ctx)
    return skill, ctx, screens, calls, layout


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, go to the TV.", "tv"), ("move to the TV", "tv"), ("put yourself on the TV", "tv"),
    ("show your face on the T.V.", "tv"), ("move your face to the television", "tv"),
    ("Screen 5 is the TV.", ("name_tv", 5)), ("the TV is screen five", ("name_tv", 5)),
    ("screen 4 is my telly", ("name_tv", 4)),
])
def test_tv_matches(text, wanted):
    assert FaceScreenSkill().match(text) == wanted


@pytest.mark.parametrize("text", ["turn on the TV", "what's on TV", "go to the TV show", "screen 10 is the TV",
                                  "is screen 5 the tv", "come back", "go back to your screen"])
def test_tv_does_not_match(text):
    assert FaceScreenSkill().match(text) is None


@pytest.mark.parametrize("text", ["go to the TV", "screen 5 is the TV", "come back", "go back to your screen",
                                  "come off the TV"])
def test_tv_phrases_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


async def test_a_tv_plugged_in_after_start_up_is_found(tmp_path):
    skill, ctx, screens, calls, layout = make_tv(tmp_path, names="1:left,5:tv")
    assert await skill.run(ctx, skill.match("go to the TV")) == SAID_TV_MISSING  # not plugged in yet
    assert calls == [] and screens.plan.face.number == 2
    layout["now"] = [*DILSHAN, TV]  # Win+K, Extend
    assert await skill.run(ctx, skill.match("put yourself on the TV")) == "Moving to the TV."
    await skill.moved()
    assert calls == ["close", ("open", 5)]
    assert TV in screens.plan.monitors and 2 in {m.number for m in screens.plan.black}
    assert load_saved_face(tmp_path / "screens.json") == 5
    assert await skill.run(ctx, skill.match("which screen are you on?")) == "I'm on the TV."


async def test_move_to_screen_n_reads_the_screens_again(tmp_path):
    skill, ctx, screens, calls, layout = make_tv(tmp_path)
    layout["now"] = [*DILSHAN, TV]
    assert await skill.run(ctx, ("move", 5)) == "Moving to screen 5."
    await skill.moved()
    assert screens.plan.face == TV and calls == ["close", ("open", 5)]


async def test_a_failed_screen_read_keeps_the_start_up_layout(tmp_path):
    def broken():
        raise OSError("no display API")

    skill, ctx, _, _, _ = make_tv(tmp_path, names="5:tv", read=broken)
    assert await skill.run(ctx, "tv") == SAID_TV_MISSING
    assert await skill.run(ctx, ("move", 4)) == "Moving to screen 4."
    skill, ctx, _, _, _ = make_tv(tmp_path, names="5:tv", read=lambda: [])  # not Windows
    assert await skill.run(ctx, ("move", 1)) == "Moving to screen 1."


async def test_no_tv_nickname(tmp_path):
    skill, ctx, screens, calls, layout = make_tv(tmp_path, names="1:left,4:side")
    layout["now"] = [*DILSHAN, TV]
    assert await skill.run(ctx, "tv") == SAID_TV_UNKNOWN
    assert calls == [] and screens.plan.face.number == 2


async def test_naming_the_tv_by_voice_is_saved_and_beats_the_env_value(tmp_path):
    skill, ctx, screens, _, layout = make_tv(tmp_path, names="4:tv")
    layout["now"] = [*DILSHAN, TV]
    assert skill.tv == 4
    assert await skill.run(ctx, skill.match("the TV is screen 5")) == "Got it, screen 5 is the TV."
    assert json.loads((tmp_path / "screens.json").read_text(encoding="utf-8"))["tv"] == 5
    assert await skill.run(ctx, "tv") == "Moving to the TV."
    assert screens.plan.face.number == 5
    again, *_ = make_tv(tmp_path, names="4:tv")  # after a restart
    assert again.tv == 5


async def test_naming_a_tv_that_isnt_connected_saves_it_and_says_so(tmp_path):
    skill, ctx, _, _, _ = make_tv(tmp_path)
    said = await skill.run(ctx, ("name_tv", 5))
    assert said == "Saved. Screen 5 isn't connected right now, so I'll use it once it is."
    assert load_saved_tv(tmp_path / "screens.json") == 5


async def test_naming_the_tv_updates_the_alert_board_at_once(tmp_path):
    from arvex.notify.channels import FaceChannel

    from .test_tvboard import Rig

    rig = Rig(tv=None, face=1)
    await rig.board.refresh()
    skill, ctx, _, _, layout = make_tv(tmp_path)
    layout["now"] = [*DILSHAN, TV]
    ctx.notifier = SimpleNamespace(channels={"face": FaceChannel(rig.board)})
    rig.tv = 3
    assert await skill.run(ctx, ("name_tv", 3)) == "Got it, screen 3 is the TV."
    assert rig.board.tv == 3  # read again, not after the 30 s cache


def test_tv_setting_is_used_when_nothing_was_said(tmp_path):
    skill, ctx, _, _, _ = make_tv(tmp_path, names="4:tv")
    ctx.settings.tv_screen = "5"
    skill.setup(ctx)
    assert skill.tv == 5


async def test_already_on_the_tv(tmp_path):
    skill, ctx, _, calls, layout = make_tv(tmp_path, names="5:tv")
    layout["now"] = [*DILSHAN, TV]
    await skill.run(ctx, "tv")
    await skill.moved()
    calls.clear()
    assert await skill.run(ctx, skill.match("go to the TV")) == "I'm already on the TV."
    assert calls == []


async def test_come_back_goes_to_the_screen_it_was_on(tmp_path):
    skill, ctx, screens, calls, layout = make_tv(tmp_path, names="5:tv", face="4")
    assert skill.match("come back") is None  # not on the TV: left for other commands
    layout["now"] = [*DILSHAN, TV]
    await skill.run(ctx, "tv")
    for text in ("come back", "go back to your screen", "come off the TV"):
        assert skill.match(text) == "back"
    await skill.moved()
    calls.clear()
    assert await skill.run(ctx, skill.match("come back")) == "Moving to screen 4."
    await skill.moved()
    assert screens.plan.face.number == 4 and calls == ["close", ("open", 4)]
    assert skill.match("come back") is None


async def test_come_back_to_a_screen_that_is_gone_goes_to_the_main_display(tmp_path):
    skill, ctx, screens, _, layout = make_tv(tmp_path, names="5:tv", face="4")
    layout["now"] = [*DILSHAN, TV]
    await skill.run(ctx, "tv")
    layout["now"] = [m for m in DILSHAN if m.number != 4] + [TV]  # screen 4 unplugged meanwhile
    assert await skill.run(ctx, "back") == "Moving to screen 3."  # the main display
    assert screens.plan.face.number == 3


async def test_started_on_the_tv_comes_back_to_the_main_display(tmp_path):
    skill, ctx, screens, _, layout = make_tv(tmp_path, saved_tv=5)
    layout["now"] = [*DILSHAN, TV]
    screens.plan = plan_screens(layout["now"], "5")  # saved face screen 5, TV on at start-up
    assert skill.match("come back") == "back"
    assert await skill.run(ctx, "back") == "Moving to screen 3."


def test_start_up_with_the_tv_saved_but_off_falls_back_to_the_main_display(tmp_path):
    save_choice(tmp_path / "screens.json", face=5)
    plan = plan_screens(DILSHAN, str(load_saved_face(tmp_path / "screens.json")))
    assert plan.face.number == 3 and len(plan.monitors) == 4


def test_the_tv_nickname_is_found_even_when_the_tv_is_unplugged():
    assert nickname_numbers("1:left, 5:TV ,6:tv,bad,7:") == {"left": 1, "tv": 5}
    assert nickname_numbers("5:the tv screen") == {"tv": 5}
    assert nickname_numbers("") == {}


def test_the_saved_tv_is_checked(tmp_path):
    path = tmp_path / "screens.json"
    save_choice(path, face=2)
    save_choice(path, tv=5)
    assert json.loads(path.read_text(encoding="utf-8")) == {"face": 2, "tv": 5}
    for bad in ('{"tv": true}', '{"tv": 12}', '{"tv": "5"}', "{broken"):
        path.write_text(bad, encoding="utf-8")
        assert load_saved_tv(path) is None
