import wave

import numpy as np
import pytest

from arvex import main, voiceid
from arvex.startup import serving
from arvex.voiceid import VoiceIdError, delete_voice, enrol_voice


class FakeVerifier:
    def __init__(self, value=1.0):
        self.value = value
        self.calls = 0

    def embed(self, audio, sr=16000):
        self.calls += 1
        vec = np.zeros(192, dtype=np.float32)
        vec[0], vec[1] = 1.0, self.value
        return vec


def make_wav(path, seconds=4.0, rate=16000, channels=1, width=2, amplitude=0.3):
    t = np.arange(int(seconds * rate)) / rate
    tone = amplitude * np.sin(2 * np.pi * 220 * t)
    data = (np.repeat(tone[:, None], channels, axis=1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(data.tobytes() if width == 2 else (data[:, :] >> 8).astype("i1").tobytes())
    return path


def test_enrol_writes_embedding_and_recording(tmp_path):
    result = enrol_voice(make_wav(tmp_path / "a.wav"), tmp_path / "voice", FakeVerifier())
    folder = tmp_path / "voice" / "dilshan"
    assert result.replaced is False
    assert result.seconds == pytest.approx(4.0)
    vec = np.load(folder / "embedding.npy")
    assert vec.dtype == np.float32 and vec.shape == (192,)
    assert np.linalg.norm(vec) == pytest.approx(1.0)
    with wave.open(str(folder / "enrolment.wav")) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
    assert sorted(p.name for p in folder.iterdir()) == ["embedding.npy", "enrolment.wav"]


def test_re_enrol_replaces_the_voiceprint(tmp_path):
    wav, voice = make_wav(tmp_path / "a.wav"), tmp_path / "voice"
    enrol_voice(wav, voice, FakeVerifier(1.0))
    first = np.load(voice / "dilshan" / "embedding.npy")
    result = enrol_voice(wav, voice, FakeVerifier(3.0))
    assert result.replaced is True
    assert not np.allclose(first, np.load(voice / "dilshan" / "embedding.npy"))


def test_stereo_and_other_rates_are_accepted(tmp_path):
    wav = make_wav(tmp_path / "s.wav", rate=44100, channels=2)
    assert enrol_voice(wav, tmp_path / "voice", FakeVerifier()).seconds == pytest.approx(4.0, abs=0.01)


def test_short_clip_is_refused_and_nothing_is_written(tmp_path):
    verifier = FakeVerifier()
    with pytest.raises(VoiceIdError, match="at least 3 s"):
        enrol_voice(make_wav(tmp_path / "s.wav", seconds=1.0), tmp_path / "voice", verifier)
    assert verifier.calls == 0
    assert not (tmp_path / "voice").exists()


def test_silent_clip_is_refused(tmp_path):
    with pytest.raises(VoiceIdError, match="silent"):
        enrol_voice(make_wav(tmp_path / "q.wav", amplitude=0.0), tmp_path / "voice", FakeVerifier())
    assert not (tmp_path / "voice").exists()


def test_bad_files_give_a_clear_error(tmp_path):
    text = tmp_path / "fake.wav"
    text.write_text("not audio")
    empty = make_wav(tmp_path / "empty.wav", seconds=0.0)
    for bad in (tmp_path / "missing.wav", text, tmp_path, empty):
        with pytest.raises(VoiceIdError):
            enrol_voice(bad, tmp_path / "voice", FakeVerifier())
    with pytest.raises(VoiceIdError, match="16-bit"):
        enrol_voice(make_wav(tmp_path / "8.wav", width=1), tmp_path / "voice", FakeVerifier())
    assert not (tmp_path / "voice").exists()


def test_failing_embedder_keeps_the_old_voiceprint(tmp_path):
    wav, voice = make_wav(tmp_path / "a.wav"), tmp_path / "voice"
    enrol_voice(wav, voice, FakeVerifier())
    before = (voice / "dilshan" / "embedding.npy").read_bytes()

    class Broken:
        def embed(self, audio, sr=16000):
            raise RuntimeError("secret detail")

    with pytest.raises(VoiceIdError) as info:
        enrol_voice(wav, voice, Broken())
    assert "secret detail" not in str(info.value)
    assert (voice / "dilshan" / "embedding.npy").read_bytes() == before


def test_delete_removes_everything(tmp_path):
    voice = tmp_path / "voice"
    enrol_voice(make_wav(tmp_path / "a.wav"), voice, FakeVerifier())
    assert delete_voice(voice) is True
    assert not (voice / "dilshan").exists()


def test_delete_with_nothing_enrolled_is_a_no_op(tmp_path):
    assert delete_voice(tmp_path / "voice") is False


def test_profile_names_cannot_escape_the_folder(tmp_path):
    for name in ("../evil", "a/b", "", "Dilshan"):
        with pytest.raises(VoiceIdError):
            delete_voice(tmp_path, name)
        with pytest.raises(VoiceIdError):
            enrol_voice(make_wav(tmp_path / "a.wav"), tmp_path / "v", FakeVerifier(), name)


def test_cli_enrol_replace_and_delete(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARVEX_VOICE_DIR", str(tmp_path / "voice"))
    monkeypatch.setattr(serving, "EcapaVerifier",lambda model_dir: FakeVerifier())
    wav = str(make_wav(tmp_path / "a.wav"))
    assert main.main(["--enroll-voice", wav]) == 0
    assert "Voiceprint saved." in capsys.readouterr().out
    assert main.main(["--enroll-voice", wav]) == 0
    assert "Voiceprint replaced." in capsys.readouterr().out
    assert main.main(["--delete-voice"]) == 0
    assert "deleted, including the stored recording" in capsys.readouterr().out
    assert main.main(["--delete-voice"]) == 0
    assert "Nothing to delete" in capsys.readouterr().out


def test_cli_errors_have_no_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARVEX_VOICE_DIR", str(tmp_path / "voice"))
    assert main.main(["--enroll-voice", str(tmp_path / "nope.wav")]) == 2
    assert "WAV" in capsys.readouterr().err


def test_missing_model_packages_give_a_message(tmp_path, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "speechbrain", None)
    monkeypatch.setitem(__import__("sys").modules, "speechbrain.inference.speaker", None)
    with pytest.raises(VoiceIdError, match="extra packages"):
        voiceid.EcapaVerifier(tmp_path).embed(np.zeros(16000, dtype=np.float32))


def test_voice_dir_setting(tmp_path, monkeypatch):
    from arvex.config import DEFAULT_VOICE_DIR, Settings

    monkeypatch.delenv("ARVEX_VOICE_DIR", raising=False)
    assert Settings.from_env(tmp_path / "none.env").voice_dir == DEFAULT_VOICE_DIR
    monkeypatch.setenv("ARVEX_VOICE_DIR", str(tmp_path / "v"))
    assert Settings.from_env(tmp_path / "none.env").voice_dir == tmp_path / "v"
