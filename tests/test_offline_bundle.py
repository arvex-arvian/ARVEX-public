"""The offline installer's model and wheel helpers (#92). A fake Ollama store on disk; no Ollama, pip or network."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load_bundle():
    spec = importlib.util.spec_from_file_location("offline_bundle", ROOT / "scripts" / "offline_bundle.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["offline_bundle"] = module
    spec.loader.exec_module(module)
    return module


bundle = load_bundle()
MANIFEST = Path("manifests/registry.ollama.ai/library/qwen2.5/3b")


def blob(store: Path, data: bytes) -> str:
    digest = hashlib.sha256(data).hexdigest()
    (store / "blobs").mkdir(parents=True, exist_ok=True)
    (store / "blobs" / f"sha256-{digest}").write_bytes(data)
    return f"sha256:{digest}"


def fake_store(root: Path) -> Path:
    """An Ollama store with qwen2.5:3b, another model, and Ollama's private key next to them."""
    store = root / "models"
    config, weights = blob(store, b"config"), blob(store, b"weights" * 100)
    blob(store, b"another model's weights")
    (store / MANIFEST).parent.mkdir(parents=True)
    (store / MANIFEST).write_text(json.dumps({"config": {"digest": config}, "layers": [{"digest": weights}]}),
                                  encoding="utf-8")
    (root / "id_ed25519").write_text("PRIVATE", encoding="utf-8")
    (store / "id_ed25519").write_text("PRIVATE", encoding="utf-8")
    return store


def files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("tag, path", [
    ("qwen2.5:3b", "manifests/registry.ollama.ai/library/qwen2.5/3b"),
    ("mistral", "manifests/registry.ollama.ai/library/mistral/latest"),
    ("someone/model:q4", "manifests/registry.ollama.ai/someone/model/q4"),
])
def test_manifest_path(tag, path):
    assert bundle.manifest_path(tag).as_posix() == path


@pytest.mark.parametrize("tag", ["../../etc:x", "qwen2.5:../3b", "", "a/b/c:d"])
def test_manifest_path_refuses_odd_names(tag):
    with pytest.raises(SystemExit):
        bundle.manifest_path(tag)


def test_collect_copies_only_the_manifest_and_its_blobs(tmp_path):
    store = fake_store(tmp_path)
    copied = bundle.collect_ollama_model(store, "qwen2.5:3b", tmp_path / "out")
    assert files(tmp_path / "out") == set(copied)
    assert MANIFEST.as_posix() in copied and len(copied) == 3  # manifest, config, weights
    assert not any("id_ed25519" in name for name in files(tmp_path / "out"))


def test_collect_refuses_a_damaged_blob(tmp_path):
    store = fake_store(tmp_path)
    weights = json.loads((store / MANIFEST).read_text(encoding="utf-8"))["layers"][0]["digest"]
    (store / "blobs" / weights.replace(":", "-")).write_bytes(b"not the weights")
    with pytest.raises(SystemExit, match="damaged"):
        bundle.collect_ollama_model(store, "qwen2.5:3b", tmp_path / "out")
    assert not any(p.suffix == ".part" for p in (tmp_path / "out").rglob("*"))


def test_collect_says_how_to_get_a_missing_model(tmp_path):
    with pytest.raises(SystemExit, match="ollama pull qwen2.5:7b"):
        bundle.collect_ollama_model(fake_store(tmp_path), "qwen2.5:7b", tmp_path / "out")


def test_collect_refuses_a_manifest_with_a_path_for_a_digest(tmp_path):
    store = fake_store(tmp_path)
    (store / MANIFEST).write_text(json.dumps({"config": {"digest": "sha256:../../id_ed25519"}, "layers": []}),
                                  encoding="utf-8")
    with pytest.raises(SystemExit, match="sha256"):
        bundle.collect_ollama_model(store, "qwen2.5:3b", tmp_path / "out")


def test_install_adds_missing_blobs_then_the_manifest(tmp_path):
    source = tmp_path / "out"
    bundle.collect_ollama_model(fake_store(tmp_path), "qwen2.5:3b", source)
    target = tmp_path / "pc"
    existing = blob(target, b"config")  # already in this PC's store: left alone
    before = (target / "blobs" / existing.replace(":", "-")).stat().st_mtime_ns
    assert bundle.install_ollama_model(source, target) == [MANIFEST.as_posix()]
    assert files(target) == files(source)
    assert (target / "blobs" / existing.replace(":", "-")).stat().st_mtime_ns == before
    assert bundle.install_ollama_model(source, target) == [MANIFEST.as_posix()]  # reinstalling is fine


def test_install_copies_again_a_blob_cut_short_by_an_earlier_setup(tmp_path):
    source = tmp_path / "out"
    bundle.collect_ollama_model(fake_store(tmp_path), "qwen2.5:3b", source)
    target = tmp_path / "pc"
    weights = max((source / "blobs").glob("sha256-*"), key=lambda p: p.stat().st_size)
    short = target / "blobs" / weights.name
    short.parent.mkdir(parents=True)
    short.write_bytes(weights.read_bytes()[:-1])
    assert bundle.install_ollama_model(source, target) == [MANIFEST.as_posix()]
    assert short.read_bytes() == weights.read_bytes()


def test_install_leaves_no_manifest_when_a_blob_is_damaged(tmp_path):
    source = tmp_path / "out"
    bundle.collect_ollama_model(fake_store(tmp_path), "qwen2.5:3b", source)
    next((source / "blobs").glob("sha256-*")).write_bytes(b"broken in the copy")
    with pytest.raises(SystemExit, match="damaged"):
        bundle.install_ollama_model(source, tmp_path / "pc")
    assert not (tmp_path / "pc" / MANIFEST).exists()


def test_install_command_reports_failure(tmp_path, capsys):
    assert bundle.main(["install-model", str(tmp_path / "empty"), "--store", str(tmp_path / "pc")]) == 1
    assert "no model" in capsys.readouterr().err
    source = tmp_path / "out"
    bundle.collect_ollama_model(fake_store(tmp_path), "qwen2.5:3b", source)
    assert bundle.main(["install-model", str(source), "--store", str(tmp_path / "pc")]) == 0


def test_default_store():
    assert bundle.default_store({"OLLAMA_MODELS": "D:/ollama"}) == Path("D:/ollama")
    assert bundle.default_store({}) == Path.home() / ".ollama" / "models"


def test_collect_wheels_asks_pip_for_hash_checked_windows_wheels(tmp_path):
    calls = []

    def run(cmd):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    bundle.collect_wheels(ROOT / "requirements.lock", tmp_path / "wheels", run=run, platform="win32")
    cmd = calls[0]
    assert cmd[1:4] == ["-m", "pip", "download"] and "--require-hashes" in cmd and "--only-binary=:all:" in cmd
    assert cmd[cmd.index("--platform") + 1] == "win_amd64" and cmd[cmd.index("--python-version") + 1] == "3.12"
    assert cmd[cmd.index("-d") + 1] == str(tmp_path / "wheels")


def test_collect_wheels_stops_when_pip_fails_or_not_on_windows(tmp_path):
    with pytest.raises(SystemExit, match="no Windows wheel"):
        bundle.collect_wheels(ROOT / "requirements.lock", tmp_path, platform="win32",
                              run=lambda cmd: subprocess.CompletedProcess(cmd, 1))
    with pytest.raises(SystemExit, match="on Windows"):
        bundle.collect_wheels(ROOT / "requirements.lock", tmp_path, platform="linux",
                              run=lambda cmd: pytest.fail("pip must not run"))


def test_stage_size(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x").write_bytes(b"12345")
    (tmp_path / "y").write_bytes(b"12")
    assert bundle.stage_size(tmp_path) == 7
