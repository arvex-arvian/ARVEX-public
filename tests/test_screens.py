import json
import types

import pytest

from arvex import launcher, main
from arvex.config import Settings
from arvex.monitors import Monitor, describe, display_number, next_free_number, renumber, window_spot
from arvex.screens import (
    LEAD_MS,
    SAID_ALL,
    SAID_ALREADY_ALL,
    SAID_ALREADY_SINGLE,
    SAID_NO_OTHERS,
    SAID_SINGLE,
    STEP_MS,
    WAKE_LEAD_MS,
    ScreenPlan,
    Screens,
    face_emitter,
    parse_order,
    plan_screens,
    screens_command,
    sweep_route,
)
from arvex.startup import faces

# Dilshan's PC: 1 far left, 2 top middle, 3 bottom middle, 4 portrait on the right.
DILSHAN = [
    Monitor(1, -1920, 540, 1920, 1080),
    Monitor(2, 0, 0, 1920, 1080),
    Monitor(3, 0, 1080, 1920, 1080, primary=True),
    Monitor(4, 1920, 200, 1080, 1920),
]


class FakeWindow:
    def __init__(self, url):
        self.url = url
        self.closed = False

    def terminate(self):
        self.closed = True

    def poll(self):
        return 0 if self.closed else None


def make_screens(monitors=DILSHAN, setting="all", saved=None, face="2"):
    opened = []

    def open_window(url, monitor, profile):
        window = FakeWindow(url)
        opened.append((monitor.number, profile, window))
        return window

    screens = Screens("http://127.0.0.1:8765/", plan_screens(monitors, face), open_window, setting, saved,
                      clock=lambda: 1000.0)
    return screens, opened


def test_display_number_reads_the_windows_name():
    assert display_number("\\\\.\\DISPLAY3") == 3
    assert display_number("something else") is None


def test_dilshans_plan_plays_4_3_1_then_the_face_on_2():
    plan = plan_screens(DILSHAN, "2")
    assert plan.face.number == 2
    assert [m.number for m in plan.black] == [4, 3, 1]


def test_order_setting_wins_and_the_rest_follow():
    plan = plan_screens(DILSHAN, "2", parse_order("1, 4"))
    assert [m.number for m in plan.black] == [1, 4, 3]


def test_missing_face_screen_falls_back_to_the_main_display():
    plan = plan_screens(DILSHAN[:1] + DILSHAN[2:], "2")
    assert plan.face.number == 3
    assert plan_screens(DILSHAN, "main").face.number == 3


def test_one_screen_has_nothing_to_black_out():
    plan = plan_screens([Monitor(1, 0, 0, 1920, 1080, primary=True)], "2")
    assert plan.face.number == 1 and plan.black == ()
    assert plan_screens([], "2").face is None


def test_window_spot_lands_in_the_middle_of_the_screen():
    assert window_spot(DILSHAN[3], DILSHAN, (640, 480)) == (1920 + 540 - 320, 200 + 960 - 240)
    scaled = [Monitor(1, 0, 0, 3840, 2160, scale=2.0, primary=True), Monitor(2, 3840, 0, 1920, 1080)]
    x, y = window_spot(scaled[1], scaled, (640, 480))
    assert 1920 <= x + 320 <= 1920 + 1920  # inside screen 2 in the browser's scaled units


def test_describe_lists_every_screen():
    table = describe(DILSHAN)
    assert "main display" in table and "portrait" in table
    assert "only be read on Windows" in describe([])


def test_start_opens_black_screens_in_order_then_times_the_face():
    screens, opened = make_screens()
    face_at = screens.start()
    assert [n for n, _, _ in opened] == [4, 3, 1]
    start = 1_000_000 + LEAD_MS
    route = "route=2460,1928;2460,1160;960,1620;-960,1080;346,918;960,935;960,406"
    assert opened[0][2].url == (f"http://127.0.0.1:8765/static/screen.html?n=4&{route}&rect=1920,200,1080,1920"
                                f"&from={start}&to={start + 3 * STEP_MS}")
    assert opened[2][2].url.endswith(f"n=1&{route}&rect=-1920,540,1920,1080&from={start}&to={face_at}")
    assert face_at == start + 3 * STEP_MS
    assert len({profile for _, profile, _ in opened}) == 3  # each in its own browser, so each can be closed


def test_single_screen_opens_nothing():
    screens, opened = make_screens(setting="single")
    assert screens.start() is None and opened == []


def test_voice_commands_close_and_reopen_and_are_remembered(tmp_path):
    saved = tmp_path / "screens.json"
    screens, opened = make_screens(saved=saved)
    screens.start()
    assert screens.change("single") == SAID_SINGLE
    assert all(window.closed for _, _, window in opened)
    assert json.loads(saved.read_text())["screens"] == "single"
    assert screens.change("single") == SAID_ALREADY_SINGLE
    assert screens.change("all") == SAID_ALL
    assert len(opened) == 6
    assert screens.change("all") == SAID_ALREADY_ALL

    again, again_opened = make_screens(saved=saved)  # a restart keeps the spoken choice
    assert again.mode == "all"


def test_saved_single_beats_the_setting(tmp_path):
    saved = tmp_path / "screens.json"
    saved.write_text(json.dumps({"screens": "single"}))
    screens, opened = make_screens(saved=saved)
    assert screens.start() is None and opened == []


def test_all_screens_reopens_after_windows_were_closed_by_hand():
    screens, opened = make_screens()
    screens.start()
    for _, _, window in opened:
        window.closed = True  # Alt+F4
    assert screens.change("all") == SAID_ALL
    assert len(opened) == 6


def test_all_screens_with_one_monitor_says_so():
    screens, _ = make_screens(monitors=[Monitor(1, 0, 0, 1920, 1080, primary=True)])
    assert screens.change("all") == SAID_NO_OTHERS


def test_replay_on_waking_plays_the_sand_on_the_open_screens_without_reopening_them():
    screens, opened = make_screens()
    screens.start()
    assert screens.replay() == 1000 * 1000 + WAKE_LEAD_MS + 3 * STEP_MS
    assert len(opened) == 3  # nothing reopened
    sweep = screens.screens_sweep()
    assert sweep["from"] == 1000 * 1000 + WAKE_LEAD_MS and sweep["route"][0] == [2460, 1928]
    assert screens.face_sweep()["route"] == sweep["route"]  # the face gets the same stream


def test_replay_reopens_the_screens_when_none_is_open():
    screens, opened = make_screens()
    screens.start()
    for _, _, window in opened:
        window.terminate()  # closed by hand (Esc on each)
    assert screens.replay() == 1000 * 1000 + LEAD_MS + 3 * STEP_MS
    assert len(opened) == 6


def test_replay_leaves_out_a_screen_closed_by_hand():
    screens, opened = make_screens()
    screens.start()
    opened[0][2].terminate()  # screen 4
    screens.replay()
    assert screens.screens_sweep()["route"][0] == [960, 1080 + 972]  # starts low on screen 3 now


def test_close_on_shutdown():
    screens, opened = make_screens()
    screens.start()
    screens.close()
    assert all(window.closed for _, _, window in opened)


@pytest.mark.parametrize("text, expected", [
    ("Use all screens", "all"),
    ("ARVEX, use all my screens.", "all"),
    ("all screens on", "all"),
    ("Go across all monitors please", "all"),
    ("make the other screens black", "all"),
    ("open the other screens", "all"),
    ("single screen", "single"),
    ("Okay Arvex, just one screen", "single"),
    ("close the other screens", "single"),
    ("turn off the other monitors", "single"),
    ("use the main screen only", "single"),
    ("which screen are you on?", None),
    ("move to screen 2", None),
    ("what's on all my screens", None),
    ("my screen is dirty", None),
    ("use all the power", None),
    ("open YouTube on the other screen", None),
    ("show the weather on all screens", None),
    ("go to the other screen", None),
    ("other screens off", "single"),
    ("close screens", "single"),
    ("close the side screens", "single"),
    ("black out the other screens", "all"),
    ("close all screens", "off"),
    ("Arvex, close all the screens.", "off"),
    ("turn off all my screens", "off"),
    ("switch off every monitor", "off"),
    ("all screens off", "off"),
    ("shut down all the displays", "off"),
])
def test_screens_command(text, expected):
    assert screens_command(text) == expected


def test_window_args_put_the_window_on_a_screen():
    args = launcher.window_args("http://x/", True, (100, 200))
    assert args[args.index("--x") + 1] == "100" and args[args.index("--y") + 1] == "200"
    assert "--x" not in launcher.window_args("http://x/", True)


def test_screen_window_is_a_numbered_side_window(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher, "webview_installed", lambda: True)
    proc = types.SimpleNamespace(wait=lambda: 0)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda args, **_: calls.append(args) or proc)
    assert launcher.open_screen_window("http://x/", DILSHAN[3], DILSHAN, "4") is proc
    args = calls[0]
    assert args[args.index("--title") + 1] == f"{launcher.SCREEN_TITLE} 4"
    assert args[-3:] == ["--side", "--screen", "4"]
    x, y = window_spot(DILSHAN[3], DILSHAN, launcher.WINDOW_SIZE)
    assert args[args.index("--x") + 1] == str(x) and args[args.index("--y") + 1] == str(y)


def test_open_window_is_none_when_it_cant_start(monkeypatch):
    def fail(*args, **kw):
        raise OSError("no python")
    monkeypatch.setattr(launcher, "webview_installed", lambda: True)
    monkeypatch.setattr(launcher.subprocess, "Popen", fail)
    assert launcher.open_window("http://x/") is None


def test_the_sand_starts_low_on_the_first_screen_and_ends_where_the_face_swirl_starts():
    plan = plan_screens(DILSHAN, "2")
    assert sweep_route(list(plan.black), plan.face) == [(2460, 1928), (2460, 1160), (960, 1620), (-960, 1080),
                                                         (346, 918), (960, 935), (960, 406)]
    assert sweep_route([], plan.face) == []
    assert face_emitter(Monitor(2, 0, 0, 3440, 1440)) == (1720, 541)  # the middle of the head on a wide face screen


def test_a_screen_the_console_covers_is_left_out_of_the_sand_but_the_face_keeps_its_time():
    screens, opened = make_screens()
    screens.covered.add(3)
    face_at = screens.start()
    assert [n for n, _, _ in opened] == [4, 1]
    assert "route=2460,1928;2460,1160;-960,1080;346,918;960,935;960,406&" in opened[0][2].url
    assert face_at == 1_000_000 + LEAD_MS + 3 * STEP_MS


def test_saying_use_all_screens_ends_the_sand_on_the_last_side_screen_not_the_open_face():
    screens, opened = make_screens(setting="single")
    screens.change("all")
    assert "route=2460,1928;2460,1160;960,1620;-960,1080&" in opened[0][2].url
    assert screens.face_query() == ""


def test_face_query_is_empty_before_the_sand_and_in_single_mode():
    screens, _ = make_screens()
    assert screens.face_query() == ""
    single, _ = make_screens(setting="single")
    single.start()
    assert single.face_query() == ""


def test_start_still_times_the_face_when_no_window_opens():
    screens = Screens("http://x/", plan_screens(DILSHAN, "2"), lambda *_: None, clock=lambda: 1.0)
    assert screens.start() == 1000 + LEAD_MS + 3 * STEP_MS
    assert screens.windows == []


def test_close_also_closes_windows_left_from_an_earlier_run():
    calls = []
    screens = Screens("http://x/", plan_screens(DILSHAN, "2"), lambda *_: FakeWindow(""),
                      close_all=lambda: calls.append(1))
    screens.start()  # clears leftovers before opening
    screens.close()
    assert len(calls) == 2


@pytest.mark.parametrize("content", ["not json", "[]", '{"screens": "everything"}'])
def test_a_broken_saved_choice_is_ignored(tmp_path, content):
    saved = tmp_path / "screens.json"
    saved.write_text(content)
    screens, _ = make_screens(saved=saved, setting="single")
    assert screens.mode == "single"


def test_next_free_number_skips_numbers_in_use():
    assert next_free_number([Monitor(1, 0, 0, 1, 1), Monitor(2, 0, 0, 1, 1)]) == 3
    assert next_free_number([Monitor(2, 0, 0, 1, 1)]) == 1


def _settings(tmp_path):
    return Settings.from_env(tmp_path / "missing.env")


def test_open_face_on_screens_waits_for_the_others_and_aims_at_screen_2(monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(faces, "open_face",lambda url, fullscreen, position: opened.append((url, position)))
    screens, _ = make_screens()
    main.open_face_on_screens(_settings(tmp_path), screens, True, demo=True)
    url, position = opened[0]
    start, face_at = 1_000_000 + LEAD_MS, 1_000_000 + LEAD_MS + 3 * STEP_MS
    assert url.startswith(f"http://127.0.0.1:8765/?demo&at={face_at}&route=")
    assert url.endswith(f"&rect=0,0,1920,1080&from={start}&to={face_at}")  # the sand ends on the face
    assert position == window_spot(DILSHAN[1], DILSHAN)


def test_open_face_on_screens_without_a_known_layout(monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(faces, "open_face",lambda url, fullscreen, position: opened.append((url, position)))
    screens = Screens("http://x/", ScreenPlan(None, ()), lambda *_: None)
    main.open_face_on_screens(_settings(tmp_path), screens, True)
    assert opened == [("http://127.0.0.1:8765/", None)]


def test_renumber_matches_windows_settings():
    # What Windows reported on Dilshan's PC: DISPLAY2 is the portrait screen Settings calls 4.
    raw = [Monitor(1, 0, 0, 1920, 1200, primary=True), Monitor(2, 5369, -1346, 1080, 2560),
           Monitor(3, 1920, -1130, 3440, 1440), Monitor(4, 1929, 310, 3440, 1440)]
    fixed = renumber(raw, [1, 3, 4, 2])
    assert [(m.number, m.x) for m in fixed] == [(1, 0), (2, 1920), (3, 1929), (4, 5369)]
    assert renumber(raw, []) == raw
    assert [m.number for m in renumber(raw, [2])] == [1, 2, 3, 4]  # the rest fill free numbers


def test_a_stale_screen_numbers_setting_is_ignored_with_two_screens():
    # ARVEX_SCREEN_NUMBERS=1,3,4,2 from the four-screen desk, with only two screens plugged in.
    two = [Monitor(1, 0, 0, 1920, 1080, primary=True), Monitor(2, 1920, 0, 1920, 1080)]
    assert renumber(two, [1, 3, 4, 2]) == two
    assert [m.number for m in renumber(two, [2, 1])] == [1, 2] and renumber(two, [2, 1])[0].x == 1920  # still applies
    plan = plan_screens(two, "2")
    assert plan.face.number == 2 and [m.number for m in plan.black] == [1]
    assert sweep_route(list(plan.black), plan.face)[0] == (960, 972)  # the sand starts on screen 1


def test_with_one_screen_there_is_no_sand():
    one = [Monitor(1, 0, 0, 1920, 1080, primary=True)]
    screens = Screens("http://x/", plan_screens(one, "2"), lambda *_: FakeWindow(""))
    assert screens.start() is None and screens.face_sweep() is None


def test_face_sweep_matches_the_face_query():
    screens, _ = make_screens()
    screens.start()
    sweep = screens.face_sweep()
    assert sweep["rect"] == [0, 0, 1920, 1080] and sweep["route"][-1] == [960, 406]
    assert screens.face_query().startswith("route=2460,1928;")


def test_close_still_closes_its_own_windows_when_the_leftover_sweep_fails():
    def broken():
        raise RuntimeError("no PowerShell")

    windows = []
    screens = Screens("http://x/", plan_screens(DILSHAN, "2"),
                      lambda *_: windows.append(FakeWindow("")) or windows[-1], close_all=broken)
    screens.start()
    screens.close()
    assert windows and all(w.closed for w in windows)


def test_after_open_runs_once_the_side_screens_open():
    import threading
    ran = threading.Event()
    screens = Screens("http://x/", plan_screens(DILSHAN, "2"), lambda *_: FakeWindow(""), after_open=ran.set)
    screens.start()
    assert ran.wait(2)


def test_title_used_to_find_side_screens_matches_the_page():
    from arvex.server import WEB_DIR
    assert launcher.SCREEN_TITLE in (WEB_DIR / "screen.js").read_text(encoding="utf-8")


def test_taskbar_hiding_is_a_no_op_off_windows(monkeypatch):
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    launcher.hide_screens_from_taskbar(wait_seconds=5)  # returns at once instead of looking for windows


def test_the_console_screen_gets_no_side_window():
    plan = plan_screens(DILSHAN, "2", parse_order("4,3,1"), skip=(4,))
    assert plan.face.number == 2 and [m.number for m in plan.black] == [3, 1]


def test_build_screens_leaves_the_console_screen_a_side_window_by_default(monkeypatch, tmp_path):
    monkeypatch.setattr(faces, "list_monitors",lambda: DILSHAN)
    settings = _settings(tmp_path)
    object.__setattr__(settings, "console_screen", "4")  # Settings is frozen
    screens = main.build_screens(settings)
    assert [m.number for m in screens.plan.black] == [4, 3, 1] and screens.covered == set()


def test_build_screens_skips_the_console_screen_when_it_moves_at_start(monkeypatch, tmp_path):
    monkeypatch.setattr(faces, "list_monitors",lambda: DILSHAN)
    settings = _settings(tmp_path)
    object.__setattr__(settings, "console_screen", "4")
    object.__setattr__(settings, "console_at_start", True)
    screens = main.build_screens(settings)
    assert screens.covered == {4}


class _Window:
    def __init__(self, url: str) -> None:
        self.url = url
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True

    def poll(self):
        return 1 if self.terminated else None


def _opened_screens(closed: list[int]):
    opened: list[_Window] = []

    def open_window(url, monitor, profile):
        window = _Window(url)
        opened.append(window)
        return window

    plan = plan_screens(DILSHAN, "2", [4, 3, 1])
    return Screens("http://x", plan, open_window, "all", close_one=closed.append), opened


def test_the_console_covers_its_screen_and_gives_it_back_without_the_effect():
    closed: list[int] = []
    screens, opened = _opened_screens(closed)
    screens.start()
    four = opened[0]
    assert "n=4&route=" in four.url

    screens.cover(4)
    assert four.terminated and closed == [4] and 4 not in screens.by_number

    screens.start()  # a wake replay skips the covered screen
    assert [w.url.split("n=")[1][0] for w in opened[3:]] == ["3", "1"]

    screens.uncover(4)
    assert opened[-1].url.endswith("n=4&calm=1&rect=1920,200,1080,1920") and 4 in screens.by_number


def test_console_control_moves_the_console_and_makes_room(monkeypatch):
    from arvex import console

    closed: list[int] = []
    screens, _ = _opened_screens(closed)
    screens.start()
    monkeypatch.setattr(console, "move_to_screen", lambda monitors, screen: True)
    monkeypatch.setattr(console, "_minimise", lambda: True)
    control = console.ConsoleControl(DILSHAN, "4", screens)
    assert control.open() == "Console on screen 4." and 4 in screens.covered
    assert control.hide() == "Console hidden." and 4 not in screens.covered and 4 in screens.by_number

    monkeypatch.setattr(console, "move_to_screen", lambda monitors, screen: False)
    assert control.open() == console.SAID_CONSOLE_FAILED and 4 not in screens.covered
    assert console.ConsoleControl(DILSHAN, "off", screens).open() == console.SAID_CONSOLE_NO_SCREEN


def test_side_screens_wait_longer_than_the_face_reconnects():
    import re

    from arvex.main import FACE_RECONNECT_SECONDS
    from arvex.server import WEB_DIR

    js = (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    grace = int(re.search(r"GRACE_MS = (\d+)", js).group(1))
    assert grace > FACE_RECONNECT_SECONDS * 1000


def test_hiding_the_console_gives_back_the_only_side_screen():
    opened: list[_Window] = []

    def open_window(url, monitor, profile):
        opened.append(_Window(url))
        return opened[-1]

    two = [m for m in DILSHAN if m.number in (1, 2)]
    screens = Screens("http://x", plan_screens(two, "2"), open_window, "all", close_one=lambda n: None)
    screens.start()
    screens.cover(1)
    assert screens.windows == []
    screens.uncover(1)
    assert opened[-1].url.endswith("n=1&calm=1&rect=-1920,540,1920,1080")


def test_asleep_hiding_the_console_opens_nothing():
    closed: list[int] = []
    screens, opened = _opened_screens(closed)
    screens.start()
    screens.cover(4)
    screens.close()  # asleep
    count = len(opened)
    screens.uncover(4)
    assert len(opened) == count


def test_closing_one_screen_never_matches_screen_ten(monkeypatch):
    runs = []
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher.subprocess, "run", lambda args, **kw: runs.append(args[-1]))
    launcher.close_screen_windows(screen=1)
    assert r"-match '\-m\ arvex\.appwindow\ .*--side --screen 1(\D|$)'" in runs[0]


def test_closing_all_screens_spares_the_face_unless_asked(monkeypatch):
    runs = []
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher.subprocess, "run", lambda args, **kw: runs.append(args[-1]))
    launcher.close_screen_windows()
    launcher.close_screen_windows(face_too=True)
    assert "-like '*-m arvex.appwindow *--side*'" in runs[0]
    assert "-like '*-m arvex.appwindow *'" in runs[1]  # only real windows, not a command line that mentions it


# ---------------------------------------------------------------- nicknames and places (#235)


def test_places_match_dilshans_layout():
    from arvex.monitors import directions

    assert directions(DILSHAN) == {1: "left", 2: "top middle", 3: "bottom middle", 4: "right"}
    assert directions([Monitor(1, 0, 0, 1920, 1080)]) == {1: "only screen"}
    assert directions([]) == {}


def test_places_follow_an_unplugged_screen():
    from arvex.monitors import directions

    three = [m for m in DILSHAN if m.number != 3]
    assert directions(three) == {1: "left", 2: "middle", 4: "right"}


def test_nicknames_are_parsed_and_bad_ones_skipped(caplog):
    from arvex.monitors import parse_names

    assert parse_names("1:left, 2:Top ,3:main,4:side", DILSHAN) == {1: "left", 2: "top", 3: "main", 4: "side"}
    names = parse_names("1:left,9:far,2,3:left,1:again,4:!!,2:top", DILSHAN)
    assert names == {1: "left", 2: "top"}
    assert caplog.text.count("ARVEX_MONITOR_NAMES") == 5
    assert parse_names("", DILSHAN) == {}


def test_nicknames_spoken_the_same_are_a_repeat(caplog):
    from arvex.monitors import parse_names, screen_by_name

    names = parse_names("1:side-screen,2:the side,3:main", DILSHAN)  # "side-screen" and "the side" both say "side"
    assert names == {1: "side-screen", 3: "main"}
    assert "repeats a screen or a name" in caplog.text
    assert screen_by_name(DILSHAN, names, "side").number == 1


def test_a_screen_is_found_by_name_place_or_number():
    from arvex.monitors import screen_by_name

    names = {4: "side"}
    assert screen_by_name(DILSHAN, names, "the side screen").number == 4
    assert screen_by_name(DILSHAN, names, "left").number == 1
    assert screen_by_name(DILSHAN, names, "top middle").number == 2
    assert screen_by_name(DILSHAN, names, "bottom").number == 3
    assert screen_by_name(DILSHAN, names, "2").number == 2
    assert screen_by_name(DILSHAN, names, "middle") is None  # two screens: not sure, so none
    assert screen_by_name(DILSHAN, names, "kitchen") is None


def test_names_match_as_whole_words_and_with_hyphens():
    from arvex.monitors import screen_by_name

    # "the " used to be cut out of the middle of a word, so "bathe" could never match.
    assert screen_by_name(DILSHAN, {4: "bathe"}, "the bathe screen").number == 4
    assert screen_by_name(DILSHAN, {4: "side-screen"}, "side screen").number == 4
    assert screen_by_name(DILSHAN, {4: "side-screen"}, "the side monitor").number == 4
    assert screen_by_name(DILSHAN, {1: "top"}, "top").number == 1  # a nickname beats a place


def test_nicknames_without_monitors_and_labels(caplog):
    from arvex.monitors import nicknames, plain_name, screen_label, which_screens

    assert nicknames("1:Laptop, 2:the Side-Screen,bad,3:!!,x:y") == {"laptop", "side"}
    assert nicknames("") == nicknames(None) == set()
    assert plain_name("My Side-Screen") == "side" and plain_name("screen") == "screen"
    assert "ARVEX_MONITOR_NAMES" not in caplog.text  # quiet: match() calls it
    assert screen_label(DILSHAN[0], {1: "laptop"}) == "laptop" and screen_label(DILSHAN[1], {}) == "screen 2"
    assert which_screens(DILSHAN[:3], {1: "laptop", 2: "main"}) == "I see laptop, main and screen 3."
    assert which_screens(DILSHAN[:1], {}) == "I see screen 1."
    assert which_screens([], {}) == "I can't see your screens from here."


def test_describe_shows_places_and_names():
    table = describe(DILSHAN, {1: "left", 4: "side"})
    assert "top middle" in table and "side" in table and "Place" in table
