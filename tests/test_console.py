import io
import logging

import pytest

from arvex import config, console


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture(autouse=True)
def clean_root_logger(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(console.sys, "platform", "linux")  # skip the Windows console call
    root = logging.getLogger()
    level = root.level
    yield
    for handler in [h for h in root.handlers if getattr(h, console._OWNED, False)]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def record(level, msg, exc=None):
    exc_info = (type(exc), exc, exc.__traceback__) if exc else None
    return logging.LogRecord("arvex.tts", level, __file__, 1, msg, (), exc_info)


def raised(exc):
    try:
        raise exc
    except Exception as caught:
        return caught


def test_levels_get_their_own_colour():
    fmt = console.ConsoleFormatter(colours=True)
    assert fmt.format(record(logging.INFO, "hi")).startswith(console.GREEN)
    assert fmt.format(record(logging.WARNING, "hm")).startswith(console.YELLOW)
    assert fmt.format(record(logging.ERROR, "no")).startswith(console.RED)
    assert fmt.format(record(logging.INFO, "hi")).endswith(console.RESET)


def test_traceback_folds_into_one_red_line(tmp_path):
    exc = raised(ConnectionError("Cannot connect to host speech.platform.bing.com:443\nssl: details"))
    text = console.ConsoleFormatter(colours=True, log_path=tmp_path / "arvex.log").format(
        record(logging.WARNING, "The online voice failed", exc))
    lines = text.splitlines()
    assert len(lines) == 2 and "Traceback" not in text
    assert lines[1].startswith(console.RED)
    assert "ConnectionError: Cannot connect to host speech.platform.bing.com:443" in lines[1]
    assert "ssl: details" not in text and str(tmp_path / "arvex.log") in lines[1]


def test_plain_text_when_colours_are_off():
    exc = raised(ValueError("x" * 500))
    text = console.ConsoleFormatter(colours=False).format(record(logging.ERROR, "Turn failed", exc))
    assert "\033[" not in text
    assert text.splitlines()[1].endswith("...") and len(text.splitlines()[1]) < 200


def test_exception_without_message_shows_its_name():
    assert console.error_summary(raised(TimeoutError())) == "TimeoutError"
    assert console.error_summary(None) == ""


def test_no_colours_for_pipes_or_no_color(monkeypatch):
    assert not console.enable_colours(io.StringIO())
    assert console.enable_colours(Terminal())
    monkeypatch.setenv("NO_COLOR", "1")
    assert not console.enable_colours(Terminal())


def test_log_file_keeps_the_full_traceback(tmp_path):
    screen = io.StringIO()
    path = console.setup_logging(stream=screen)
    assert path == tmp_path / "logs" / "arvex.log"
    logging.getLogger("arvex.tts").warning("The online voice failed", exc_info=raised(OSError("no network")))
    logging.getLogger("arvex").debug("you said: secret")
    for handler in logging.getLogger().handlers:
        handler.flush()
    saved = path.read_text(encoding="utf-8")
    assert "Traceback" in saved and "OSError: no network" in saved
    assert "Traceback" not in screen.getvalue() and "OSError: no network" in screen.getvalue()
    assert "secret" not in saved


def test_debug_lines_stay_out_of_the_file(tmp_path):
    screen = io.StringIO()
    path = console.setup_logging(debug=True, stream=screen)
    logging.getLogger("arvex").debug("you said: secret")
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert "secret" in screen.getvalue()
    assert "secret" not in path.read_text(encoding="utf-8")


def test_second_setup_replaces_its_handlers():
    console.setup_logging(stream=io.StringIO())
    console.setup_logging(stream=io.StringIO())
    owned = [h for h in logging.getLogger().handlers if getattr(h, console._OWNED, False)]
    assert len(owned) == 2


def test_unwritable_log_folder_falls_back_to_the_window(monkeypatch, tmp_path):
    blocker = tmp_path / "logs"
    blocker.write_text("not a folder")
    screen = io.StringIO()
    assert console.setup_logging(stream=screen) is None
    assert "Couldn't write the log file" in screen.getvalue()


def test_banner_spells_arvex_in_green():
    screen = Terminal()
    console.print_banner("1.2.3", stream=screen)
    assert screen.getvalue().startswith(console.GREEN) and "ARVEX 1.2.3" in screen.getvalue()
    plain = io.StringIO()
    console.print_banner("1.2.3", stream=plain)
    assert "\033[" not in plain.getvalue() and "/_/   \\_\\" in plain.getvalue()


class Screen:
    def __init__(self, number):
        self.number, self.x, self.y, self.width, self.height = number, 1920 * number, 0, 1080, 1920


def test_console_moves_to_its_screen(monkeypatch, caplog):
    moved = []
    monkeypatch.setattr(console, "_maximise_on", lambda m: moved.append(m.number) or True)
    caplog.set_level(logging.INFO)
    assert console.move_to_screen([Screen(1), Screen(4)], "4")
    assert moved == [4] and "screen 4" in caplog.text


def test_console_stays_put_when_off_or_screen_missing(monkeypatch, caplog):
    moved = []
    monkeypatch.setattr(console, "_maximise_on", lambda m: moved.append(m) or True)
    caplog.set_level(logging.INFO)
    assert not console.move_to_screen([Screen(1)], "off")
    assert not console.move_to_screen([Screen(1)], "")
    assert not console.move_to_screen([Screen(1), Screen(2)], "4")
    assert not console.move_to_screen([], "4")  # layout unreadable: nothing to say
    assert moved == [] and caplog.text.count("isn't plugged in") == 1


def test_console_stays_put_when_windows_refuses(monkeypatch, caplog):
    monkeypatch.setattr(console, "_maximise_on", lambda m: False)
    caplog.set_level(logging.INFO)
    assert not console.move_to_screen([Screen(4)], "4")
    assert "Couldn't move this window" in caplog.text


def test_moving_does_nothing_off_windows():
    assert not console._maximise_on(Screen(4))
