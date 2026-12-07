import sys
import types

from arvex import appwindow


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class FakeWindow:
    def __init__(self, options):
        self.options = options
        self.destroyed = False
        self.events = types.SimpleNamespace(shown=FakeEvent())

    def destroy(self):
        self.destroyed = True


def fake_webview(monkeypatch, tmp_path, start_error=None):
    module = types.ModuleType("webview")
    module.windows, module.started = [], []

    def create_window(**options):
        module.windows.append(FakeWindow(options))
        return module.windows[-1]

    def start(**kw):
        if start_error:
            raise start_error
        module.started.append(kw)

    module.create_window, module.start = create_window, start
    monkeypatch.setitem(sys.modules, "webview", module)
    monkeypatch.setattr(appwindow, "STORAGE", tmp_path / "webview")
    return module


def test_the_face_is_frameless_full_screen_and_titled_arvex():
    args = appwindow.parse_args(["--url", "http://127.0.0.1:8765/", "--x", "5", "--y", "6"])
    options = appwindow.window_options(args)
    assert options["title"] == "ARVEX" and options["url"] == "http://127.0.0.1:8765/"
    assert options["fullscreen"] and options["frameless"] and not options["easy_drag"]
    assert (options["x"], options["y"]) == (5, 6)


def test_windowed_has_a_frame_and_no_position_lets_windows_choose():
    options = appwindow.window_options(appwindow.parse_args(["--url", "http://x/", "--windowed"]))
    assert not options["fullscreen"] and not options["frameless"]
    assert "x" not in options


def test_sound_plays_without_a_click(monkeypatch, tmp_path):
    webview = fake_webview(monkeypatch, tmp_path)
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    monkeypatch.setattr(appwindow.sys, "platform", "linux")
    assert appwindow.main(["--url", "http://x/"]) == 0
    assert "--autoplay-policy=no-user-gesture-required" in appwindow.os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]
    assert webview.started[0]["private_mode"] is False  # the face's saved choices survive a restart


def test_a_side_screen_can_close_itself(monkeypatch, tmp_path):
    webview = fake_webview(monkeypatch, tmp_path)
    monkeypatch.setattr(appwindow.sys, "platform", "linux")
    appwindow.main(["--url", "http://x/", "--title", "ARVEX screen 4", "--side", "--screen", "4"])
    window = webview.windows[0]
    assert window.options["title"] == "ARVEX screen 4"
    window.options["js_api"].close()
    assert window.destroyed


def test_each_side_screen_gets_its_own_webview2_folder(monkeypatch, tmp_path):
    # One shared folder means one graphics process for every window: one stall froze them all (#670).
    webview = fake_webview(monkeypatch, tmp_path)
    monkeypatch.setattr(appwindow.sys, "platform", "linux")
    appwindow.main(["--url", "http://x/", "--side", "--screen", "4"])
    appwindow.main(["--url", "http://x/"])
    assert webview.started[0]["storage_path"] == str(tmp_path / "webview" / "screen-4")
    assert webview.started[1]["storage_path"] == str(tmp_path / "webview")  # the face keeps its saved choices


def test_the_page_api_offers_only_close():
    # pywebview offers the page every public attribute of the api, walking into objects. A public
    # window attribute made it walk the .NET form forever and flood the console (#640).
    api = appwindow.Api()
    api._window = object()
    assert [name for name in dir(api) if not name.startswith("_")] == ["close"]


def test_missing_webview2_says_where_to_get_it(monkeypatch, tmp_path, capsys):
    fake_webview(monkeypatch, tmp_path, start_error=RuntimeError("WebView2 runtime not found"))
    monkeypatch.setattr(appwindow.sys, "platform", "linux")
    assert appwindow.main(["--url", "http://x/"]) == appwindow.EXIT_NO_WEBVIEW
    assert appwindow.WEBVIEW2_URL in capsys.readouterr().err


def test_missing_pywebview_says_to_run_setup(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "webview", None)  # import fails
    assert appwindow.main(["--url", "http://x/"]) == appwindow.EXIT_NO_WEBVIEW
    assert "setup.bat" in capsys.readouterr().err


def test_the_icon_file_ships_with_arvex():
    assert appwindow.ICON.is_file() and appwindow.ICON.suffix == ".ico"


def test_the_icon_is_set_once_the_window_shows(monkeypatch, tmp_path):
    webview = fake_webview(monkeypatch, tmp_path)
    set_on = []
    monkeypatch.setattr(appwindow, "_set_icon", set_on.append)
    appwindow.main(["--url", "http://x/"])
    window = webview.windows[0]
    for handler in window.events.shown.handlers:
        handler()
    assert set_on == [window]


def test_a_failed_icon_never_stops_the_window(monkeypatch):
    monkeypatch.setattr(appwindow.sys, "platform", "win32")
    broken = types.SimpleNamespace(native=None)  # no Handle: the icon call fails
    appwindow._set_icon(broken)  # no exception
