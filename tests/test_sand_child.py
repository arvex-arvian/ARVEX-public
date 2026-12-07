"""The sand overlay child (#1719 part C1): drawing, its windows, the frame loop and the watchdog. A fake tkinter
and fake canvases only: no real window, display or process. The per-window spans are in `test_sand_spans.py`."""

import ast

import pytest

from arvex.config import PROJECT_ROOT
from arvex.skills import _sand_main
from arvex.skills._sand_draw import MAX_GRAINS, SandArt
from arvex.skills._sand_main import Player, end_reason, parse
from arvex.skills._sand_stage import Stage

from .sand_child_fakes import SIZES, FakeCanvas, FakeStage, FakeTk, model


def test_the_head_is_drawn_on_its_own_screen_only():
    art, canvases = SandArt(model(), SIZES), {"BOT": FakeCanvas(), "TOP": FakeCanvas()}
    art.frame(0.5, canvases)  # the sand is on BOT
    assert canvases["BOT"].ops and not canvases["TOP"].ops


def test_the_face_forms_on_top_after_the_sand_arrives_and_says_arvex():
    m = model()
    art, canvases = SandArt(m, SIZES), {"BOT": FakeCanvas(), "TOP": FakeCanvas()}
    art.frame(m.face_at + m.gather, canvases)
    texts = [op for op in canvases["TOP"].ops if op[0] == "text"]
    assert len(canvases["TOP"].ops) > 200 and texts[0][2]["text"] == "ARVEX"


def test_grains_are_capped():
    art = SandArt(model(), SIZES)
    for i in range(1000):
        art.frame(0.2 + i * 0.001, {})
    assert 0 < len(art.grains) <= MAX_GRAINS


def test_the_stage_opens_one_topmost_window_per_screen_and_closes_them_all():
    tk, focus = FakeTk(), []
    stage = Stage({"BOT": (1920, -267, 3440, 1440), "TOP": (1907, -1707, 3440, 1440)}, tk, focus.append)
    assert set(stage.canvases) == {"BOT", "TOP"} and len(focus) == 2  # every window: no focus, no taskbar
    bot = stage.windows[0]
    assert ("geometry", ("3440x1440+1920+-267",)) in bot.calls and ("attributes", ("-topmost", True)) in bot.calls
    stage.close()
    assert all(w.destroyed for w in tk.opened) and stage.canvases == {}


def test_a_window_that_fails_to_open_closes_the_ones_already_open():
    tk = FakeTk(fail_on=3)  # the root, the first window, then the second fails
    with pytest.raises(RuntimeError):
        Stage({"BOT": (0, 0, 10, 10), "TOP": (0, 20, 10, 10)}, tk, lambda w: None)
    assert all(w.destroyed for w in tk.opened[:2])


def test_close_goes_on_when_a_window_is_already_gone():
    tk = FakeTk(destroy_fails=True)
    stage = Stage({"BOT": (0, 0, 10, 10)}, tk, lambda w: None)
    stage.close()  # no exception
    assert all(w.destroyed for w in tk.opened)


def play(stage, clock, esc=lambda: False, quit_reason=""):
    player = Player(stage, SandArt(model(), {"TOP": (3440, 1440)}), clock, 5.0, esc=esc)
    player.quit_reason = quit_reason
    return player.play(), player


def test_the_loop_draws_until_the_show_ends_then_closes_the_windows():
    t = iter(i / 60 for i in range(10_000))
    stage = FakeStage()
    reason, player = play(stage, lambda: next(t))
    assert reason == "finished" and stage.closed and player.frames > 200


@pytest.mark.parametrize("kwargs, want", [({"esc": lambda: True}, "esc"), ({"quit_reason": "stopped"}, "stopped")])
def test_esc_or_a_stop_ends_it_and_closes_the_windows(kwargs, want):
    stage = FakeStage()
    reason, _ = play(stage, lambda: 1.0, **kwargs)
    assert reason == want and stage.closed


def test_a_failing_frame_ends_the_show_and_still_closes_the_windows():
    stage = FakeStage(fail=True)
    reason, _ = play(stage, lambda: 1.0)
    assert reason == "error-RuntimeError" and stage.closed


def test_the_watchdog_ends_a_stopped_frozen_or_overrunning_show():
    assert end_reason(1.0, 10.0, 0.1, False) == ""
    assert end_reason(1.0, 10.0, 0.1, True) == "stopped"  # ARVEX closed our stdin, or is gone
    assert end_reason(1.0, 10.0, 2.5, False) == "frozen"
    assert end_reason(14.5, 10.0, 0.1, False) == "overrun"


def test_arguments_are_checked():
    args = parse(["--show", "sleep", "--start-at", "1700000000000", "--host", "dilshan"])
    assert (args.show, args.start_at, args.host) == ("sleep", 1700000000000, "dilshan")
    for bad in (["--show", "party", "--start-at", "1", "--host", "dilshan"],
                ["--show", "wake", "--start-at", "soon", "--host", "dilshan"],
                ["--show", "wake", "--start-at", "1", "--host", "C:\\x"]):
        with pytest.raises(SystemExit):
            parse(bad)


def test_no_route_screen_on_this_pc_opens_no_window(monkeypatch, capsys):
    monkeypatch.setattr("arvex.monitors.list_monitors", lambda: [])
    monkeypatch.setattr(_sand_main, "Stage", lambda *a: pytest.fail("no window may open"))
    assert _sand_main.main(["--show", "wake", "--start-at", "1", "--host", "dilshan"]) == 0
    assert capsys.readouterr().out.strip() == "done no-screens"


def test_a_missing_route_file_ends_at_once(tmp_path, capsys):
    argv = ["--show", "wake", "--start-at", "1", "--host", "dilshan", "--config", str(tmp_path / "none.json")]
    assert _sand_main.main(argv) == 1
    assert capsys.readouterr().out.strip() == "done no-route"


@pytest.mark.parametrize("name", ["_sand_main", "_sand_stage", "_sand_draw", "_sand_model", "_sand_route",
                                  "_show_screens"])
def test_the_sand_code_has_no_network(name):
    tree = ast.parse((PROJECT_ROOT / "arvex" / "skills" / f"{name}.py").read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"socket", "urllib", "http", "requests", "aiohttp", "ssl", "websockets"}
    assert "_lights" not in str(imported) and "_desk" not in str(imported)  # no WLED, no desk: nothing plays twice
