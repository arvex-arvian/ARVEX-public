import os
import sys

import pytest

# --shard K/N (#2088). Loaded here, not with `-p` in addopts, so a bare `pytest` finds it before `pythonpath` applies.
# Every hook it defines must be named here, or pytest never calls it (#2140: the timing hooks were missed).
from tests.sharding import (
    pytest_addoption,  # noqa: F401
    pytest_collection_modifyitems,  # noqa: F401
    pytest_runtest_logreport,  # noqa: F401
    pytest_sessionfinish,  # noqa: F401
    pytest_terminal_summary,  # noqa: F401
)

# scripts/office-pc/office_push.py is imported as `office_push`, as the office scripts do (#2306). Appended, so it
# never shadows a module of the same name elsewhere.
_OFFICE_PC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "office-pc")
if _OFFICE_PC not in sys.path:
    sys.path.append(_OFFICE_PC)


@pytest.fixture
def office_hits():
    """What `_office_stays_live` caught in this test; a test that trips the guard on purpose clears it."""
    return []


@pytest.fixture(autouse=True)
def _office_stays_live(monkeypatch, office_hits):
    """No test writes under C:\\gitea or pushes to ntfy, so a test run on the office PC can't fake its health
    (#1572)."""
    from tests.office_live_guard import install

    install(monkeypatch, office_hits)
    yield
    if office_hits:
        pytest.fail(f"this test touched the live office (C:\\gitea or ntfy): {office_hits}", pytrace=False)


@pytest.fixture(autouse=True)
def _restore_environment():
    """load_env_file writes to os.environ; keep each test's changes to itself. The PC's own ARVEX_* variables are
    hidden too, as on CI: PRIVATE has ARVEX_DESK_URL as a user variable, and the desk tests then saw a bridge."""
    saved = dict(os.environ)
    for key in [k for k in os.environ if k.startswith("ARVEX_")]:
        del os.environ[key]
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(autouse=True)
def _no_real_port_holders(monkeypatch):
    """Start-up looks at who holds ARVEX's ports (#1097); tests never read the real PC's ports."""
    monkeypatch.setattr("arvex.ports.holder", lambda port, **_kwargs: None)


@pytest.fixture(autouse=True)
def _no_real_wake_show_settings(monkeypatch, tmp_path):
    """Start-up reads the saved wake show switch and ARVEX_SHOW_ROLE (#1961); no test sees this PC's own."""
    monkeypatch.setattr("arvex.skills._show_saved.SETTINGS_FILE", tmp_path / "room_show_saved.json")
    monkeypatch.delenv("ARVEX_SHOW_ROLE", raising=False)
    monkeypatch.setattr("arvex.skills._show_udp._SHARED", {})  # the PC's one link socket (#1944), per test


@pytest.fixture(autouse=True)
def _no_real_quick_listening_setting(monkeypatch, tmp_path):
    """Every Assistant reads the saved quick listening switch (#1980); no test reads or writes this PC's own."""
    monkeypatch.setattr("arvex.commands_quick.SETTING_PATH", tmp_path / "quick_listening.json")
    monkeypatch.delenv("ARVEX_QUICK_LISTENING", raising=False)


@pytest.fixture(autouse=True)
def _no_real_window_raising(monkeypatch, tmp_path):
    """The room show pins ARVEX's windows on top (#1976); no test touches this PC's real windows."""
    monkeypatch.setattr("arvex.skills.room_show.bring_to_front", lambda topmost: 0)
    monkeypatch.setattr("arvex.skills._predark.FLAG", tmp_path / "predark.flag")
    monkeypatch.setattr("arvex.skills._start_black.stop_file", lambda: tmp_path / "start_black.stop")
    monkeypatch.setattr("arvex.startup.show_start.WAIT", False)  # the start-up show waits for real windows (#1982)


@pytest.fixture(autouse=True)
def _no_real_sand_overlay(monkeypatch):
    """The room show's sand is a child process with topmost windows (#1719); no test starts the real one, even on
    a Windows PC whose saved wake show is on. Tests that play it pass a fake `spawn`."""
    async def refuse(argv):
        raise RuntimeError("tests never start the sand overlay")

    monkeypatch.setattr("arvex.skills._show_screens._spawn_child", refuse)


@pytest.fixture(autouse=True)
def _forget_last_opened_app():
    """The "app just opened" record is one per process; one test's open never decides the next test's typing."""
    from arvex import focus

    focus.recent.clear()
    yield
    focus.recent.clear()


@pytest.fixture(autouse=True)
def _forget_youtube_numbers():
    """The 10-minute YouTube numbers cache is one per process; one test's fake numbers never reach the next."""
    from arvex.youtube.analytics import CACHE

    CACHE.clear()
    yield
    CACHE.clear()


@pytest.fixture(autouse=True)
def _forget_secrets():
    """The redactor is one per process; a test's saved values never reach the next test."""
    from arvex.vault.redact import REDACTOR

    REDACTOR.clear()
    yield
    REDACTOR.clear()


@pytest.fixture(autouse=True)
def _keep_the_real_log_file(tmp_path, monkeypatch):
    """Tests that run main.main() set up logging; their lines go to a temporary file, never logs/arvex.log."""
    monkeypatch.setattr("arvex.console.log_file", lambda: tmp_path / "logs" / "arvex.log")
    yield
    import logging

    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_arvex_handler", False)]:
        root.removeHandler(handler)
        handler.close()


@pytest.fixture(autouse=True)
def _keep_the_real_usage_ledger(tmp_path, monkeypatch):
    """Brain calls in tests are counted in a temporary file, never data/usage.jsonl."""
    monkeypatch.setattr("arvex.usage.ledger.path", tmp_path / "data" / "usage.jsonl")


@pytest.fixture(autouse=True)
def _keep_the_real_push_log(tmp_path, monkeypatch):
    """Office pushes in tests are logged in a temporary folder that doesn't exist unless a test makes it, never in
    C:\\gitea\\log\\ntfy-sent.log, and no thread link is read from the real .env (#2306)."""
    import office_push

    monkeypatch.setattr(office_push, "SENT_LOG", tmp_path / "push-log" / "ntfy-sent.log")
    monkeypatch.setattr(office_push, "ENV_FILE", tmp_path / "no.env")


@pytest.fixture(autouse=True)
def _keep_the_real_glitch_list(tmp_path, monkeypatch):
    """Glitches seen in tests go to a temporary file, never data/glitches.jsonl, and no watcher outlives its test."""
    from arvex import glitches

    monkeypatch.setattr("arvex.glitches.DEFAULT_PATH", tmp_path / "data" / "glitches.jsonl")
    yield
    glitches.stop()


@pytest.fixture(autouse=True)
def _no_shared_work_brain(monkeypatch):
    """No test sees a work brain another test (or main) left behind (#964)."""
    monkeypatch.setattr("arvex.workbrain._current", None)


@pytest.fixture(autouse=True)
def _keep_the_real_brain_sources(tmp_path, monkeypatch):
    """Spoken source choices in tests are saved in a temporary file, never data/brain_sources.json."""
    monkeypatch.setattr("arvex.sources.DEFAULT_PATH", tmp_path / "data" / "brain_sources.json")
    monkeypatch.setattr("arvex.sources._current", None)


@pytest.fixture(autouse=True)
def _keep_the_real_env_file(tmp_path, monkeypatch):
    """"Use local first" in tests (#47) is saved in a temporary .env, never the real one, and the setting it puts
    into this run's environment is undone after each test."""
    monkeypatch.setattr("arvex.router.PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("ARVEX_LOCAL_FIRST", raising=False)


@pytest.fixture(autouse=True)
def _keep_the_real_reply_length(tmp_path, monkeypatch):
    """A spoken reply length in tests is saved in a temporary file, never data/reply_length.json."""
    monkeypatch.setattr("arvex.reply_length.DEFAULT_PATH", tmp_path / "data" / "reply_length.json")
    monkeypatch.setattr("arvex.reply_length._current", None)


@pytest.fixture(autouse=True)
def _keep_the_real_language(tmp_path, monkeypatch):
    """A spoken language in tests is saved in a temporary file, never data/language.json."""
    monkeypatch.setattr("arvex.language.DEFAULT_PATH", tmp_path / "data" / "language.json")
    monkeypatch.setattr("arvex.language._current", None)


@pytest.fixture(autouse=True)
def _private_lifeline(tmp_path, monkeypatch):
    """How ARVEX last ended (#979) is kept in data/lifeline.json; tests never write the real one."""
    from arvex import lifeline

    monkeypatch.setattr(lifeline, "EXIT_FILE", tmp_path / "lifeline.json")
    yield
    lifeline._exit_file.clear()
    lifeline._previous.clear()


@pytest.fixture(autouse=True)
def _private_desk_last(tmp_path, monkeypatch):
    """Where the desk was last sent (#1719) is kept in data/desk_last.json; tests never write the real one."""
    monkeypatch.setattr("arvex.skills._desk_last.LAST_FILE", tmp_path / "data" / "desk_last.json")


@pytest.fixture(autouse=True)
def _private_incidents(tmp_path, monkeypatch):
    """The incident log (#1450) is kept in data/incidents.jsonl; tests never write the real one."""
    monkeypatch.setattr("arvex.watch.incidents.DEFAULT_PATH", tmp_path / "data" / "incidents.jsonl")


@pytest.fixture(autouse=True)
def _private_wall_calibration(tmp_path, monkeypatch):
    """The wall touchscreen's calibration (#1946) is kept in data/wall_touch.json; tests never read or write it."""
    monkeypatch.setattr("arvex.wall_store.DEFAULT_PATH", tmp_path / "data" / "wall_touch.json")


@pytest.fixture(autouse=True)
def _keep_the_real_away_mode(tmp_path, monkeypatch):
    """Away mode in tests saves to a temporary file, never data/away_mode.json."""
    monkeypatch.setattr("arvex.skills.away_mode.DEFAULT_PATH", tmp_path / "data" / "away_mode.json")


@pytest.fixture(autouse=True)
def _no_real_runner_pauses(tmp_path, monkeypatch):
    """PRIVATE's runner pause report (#1665): no test reads this PC's data/runner_pauses.json or PRIVATE's own
    private_pause_state.json, so a real pause can't hide a test's offline runner."""
    monkeypatch.setattr("arvex.watch.runner_report.DEFAULT_PATH", tmp_path / "data" / "runner_pauses.json")
    monkeypatch.setattr("scripts.rc_beat_post.PAUSE_STATE", tmp_path / "private_pause_state.json")
    if "private_report" in sys.modules:  # the office-pc copy, imported by runner_guard.py and guard_rows.py
        monkeypatch.setattr(sys.modules["private_report"], "REPORT", tmp_path / "data" / "runner_pauses.json")


@pytest.fixture(autouse=True)
def _no_real_watch_feed(monkeypatch):
    """Loading every skill on the office PC never starts a real HQ WATCH feed (#1504); its own tests turn it on."""
    monkeypatch.setenv("ARVEX_WATCH_FEED", "0")

    def no_start(out):
        raise AssertionError("a test tried to start the real watch feed")

    monkeypatch.setattr("arvex.skills.watch_feed.start_feed", no_start)
