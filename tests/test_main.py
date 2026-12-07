import asyncio
import io
import sys
from pathlib import Path

import pytest

from arvex import config, launcher, main
from arvex.main import parse_args
from arvex.startup import checks, faces


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch, tmp_path):
    # Keep a developer's real .env out of these tests.
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)


def test_parse_args_flags():
    args = parse_args(["--no-mic", "--windowed", "--debug"])
    assert args.no_mic and args.windowed and args.debug
    assert not args.check and not args.no_wake


def test_window_args_open_arvex_own_window():
    args = launcher.window_args("http://127.0.0.1:8765/")
    assert args[:3] == [sys.executable, "-m", "arvex.appwindow"]
    assert args[args.index("--url") + 1] == "http://127.0.0.1:8765/"
    assert args[args.index("--title") + 1] == "ARVEX"
    assert "--windowed" not in args and "--side" not in args
    assert "--windowed" in launcher.window_args("http://x/", fullscreen=False)


class FakeProc:
    def __init__(self, code=0):
        self.code = code

    def wait(self):
        return self.code


def test_open_face_starts_an_app_window(monkeypatch):
    launched = []
    monkeypatch.setattr(launcher, "webview_installed", lambda: True)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda cmd, **kw: launched.append(cmd) or FakeProc())
    launcher.open_face("http://127.0.0.1:8765/", fullscreen=False)
    assert launched[0][:3] == [sys.executable, "-m", "arvex.appwindow"] and "--windowed" in launched[0]


def test_no_browser_fallback_without_pywebview(monkeypatch, caplog):
    launched = []
    monkeypatch.setattr(launcher, "webview_installed", lambda: False)
    monkeypatch.setattr(launcher, "_warned", False)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda cmd, **kw: launched.append(cmd))
    with caplog.at_level("ERROR"):
        launcher.open_face("http://127.0.0.1:8765/")
        assert launcher.open_window("http://x/") is None
    assert launched == []
    assert sum("setup.bat" in r.getMessage() for r in caplog.records) == 1  # said once, not per screen


def test_a_window_that_cant_start_is_logged(monkeypatch, caplog):
    from arvex.appwindow import EXIT_NO_WEBVIEW

    monkeypatch.setattr(launcher, "webview_installed", lambda: True)
    with caplog.at_level("ERROR"):
        launcher._log_if_it_cant_start(FakeProc(EXIT_NO_WEBVIEW), "ARVEX")
        launcher._log_if_it_cant_start(FakeProc(1), "ARVEX screen 4")  # closed by ARVEX: not an error
    assert [r.getMessage() for r in caplog.records] == [
        "ARVEX's window \"ARVEX\" couldn't open. The console line above says why."]


def test_bad_setting_exits_with_a_message(monkeypatch, caplog):
    monkeypatch.setenv("ARVEX_PORT", "not-a-number")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert main.main([]) == 1
    assert "ARVEX_PORT" in caplog.text


def test_missing_key_exits_with_a_message(monkeypatch, caplog):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert main.main([]) == 1
    assert "ANTHROPIC_API_KEY" in caplog.text


def test_list_mics_without_audio_library_exits_with_a_message(monkeypatch, caplog):
    def broken():
        raise OSError("PortAudio library not found")

    monkeypatch.setattr(main, "list_input_devices", broken)
    assert main.main(["--list-mics"]) == 1
    assert "Couldn't list microphones" in caplog.text


def test_busy_port_exits_with_a_message(monkeypatch, caplog):
    import socket

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        monkeypatch.setenv("ARVEX_PORT", str(busy.getsockname()[1]))
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        assert main.main(["--no-mic", "--no-browser"]) == 1
    assert "already running" in caplog.text


def test_demo_needs_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    started = []

    async def fake_demo(settings, args):
        started.append(args.demo)

    monkeypatch.setattr(main, "serve_demo", fake_demo)
    assert main.main(["--demo"]) == 0
    assert started == [True]


async def test_demo_serves_the_face_and_opens_it_in_demo_mode(monkeypatch, unused_tcp_port):
    import asyncio
    import contextlib

    import aiohttp

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("ARVEX_PORT", str(unused_tcp_port))
    opened = []
    monkeypatch.setattr(faces, "open_face", lambda url, fullscreen, **_: opened.append(url))
    monkeypatch.setattr(faces, "list_monitors", lambda: [])  # a multi-screen PC would add black screens
    settings = config.Settings.from_env()
    task = asyncio.create_task(main.serve_demo(settings, parse_args(["--demo"])))
    try:
        for _ in range(50):
            if opened:
                break
            await asyncio.sleep(0.02)
        assert opened == [f"http://127.0.0.1:{unused_tcp_port}/?demo"]
        async with aiohttp.ClientSession() as session, session.get(opened[0]) as resp:
            assert resp.status == 200
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


class FlakyTranscriber:
    def __init__(self, failures, warm_up_error=None):
        self.failures = failures
        self.calls = 0
        self.warm_ups = 0
        self.warm_up_error = warm_up_error

    def load(self):
        self.calls += 1
        if self.calls <= self.failures:
            raise ConnectionError("Server disconnected")

    def warm_up(self):
        self.warm_ups += 1
        if self.warm_up_error:
            raise self.warm_up_error


async def test_speech_model_load_retries_after_a_network_error():
    transcriber = FlakyTranscriber(failures=1)
    await main.load_speech_model(transcriber, delays=(0, 0))
    assert transcriber.calls == 2 and transcriber.warm_ups == 1


async def test_a_failing_warm_up_still_lets_loading_succeed():
    transcriber = FlakyTranscriber(failures=0, warm_up_error=RuntimeError("boom"))
    await main.load_speech_model(transcriber, delays=(0,))
    assert transcriber.calls == 1 and transcriber.warm_ups == 1


async def test_a_slow_warm_up_doesnt_hold_up_start(monkeypatch, caplog):
    import threading

    release = threading.Event()
    transcriber = FlakyTranscriber(failures=0)
    transcriber.warm_up = lambda: release.wait(5)
    monkeypatch.setattr(checks, "WARM_UP_TIMEOUT", 0.05)
    try:
        await asyncio.wait_for(main.load_speech_model(transcriber, delays=(0,)), 2)
    finally:
        release.set()
    assert "warm-up is taking over" in caplog.text and "Couldn't warm up" not in caplog.text


async def test_load_can_skip_the_warm_up():
    transcriber = FlakyTranscriber(failures=0)
    await main.load_speech_model(transcriber, delays=(0,), warm=False)
    assert transcriber.warm_ups == 0


async def test_speech_model_load_gives_up_after_the_last_try():
    transcriber = FlakyTranscriber(failures=99)
    with pytest.raises(ConnectionError):
        await main.load_speech_model(transcriber, delays=(0, 0))
    assert transcriber.calls == 3


async def test_face_reconnected_sees_an_open_face():
    from arvex.hub import UIHub

    hub = UIHub()
    hub.add_client(object())
    assert await main.face_reconnected(hub, since=0.0, grace=0.0)


async def test_face_reconnected_gives_up_when_no_face_is_open():
    import asyncio

    from arvex.hub import UIHub

    loop = asyncio.get_running_loop()
    assert not await main.face_reconnected(UIHub(), since=loop.time(), grace=0.3)


async def test_face_reconnected_sees_a_face_that_connects_while_waiting():
    import asyncio

    from arvex.hub import UIHub

    hub = UIHub()
    loop = asyncio.get_running_loop()
    loop.call_later(0.1, hub.add_client, object())
    assert await main.face_reconnected(hub, since=loop.time(), grace=5.0)


async def test_startup_warns_about_a_silent_mic(monkeypatch, caplog):
    from arvex.audio import MicCheck

    monkeypatch.setattr(checks, "check_mic", lambda device: MicCheck("Headset", 0.0, [(3, "Microphone Array")]))
    await main.warn_if_mic_silent(None)
    assert "isn't picking up any sound" in caplog.text and "ARVEX_MIC_DEVICE=3" in caplog.text
    assert "scripts\\run.bat" in caplog.text


async def test_startup_mic_check_failure_is_quiet(monkeypatch, caplog):
    def broken(device):
        raise OSError("no PortAudio")

    monkeypatch.setattr(checks, "check_mic", broken)
    await main.warn_if_mic_silent(None)
    assert "isn't picking up" not in caplog.text


def settings_with(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return config.Settings.from_env()


def test_voice_choice_follows_arvex_tts(monkeypatch, tmp_path):
    from arvex.tts import KOKORO_FILES, EdgeSynthesizer, FallbackSynthesizer, KokoroSynthesizer

    voice_dir = tmp_path / "voice"
    auto = settings_with(monkeypatch, ARVEX_TTS="auto", ARVEX_LOCAL_VOICE_DIR=str(voice_dir))
    assert isinstance(main.build_stock_synthesizer(auto), EdgeSynthesizer)  # nothing downloaded yet
    voice_dir.mkdir()
    for name in KOKORO_FILES:
        (voice_dir / name).write_bytes(b"model")
    fallback = main.build_stock_synthesizer(auto)
    assert isinstance(fallback, FallbackSynthesizer) and fallback.backup.voice == "bm_george"
    assert main.local_voice_of(fallback) is fallback.backup
    local = main.build_stock_synthesizer(settings_with(monkeypatch, ARVEX_TTS="LOCAL", ARVEX_LOCAL_VOICE="bm_lewis",
                                                       ARVEX_LOCAL_VOICE_DIR=str(voice_dir)))
    assert isinstance(local, KokoroSynthesizer) and local.voice == "bm_lewis"
    # Not downloaded yet: the online voice talks meanwhile instead of every sentence failing.
    not_yet = settings_with(monkeypatch, ARVEX_TTS="local", ARVEX_LOCAL_VOICE_DIR=str(tmp_path / "empty"))
    assert isinstance(main.build_stock_synthesizer(not_yet), EdgeSynthesizer)
    assert isinstance(main.build_stock_synthesizer(settings_with(monkeypatch, ARVEX_TTS="edge")), EdgeSynthesizer)
    # The spoken-reply voice wraps the same chain, so the backup voice is still found behind the selector.
    assert main.local_voice_of(main.build_synthesizer(auto)) is not None


def test_bad_tts_setting_is_refused(monkeypatch):
    with pytest.raises(ValueError, match="ARVEX_TTS"):
        settings_with(monkeypatch, ARVEX_TTS="piper")


def test_download_voice_flag(monkeypatch):
    got = []
    monkeypatch.setattr(main, "download_local_voice", got.append)
    assert main.main(["--download-voice"]) == 0
    assert got == [config.PROJECT_ROOT / "models" / "kokoro"]


def test_failed_voice_download_says_what_to_do(monkeypatch, caplog):
    def broken(model_dir):
        raise OSError("no internet")

    monkeypatch.setattr(main, "download_local_voice", broken)
    assert main.main(["--download-voice"]) == 1
    assert "run the same command again" in caplog.text


def test_relative_local_voice_dir_is_inside_the_arvex_folder(monkeypatch):
    settings = settings_with(monkeypatch, ARVEX_LOCAL_VOICE_DIR="voices")
    assert settings.local_voice_dir == config.PROJECT_ROOT / "voices"


class _Clients:
    def __init__(self) -> None:
        self.has_clients = False


class _SideScreens:
    def __init__(self) -> None:
        self.windows = ["4", "3", "1"]
        self.closed = 0

    def close(self) -> None:
        self.closed += 1
        self.windows = []


async def test_closing_the_face_closes_the_side_screens():
    from arvex.main import close_screens_when_face_closes

    hub, screens = _Clients(), _SideScreens()
    watch = asyncio.create_task(close_screens_when_face_closes(hub, screens, grace=0.1, poll=0.01))
    try:
        await asyncio.sleep(0.2)
        assert screens.closed == 0  # the face hasn't opened yet: nothing to close for
        hub.has_clients = True
        await asyncio.sleep(0.05)
        hub.has_clients = False  # a quick reload comes back in time
        await asyncio.sleep(0.03)
        hub.has_clients = True
        await asyncio.sleep(0.2)
        assert screens.closed == 0
        hub.has_clients = False  # closed for good
        await asyncio.sleep(0.3)
        assert screens.closed == 1 and screens.windows == []
    finally:
        watch.cancel()


def test_the_tests_never_write_the_real_log_file(tmp_path):
    from arvex import console

    path = console.setup_logging(stream=io.StringIO())
    try:
        real = Path(__file__).resolve().parents[1] / "logs" / "arvex.log"
        assert path is not None and path != real and path.parent.parent == tmp_path
    finally:
        console.setup_logging(stream=io.StringIO(), log_path=tmp_path / "other.log")


def test_debug_shows_and_logs_the_face_frame_rate(monkeypatch):
    opened = []
    monkeypatch.setattr(faces, "open_face", lambda url, **kw: opened.append(url))
    screens = main.build_screens(config.Settings.from_env())
    monkeypatch.setattr(screens, "start", lambda: None)
    main.open_face_on_screens(config.Settings.from_env(), screens, True, fps=True)
    main.open_face_on_screens(config.Settings.from_env(), screens, True)
    assert opened[0].endswith("?fps") and "fps" not in opened[1]


def test_face_frame_rate_is_logged(caplog):
    from arvex.assistant import log_face_speed

    with caplog.at_level("DEBUG"):
        log_face_speed({"type": "fps", "fps": 58.6, "slowest": 31, "quality": 1, "gpu": True, "face": "contour"})
        log_face_speed({"type": "fps", "fps": "fast"})  # not a number: ignored
        log_face_speed({"type": "fps", "fps": 10**400})  # too big for a float: ignored
        log_face_speed({"type": "fps", "fps": 30, "face": "<b>x</b>"})
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["Face: 59 fps, slowest frame 31 ms, quality step 1, graphics chip, design contour",
                     "Face: 30 fps, slowest frame ? ms, quality step ?, 2D canvas, design ?"]


def test_a_face_stall_is_logged_at_once(caplog):
    from arvex.assistant import log_face_speed

    with caplog.at_level("INFO"):
        log_face_speed({"type": "fps", "stall": 4400, "held": True, "sandWait": False, "at": 1})
        log_face_speed({"type": "fps", "stall": 650.4})
    assert [r.getMessage() for r in caplog.records] == ["Face: a frame took 4400 ms (waiting for the sand)",
                                                        "Face: a frame took 650 ms (showing)"]


def test_an_unhandled_error_is_recorded_as_a_crash_and_a_normal_end_as_a_quit(monkeypatch):
    from arvex import lifeline

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(main, "watch_exit", lambda crash_file: lifeline._exit_file.__setitem__(
        slice(None), [lifeline.EXIT_FILE]))

    async def boom(settings, args):
        raise RuntimeError("bug")

    monkeypatch.setattr(main, "serve_demo", boom)
    with pytest.raises(RuntimeError):
        main.main(["--demo"])
    assert lifeline.last_exit(booted=0) == lifeline.CRASHED

    async def fine(settings, args):
        return None

    monkeypatch.setattr(main, "serve_demo", fine)
    assert main.main(["--demo"]) == 0
    assert lifeline.last_exit(booted=0) == lifeline.QUIT
    assert lifeline.stopped_by_owner(booted=0)


def test_a_startup_error_is_a_quit_but_not_dilshans_own_stop(monkeypatch):
    """#1579: a busy port stops ARVEX; the down-watch must still tell Dilshan it's down."""
    from arvex import lifeline

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(main, "watch_exit", lambda crash_file: lifeline._exit_file.__setitem__(
        slice(None), [lifeline.EXIT_FILE]))

    async def busy(settings, args):
        raise main.StartupError("Couldn't open the port")

    monkeypatch.setattr(main, "serve_demo", busy)
    assert main.main(["--demo"]) == 1
    assert lifeline.last_exit(booted=0) == lifeline.QUIT  # the lifeguard still never restarts it
    assert not lifeline.stopped_by_owner(booted=0)
