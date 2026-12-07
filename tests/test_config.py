from pathlib import Path

import pytest

from arvex.config import Settings, load_env_file


def test_notes_settings_default(monkeypatch, tmp_path):
    for key in ("ARVEX_NOTES_SOURCE", "ARVEX_NOTES_LOOPBACK_DEVICE", "ARVEX_NOTES_KEEP_AUDIO"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings.from_env(tmp_path / "missing.env")
    assert (settings.notes_source, settings.notes_loopback_device, settings.notes_keep_audio) == ("both", None, False)


@pytest.mark.parametrize("value", ["mic", "pc", "both"])
def test_notes_source_accepts_the_three_values(monkeypatch, tmp_path, value):
    monkeypatch.setenv("ARVEX_NOTES_SOURCE", value.upper())
    assert Settings.from_env(tmp_path / "missing.env").notes_source == value


def test_invalid_notes_source_falls_back_to_both_with_one_warning(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("ARVEX_NOTES_SOURCE", "speakers")
    assert Settings.from_env(tmp_path / "missing.env").notes_source == "both"
    assert caplog.text.count("ARVEX_NOTES_SOURCE") == 1


def test_notes_keep_audio_and_loopback_device(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_NOTES_KEEP_AUDIO", "1")
    monkeypatch.setenv("ARVEX_NOTES_LOOPBACK_DEVICE", "Headset")
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.notes_keep_audio is True and settings.notes_loopback_device == "Headset"


def test_notes_settings_are_listed_in_env_example():
    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    for key in ("ARVEX_NOTES_SOURCE", "ARVEX_NOTES_LOOPBACK_DEVICE", "ARVEX_NOTES_KEEP_AUDIO"):
        assert f"\n{key}=" in text


def test_defaults(monkeypatch, tmp_path):
    for key in ["ANTHROPIC_API_KEY", "ARVEX_MODEL", "ARVEX_VOICE", "ARVEX_PORT", "ARVEX_MIC_DEVICE", "ARVEX_FACE"]:
        monkeypatch.delenv(key, raising=False)
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.model == "claude-sonnet-5-5"
    assert settings.voice == "en-GB-RyanNeural"
    assert settings.host == "127.0.0.1"
    assert settings.mic_device is None
    assert settings.ui_url == "http://127.0.0.1:8765/"
    assert settings.face == "contour"


def test_face_design_setting(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_FACE", "Hologram")
    assert Settings.from_env(tmp_path / "missing.env").face == "hologram"


def test_env_file_does_not_override_real_environment(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nANTHROPIC_API_KEY='sk-test'\nexport ARVEX_PORT=9000  # note\nARVEX_VOICE=en-GB-ThomasNeural\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ARVEX_PORT", raising=False)
    monkeypatch.setenv("ARVEX_VOICE", "en-GB-RyanNeural")
    load_env_file(env)
    settings = Settings.from_env(env)
    assert settings.anthropic_api_key == "sk-test"
    assert settings.port == 9000
    assert settings.voice == "en-GB-RyanNeural"


def test_bool_parsing(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_WAKE_ENABLED", "no")
    monkeypatch.setenv("ARVEX_FULLSCREEN", "1")
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.wake_enabled is False
    assert settings.fullscreen is True


def test_env_file_with_bom_and_quoted_comment(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_bytes(b"\xef\xbb\xbfANTHROPIC_API_KEY=sk-bom\nARVEX_USER_NAME=\"Arvian Dad\"  # who\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # empty counts as unset
    monkeypatch.delenv("ARVEX_USER_NAME", raising=False)
    settings = Settings.from_env(env)
    assert settings.anthropic_api_key == "sk-bom"
    assert settings.user_name == "Arvian Dad"


def test_api_key_is_hidden_from_repr(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    assert "sk-secret" not in repr(Settings.from_env(tmp_path / "missing.env"))


@pytest.mark.parametrize("name, value, message", [
    ("ARVEX_HOST", "0.0.0.0", "ARVEX_HOST"),
    ("ARVEX_PORT", "8765.9", "whole number"),
    ("ARVEX_PORT", "70000", "between 1 and 65535"),
    ("ARVEX_EFFORT", "turbo", "ARVEX_EFFORT"),
    ("ARVEX_FACE", "smiley", "ARVEX_FACE"),
    ("ARVEX_CONSOLE_SCREEN", "left", "ARVEX_CONSOLE_SCREEN"),
    ("ARVEX_SILENCE_SECONDS", "-1", "negative"),
    ("ARVEX_VAD_THRESHOLD", "abc", "must be a number"),
])
def test_invalid_settings_fail_clearly(monkeypatch, tmp_path, name, value, message):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        Settings.from_env(tmp_path / "missing.env")


def test_whisper_threads_default_is_capped_by_the_cores(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_WHISPER_THREADS", raising=False)
    monkeypatch.setattr("arvex.config.os.cpu_count", lambda: 4)
    assert Settings.from_env(tmp_path / "missing.env").whisper_threads == 4
    monkeypatch.setattr("arvex.config.os.cpu_count", lambda: 32)
    assert Settings.from_env(tmp_path / "missing.env").whisper_threads == 8


@pytest.mark.parametrize("value,expected", [("6", 6), ("0", 0), ("-3", 0)])
def test_whisper_threads_setting_is_clamped_at_zero(monkeypatch, tmp_path, value, expected):
    monkeypatch.setenv("ARVEX_WHISPER_THREADS", value)
    assert Settings.from_env(tmp_path / "missing.env").whisper_threads == expected
