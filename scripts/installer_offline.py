"""The offline installer's pieces (#92), for scripts/build_installer.py: the installers, wheels and models it adds
to the stage, and the size check. build_installer.py re-exports these names.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The offline installer (#92).
OFFLINE_MODEL = "qwen2.5:3b"  # the same default as scripts/setup-local-brain.bat
OFFLINE_WHISPER = "small.en"  # ARVEX_WHISPER_MODEL's default
SIZE_LIMIT = 4_000_000_000  # Inno Setup's one-file limit is about 4.2 GB; stop a little before it
THIRD_PARTY = """Bundled in ARVEX's offline installer, each under its own licence:
- Python 3.12: PSF License, https://docs.python.org/3/license.html
- The Python packages in offline/wheels: the licence inside each wheel
- Ollama: MIT, https://github.com/ollama/ollama/blob/main/LICENSE
- qwen2.5:3b: Qwen Research License, https://huggingface.co/Qwen/Qwen2.5-3B-Instruct/blob/main/LICENSE
  (fine on your own PC; read it before sharing this installer with anyone)
- faster-whisper small.en: MIT, https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE
- Kokoro: Apache-2.0, https://huggingface.co/hexgrad/Kokoro-82M
"""


def _offline_bundle():
    """scripts/offline_bundle.py, which setup also runs on the new PC."""
    spec = importlib.util.spec_from_file_location("offline_bundle", ROOT / "scripts" / "offline_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _arvex_audio():
    """ARVEX's own stt and tts modules: the offline build runs in ARVEX's environment."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from arvex import stt, tts

    return stt, tts


def _one(inputs: Path, pattern: str, where: str) -> Path:
    found = sorted(inputs.glob(pattern))
    if not found:
        raise SystemExit(f"The offline installer needs {pattern} in {inputs}. Download it from {where}")
    return found[-1]


def stage_offline(stage_dir: Path, inputs: Path, ollama_store: Path, whisper_dir: Path | None = None,
                  collect_wheels=None, kokoro_dir: Path = ROOT / "models" / "kokoro") -> int:
    """Add the offline pieces to an app stage: stage/offline (installers, wheels, the brain's model) and
    stage/models (hearing and voice, where ARVEX loads them). Returns the stage's size in bytes."""
    if not (stage_dir / "scripts" / "offline_bundle.py").is_file():  # setup -Offline runs it on the new PC
        raise SystemExit("The offline installer would be missing scripts/offline_bundle.py")
    bundle = _offline_bundle()
    stt, tts = _arvex_audio()
    offline = stage_dir / "offline"
    offline.mkdir(parents=True, exist_ok=True)
    for pattern, where in (("python-3.12.*-amd64.exe", "https://www.python.org/downloads/windows/"),
                           ("OllamaSetup.exe", "https://ollama.com/download/windows")):
        source = _one(inputs, pattern, where)
        shutil.copyfile(source, offline / source.name)
    (collect_wheels or bundle.collect_wheels)(stage_dir / "requirements.lock", offline / "wheels")
    bundle.collect_ollama_model(ollama_store, OFFLINE_MODEL, offline / "ollama")
    # Outside offline\, which setup deletes: the licences stay with the installed models.
    (stage_dir / "licenses").mkdir(exist_ok=True)
    (stage_dir / "licenses" / "THIRD-PARTY-OFFLINE.txt").write_text(THIRD_PARTY, encoding="utf-8")

    whisper = whisper_dir or stt.cached_model_dir(OFFLINE_WHISPER)
    if whisper is None or not (whisper / "model.bin").is_file():
        raise SystemExit(f"The speech-to-text model {OFFLINE_WHISPER} isn't on this PC. Run ARVEX once (it "
                         "downloads it), or pass --whisper-dir.")
    target = stage_dir / "models" / "whisper" / OFFLINE_WHISPER
    target.mkdir(parents=True, exist_ok=True)
    for file in whisper.iterdir():
        if file.is_file():  # the cache links to its blobs: copy what the links point at
            shutil.copyfile(file.resolve(), target / file.name)

    voice = stage_dir / "models" / "kokoro"
    voice.mkdir(parents=True, exist_ok=True)
    for name in tts.KOKORO_FILES:  # not the 325 MB full-quality file: the small one is enough offline
        if (kokoro_dir / name).is_file():
            shutil.copyfile(kokoro_dir / name, voice / name)
    # Checks the copies' checksums and downloads any that are missing or wrong.
    tts.download_local_voice(voice, hashes={n: tts.KOKORO_SHA256[n] for n in tts.KOKORO_FILES})
    return bundle.stage_size(stage_dir)


def check_size(size: int, span: bool, limit: int = SIZE_LIMIT) -> None:
    """Stop before Inno Setup does, with a message that says what to do."""
    if size > limit and not span:
        raise SystemExit(f"The offline installer would be {size / 1e9:.2f} GB, more than fits in one setup file "
                         f"({limit / 1e9:.1f} GB here). Build it again with --span: that makes the .exe plus "
                         ".bin files, which must stay together in one folder.")
