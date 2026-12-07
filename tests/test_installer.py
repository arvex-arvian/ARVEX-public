"""The one-click Windows installer (#332): what goes in, and the Inno Setup script's promises.

Inno Setup only runs on Windows, so these tests check the staging step and read the script.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ISS = (ROOT / "installer" / "arvex.iss").read_text(encoding="utf-8")


def load_builder():
    spec = importlib.util.spec_from_file_location("build_installer", ROOT / "scripts" / "build_installer.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_installer"] = module
    spec.loader.exec_module(module)
    return module


builder = load_builder()


def test_stage_keeps_the_app_and_leaves_out_developer_files(tmp_path):
    files = builder.stage(tmp_path / "stage")
    staged = {p.relative_to(tmp_path / "stage").as_posix() for p in (tmp_path / "stage").rglob("*") if p.is_file()}
    assert {"arvex/__main__.py", "requirements.txt", "requirements.lock", ".env.example", "scripts/setup.ps1",
            "scripts/run.bat", "LICENSE"} <= staged
    assert any(p.startswith("web/") for p in staged)
    assert not any(p.startswith(("tests/", ".github/", ".claude/", "prototypes/", "dilshans-requests/"))
                   for p in staged)
    assert ".env" not in staged and "requirements-dev.txt" not in staged
    assert len(files) == len(staged)


def test_wanted_never_takes_secrets():
    assert not builder.wanted(".env")
    assert not builder.wanted("sub/.env.local")
    assert builder.wanted(".env.example")
    assert builder.wanted("arvex/brain.py")
    assert not builder.wanted("tests/test_brain.py")


def test_stage_refuses_when_a_required_file_is_missing(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "README.md").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        builder.stage(tmp_path / "out", root=tmp_path / "src", files=["README.md"])


def test_version_comes_from_pyproject(tmp_path):
    assert re.fullmatch(r"\d+\.\d+\.\d+", builder.version())
    bad = tmp_path / "pyproject.toml"
    bad.write_text('version = "soon"\n', encoding="utf-8")
    with pytest.raises(SystemExit):
        builder.version(bad)


def test_iscc_command_passes_version_and_stage(tmp_path):
    cmd = builder.iscc_command("ISCC.exe", "1.2.3", tmp_path)
    assert cmd[0] == "ISCC.exe" and "/DAppVersion=1.2.3" in cmd and f"/DStageDir={tmp_path.resolve()}" in cmd
    assert cmd[-1].endswith("arvex.iss")


def test_find_iscc(tmp_path, monkeypatch):
    monkeypatch.setattr(builder.shutil, "which", lambda name: None)
    assert builder.find_iscc({}) is None
    exe = tmp_path / "Inno Setup 6" / "ISCC.exe"
    exe.parent.mkdir()
    exe.write_text("", encoding="utf-8")
    assert builder.find_iscc({"ProgramFiles(x86)": str(tmp_path)}) == str(exe)
    assert builder.find_iscc({"ISCC": str(exe)}) == str(exe)


def test_main_without_inno_setup_says_how_to_get_it(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(builder, "BUILD", tmp_path)
    monkeypatch.setattr(builder, "find_iscc", lambda env=None: None)
    assert builder.main([]) == 1
    assert "winget install -e --id JRSoftware.InnoSetup" in capsys.readouterr().err


def test_stage_leaves_out_a_tracked_env_file(tmp_path):
    # Even if someone commits .env by mistake, its key never goes into the installer the release ships (#93).
    src = tmp_path / "src"
    for path in builder.REQUIRED[:-1] + ("web/index.html", ".env", "arvex/.env", ".env.local"):
        (src / path).parent.mkdir(parents=True, exist_ok=True)
        (src / path).write_text("ANTHROPIC_API_KEY=sk-ant-not-real\n", encoding="utf-8")
    files = [p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()]
    staged = builder.stage(tmp_path / "out", root=src, files=files)
    assert ".env.example" in staged
    assert not {".env", "arvex/.env", ".env.local"} & set(staged)
    assert not (tmp_path / "out" / ".env").exists() and not (tmp_path / "out" / "arvex" / ".env").exists()


def test_write_checksum_is_sha256sum_format(tmp_path):
    exe = tmp_path / "ARVEX-Setup-1.2.3.exe"
    exe.write_bytes(b"MZ" + bytes(range(256)) * 5000)  # bigger than one read block
    out = builder.write_checksum(exe)
    assert out == tmp_path / "ARVEX-Setup-1.2.3.exe.sha256"
    assert out.read_bytes() == f"{hashlib.sha256(exe.read_bytes()).hexdigest()}  ARVEX-Setup-1.2.3.exe\n".encode()


def fake_build(monkeypatch, tmp_path, code=0, makes_exe=True):
    """main() with a fake ISCC that exits with `code` and maybe writes the installer."""
    monkeypatch.setattr(builder, "BUILD", tmp_path)
    monkeypatch.setattr(builder, "version", lambda: "1.2.3")
    monkeypatch.setattr(builder, "stage", lambda dest: [])
    monkeypatch.setattr(builder, "find_iscc", lambda env=None: "ISCC.exe")

    def run(cmd):
        if makes_exe:
            (tmp_path / "ARVEX-Setup-1.2.3.exe").write_bytes(b"MZ")
        return subprocess.CompletedProcess(cmd, code)

    monkeypatch.setattr(builder.subprocess, "run", run)


def test_main_writes_the_checksum_next_to_the_installer(monkeypatch, tmp_path):
    fake_build(monkeypatch, tmp_path)
    assert builder.main([]) == 0
    assert (tmp_path / "ARVEX-Setup-1.2.3.exe.sha256").read_text(encoding="utf-8").endswith("  ARVEX-Setup-1.2.3.exe\n")


def test_main_fails_without_a_checksum_when_inno_setup_fails(monkeypatch, tmp_path):
    fake_build(monkeypatch, tmp_path, code=2)
    assert builder.main([]) == 2
    assert not (tmp_path / "ARVEX-Setup-1.2.3.exe.sha256").exists()


def test_main_fails_when_inno_setup_made_no_installer(monkeypatch, capsys, tmp_path):
    fake_build(monkeypatch, tmp_path, makes_exe=False)
    assert builder.main([]) == 1
    assert "ARVEX-Setup-1.2.3.exe isn't there" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.sha256"))


def test_installs_per_user_without_admin():
    assert "PrivilegesRequired=lowest" in ISS
    assert r"DefaultDirName={localappdata}\Programs\ARVEX" in ISS
    assert "AppVersion={#AppVersion}" in ISS and "OutputBaseFilename=ARVEX-Setup-{#AppVersion}" in ISS


def test_runs_the_normal_setup_and_adds_shortcuts():
    assert r'scripts\setup.ps1"" -InstallPython -PauseOnError' in ISS
    assert r'Name: "{group}\ARVEX"; Filename: "{app}\scripts\run.bat"' in ISS
    assert r'Name: "{userdesktop}\ARVEX"' in ISS and "Tasks: desktopicon" in ISS
    assert "postinstall" in ISS  # "Start ARVEX now" at the end


def test_uninstall_keeps_settings_and_memories():
    section = ISS.split("[UninstallDelete]", 1)[1].split("[Code]", 1)[0]
    names = re.findall(r'Name: "([^"]+)"', section)
    assert r"{app}\.venv" in names
    assert not any(n.endswith((r"\.env", r"\data", "{app}")) for n in names)


def test_api_key_is_saved_only_into_an_empty_key_line():
    code = ISS.split("[Code]", 1)[1]
    assert "KeyPage.Add('API key:', True)" in code  # a password box: the key isn't shown
    assert "Trim(Lines[I]) = 'ANTHROPIC_API_KEY='" in code
    assert "ANTHROPIC_API_KEY=\n" in (ROOT / ".env.example").read_text(encoding="utf-8")


def test_setup_script_has_the_installer_switches():
    script = (ROOT / "scripts" / "setup.ps1").read_text(encoding="utf-8")
    assert "param([switch]$InstallPython, [switch]$PauseOnError, [switch]$ChooseBrain, [switch]$Offline)" in script
    assert "winget install -e --id Python.Python.3.12 --scope user" in script


def test_setup_script_does_not_take_the_store_placeholder_for_python():
    # A fresh PC has the Microsoft Store's python.exe stub on PATH; finding it must not skip the install.
    script = (ROOT / "scripts" / "setup.ps1").read_text(encoding="utf-8")
    assert 'sys.exit(sys.version_info < (3, 10))" *> $null' in script.split("function Test-Python", 1)[1]
    assert "$hasPython = Test-Python python" in script
    assert "-not $hasPy -and -not $hasPython -and -not (Test-Path $userPython)" in script
    decisions = [line for line in script.splitlines() if line.lstrip().startswith(("if ", "} elseif "))]
    assert not any("Get-Command python" in line or "Get-Command py " in line for line in decisions)


# ---------------------------------------------------------------- the offline installer (#92)

SETUP = (ROOT / "scripts" / "setup.ps1").read_text(encoding="utf-8")


def offline_blocks(script: str) -> list[str]:
    """The bodies of every `if ($Offline) {` block in setup.ps1, up to its matching brace."""
    blocks, start = [], 0
    while (start := script.find("if ($Offline) {", start)) != -1:
        depth = 0
        for end in range(script.index("{", start), len(script)):
            depth += {"{": 1, "}": -1}.get(script[end], 0)
            if depth == 0:
                break
        blocks.append(script[start:end + 1])
        start = end
    return blocks


def offline_inputs(tmp_path, monkeypatch):
    """Everything an offline build reads, faked on disk: the installers, an Ollama store, Whisper and Kokoro."""
    from arvex import tts

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "python-3.12.7-amd64.exe").write_bytes(b"python")
    (inputs / "OllamaSetup.exe").write_bytes(b"ollama")
    store = tmp_path / "ollama" / "models"
    (store / "blobs").mkdir(parents=True)
    digests = []
    for data in (b"config", b"weights"):
        digest = hashlib.sha256(data).hexdigest()
        (store / "blobs" / f"sha256-{digest}").write_bytes(data)
        digests.append(f"sha256:{digest}")
    manifest = store / "manifests" / "registry.ollama.ai" / "library" / "qwen2.5" / "3b"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"config": {"digest": digests[0]}, "layers": [{"digest": digests[1]}]}),
                        encoding="utf-8")
    (store.parent / "id_ed25519").write_text("PRIVATE", encoding="utf-8")  # Ollama's own key: never staged
    (store / "id_ed25519").write_text("PRIVATE", encoding="utf-8")
    whisper = tmp_path / "whisper"
    whisper.mkdir()
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        (whisper / name).write_text(name, encoding="utf-8")
    kokoro = tmp_path / "kokoro"
    kokoro.mkdir()
    hashes = {}
    for name in tts.KOKORO_FILES:
        (kokoro / name).write_bytes(name.encode())
        hashes[name] = hashlib.sha256(name.encode()).hexdigest()
    monkeypatch.setattr(tts, "KOKORO_SHA256", {**hashes, tts.KOKORO_HQ_FILE: "0" * 64})

    def no_download(*args, **kwargs):
        raise AssertionError("the offline build tried to download the voice")

    monkeypatch.setattr(tts.urllib.request, "urlopen", no_download)
    return inputs, store, whisper, kokoro


def fake_wheels(lock, dest):
    dest.mkdir(parents=True)
    (dest / "aiohttp-3.14.5-cp312-cp312-win_amd64.whl").write_bytes(b"wheel")


def stage_offline(tmp_path, monkeypatch, name="stage", **changes):
    inputs, store, whisper, kokoro = offline_inputs(tmp_path, monkeypatch)
    args = dict(inputs=inputs, ollama_store=store, whisper_dir=whisper, collect_wheels=fake_wheels,
                kokoro_dir=kokoro)
    builder.stage(tmp_path / name)
    return args, lambda: builder.stage_offline(tmp_path / name, **{**args, **changes})


def test_offline_stage_needs_its_setup_helper(tmp_path, monkeypatch):
    _, run = stage_offline(tmp_path, monkeypatch)
    (tmp_path / "stage" / "scripts" / "offline_bundle.py").unlink()
    with pytest.raises(SystemExit, match="offline_bundle.py"):
        run()


def test_offline_stage_has_every_piece_and_no_secrets(tmp_path, monkeypatch):
    inputs, store, whisper, kokoro = offline_inputs(tmp_path, monkeypatch)
    stage_dir = tmp_path / "stage"
    builder.stage(stage_dir)
    size = builder.stage_offline(stage_dir, inputs, store, whisper, collect_wheels=fake_wheels, kokoro_dir=kokoro)
    staged = {p.relative_to(stage_dir).as_posix() for p in stage_dir.rglob("*") if p.is_file()}
    assert {"offline/python-3.12.7-amd64.exe", "offline/OllamaSetup.exe", "licenses/THIRD-PARTY-OFFLINE.txt",
            "offline/wheels/aiohttp-3.14.5-cp312-cp312-win_amd64.whl",
            "offline/ollama/manifests/registry.ollama.ai/library/qwen2.5/3b",
            "models/whisper/small.en/model.bin", "models/whisper/small.en/tokenizer.json",
            "models/kokoro/kokoro-v1.0.int8.onnx", "models/kokoro/voices-v1.0.bin",
            "scripts/offline_bundle.py", "arvex/__main__.py"} <= staged
    assert len([p for p in staged if p.startswith("offline/ollama/blobs/sha256-")]) == 2
    assert "models/kokoro/kokoro-v1.0.onnx" not in staged  # the 325 MB full-quality voice stays out
    assert not any(p.startswith("data/") or "/data/" in p for p in staged)
    assert not any(p.rsplit("/", 1)[-1].startswith(".env") and p != ".env.example" for p in staged)
    assert not any("id_ed25519" in p for p in staged)
    assert size == sum((stage_dir / p).stat().st_size for p in staged)


@pytest.mark.parametrize("missing", ["python-3.12.7-amd64.exe", "OllamaSetup.exe"])
def test_offline_stage_names_a_missing_installer(tmp_path, monkeypatch, missing):
    args, run = stage_offline(tmp_path, monkeypatch)
    (args["inputs"] / missing).unlink()
    with pytest.raises(SystemExit, match=missing.split(".")[0].split("-")[0]):
        run()


def test_offline_stage_stops_without_the_brain(tmp_path, monkeypatch):
    _, run = stage_offline(tmp_path, monkeypatch, ollama_store=tmp_path / "empty")
    with pytest.raises(SystemExit, match="ollama pull qwen2.5:3b"):
        run()


def test_offline_stage_stops_without_hearing(tmp_path, monkeypatch):
    args, run = stage_offline(tmp_path, monkeypatch)
    (args["whisper_dir"] / "model.bin").unlink()
    with pytest.raises(SystemExit, match="speech-to-text"):
        run()


def test_offline_stage_never_takes_a_damaged_voice(tmp_path, monkeypatch):
    args, run = stage_offline(tmp_path, monkeypatch)
    (args["kokoro_dir"] / "voices-v1.0.bin").write_bytes(b"tampered")  # wrong checksum: fetched again, not copied
    with pytest.raises(AssertionError, match="download the voice"):
        run()


def test_size_limit_stops_the_build_unless_spanning():
    builder.check_size(builder.SIZE_LIMIT, span=False)
    with pytest.raises(SystemExit, match="--span"):
        builder.check_size(builder.SIZE_LIMIT + 1, span=False)
    builder.check_size(10 * builder.SIZE_LIMIT, span=True)


def test_iscc_command_for_the_offline_build(tmp_path):
    normal = builder.iscc_command("ISCC.exe", "1.2.3", tmp_path)
    assert not any(a.startswith(("/DOffline", "/DSpan")) for a in normal)
    offline = builder.iscc_command("ISCC.exe", "1.2.3", tmp_path, offline=True)
    assert "/DOffline=1" in offline and "/DSpan=1" not in offline and offline[-1].endswith("arvex.iss")
    assert "/DSpan=1" in builder.iscc_command("ISCC.exe", "1.2.3", tmp_path, offline=True, span=True)
    assert builder.output_name("1.2.3") == "ARVEX-Setup-1.2.3.exe"
    assert builder.output_name("1.2.3", offline=True) == "ARVEX-Offline-Setup-1.2.3.exe"


def test_main_offline_stops_when_too_big(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(builder, "BUILD", tmp_path)
    monkeypatch.setattr(builder, "stage_offline", lambda *a, **k: builder.SIZE_LIMIT + 1)
    with pytest.raises(SystemExit, match="--span"):
        builder.main(["--offline", "--stage-only"])
    assert builder.main(["--offline", "--span", "--stage-only"]) == 0
    with pytest.raises(SystemExit):
        builder.main(["--span", "--stage-only"])
    assert "only goes with --offline" in capsys.readouterr().err


def test_main_normal_build_never_stages_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(builder, "BUILD", tmp_path)
    monkeypatch.setattr(builder, "stage_offline", lambda *a, **k: pytest.fail("offline pieces in a normal build"))
    assert builder.main(["--stage-only"]) == 0
    assert not (tmp_path / "stage" / "offline").exists()


def test_offline_installer_script():
    offline_run = ISS.split("[Run]", 1)[1].split("#ifdef Offline", 1)[1].split("#else", 1)[0]
    assert ISS.count("AppId=") == 1  # one AppId: either installer updates the other, one uninstall entry
    assert "OutputBaseFilename=ARVEX-Offline-Setup-{#AppVersion}" in ISS
    assert r'scripts\setup.ps1"" -Offline -PauseOnError' in offline_run and "-InstallPython" not in offline_run
    assert "DiskSpanning=yes" in ISS.split("#ifdef Span", 1)[1].split("#endif", 1)[0]
    assert "DiskSpanning" not in ISS.split("#ifdef Span", 1)[0]
    assert "(optional)" in ISS.split("[Code]", 1)[1]
    assert r'Name: "{app}\offline"' in ISS.split("[UninstallDelete]", 1)[1]


def test_setup_offline_installs_only_from_the_bundle():
    blocks = offline_blocks(SETUP)
    assert len(blocks) >= 4
    for block in blocks:
        assert "winget" not in block and "http" not in block and "--download-voice" not in block
        assert "--upgrade pip" not in block
    text = "\n".join(blocks)
    assert '--no-index --find-links (Join-Path $offlineDir "wheels") --require-hashes -r requirements.lock' in text
    assert "python-3.12*-amd64.exe" in text and "OllamaSetup.exe" in text
    assert r"scripts\offline_bundle.py install-model" in text
    assert "arvex.envfile ARVEX_BACKUP_BRAIN ollama" in text
    assert "Remove-Item -Recurse -Force $offlineDir" in text and "if ($offlineOk)" in text
    assert "$askBrain = -not $Offline -and" in SETUP
    assert "} elseif ($InstallPython -and" in SETUP  # winget only runs when not offline


def test_setup_offline_waits_for_the_ollama_installer_with_a_timeout():
    # -Wait would also wait for the Ollama app the installer starts, and hang setup.
    line = next(line for line in SETUP.splitlines() if "OllamaSetup.exe" in line and "Start-Process" in line)
    assert "-Wait" not in line and "-PassThru" in line
    assert "$proc.WaitForExit(600000)" in SETUP
