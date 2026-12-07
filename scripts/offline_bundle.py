"""The pieces of ARVEX's offline installer (#92) that are not app files. Standard library only.

The build (scripts/build_installer.py --offline) uses it to collect the wheels and the local brain's model;
setup.ps1 -Offline runs it on the new PC to put the model into Ollama's store:

    python scripts\\offline_bundle.py install-model offline\\ollama        into OLLAMA_MODELS or ~\\.ollama\\models
    python scripts\\offline_bundle.py install-model offline\\ollama --store D:\\ollama\\models

Ollama's store is content-addressed: a manifest (manifests/registry.ollama.ai/library/<model>/<tag>) lists blobs
(blobs/sha256-<hash>). Only the manifest and the blobs it lists are ever copied, each blob checked against its
hash, so nothing else in the store (such as Ollama's private key, id_ed25519) can end up in the installer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REGISTRY = "registry.ollama.ai"
_NAME = re.compile(r"^(?:([a-z0-9][a-z0-9._-]*)/)?([a-z0-9][a-z0-9._-]*)(?::([A-Za-z0-9][A-Za-z0-9._-]*))?$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")


def default_store(env: dict[str, str] | None = None) -> Path:
    """Where Ollama keeps its models on this PC: OLLAMA_MODELS, or ~/.ollama/models."""
    env = dict(os.environ) if env is None else env
    return Path(env["OLLAMA_MODELS"]) if env.get("OLLAMA_MODELS") else Path.home() / ".ollama" / "models"


def manifest_path(tag: str) -> Path:
    """`qwen2.5:3b` -> manifests/registry.ollama.ai/library/qwen2.5/3b (relative to the store)."""
    found = _NAME.match(tag)
    if not found:
        raise SystemExit(f"{tag!r} isn't an Ollama model name like qwen2.5:3b")
    namespace, model, version = found.group(1) or "library", found.group(2), found.group(3) or "latest"
    return Path("manifests", REGISTRY, namespace, model, version)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def _blobs(manifest: Path) -> list[str]:
    """The blob file names (sha256-<hash>) a manifest lists."""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        digests = [data["config"]["digest"]] + [layer["digest"] for layer in data["layers"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"{manifest} isn't a readable Ollama manifest ({exc.__class__.__name__})") from None
    names = []
    for digest in digests:
        found = _DIGEST.match(str(digest))
        if not found:
            raise SystemExit(f"{manifest} lists a blob that isn't a sha256 digest")
        names.append(f"sha256-{found.group(1)}")
    return names


def _copy_checked(source: Path, target: Path) -> None:
    """Copy a blob, renamed into place only when its hash matches its name."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, partial)
        if _sha256(partial) != target.name.removeprefix("sha256-"):
            raise SystemExit(f"{source} is damaged: its contents don't match its sha256 name")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def collect_ollama_model(store: Path, tag: str, dest: Path) -> list[str]:
    """Copy `tag`'s manifest and the blobs it lists from Ollama's `store` into `dest`. Returns the copied paths."""
    manifest = manifest_path(tag)
    if not (store / manifest).is_file():
        raise SystemExit(f"Ollama doesn't have {tag} in {store}. Run: ollama pull {tag}")
    copied = []
    for name in _blobs(store / manifest):
        source = store / "blobs" / name
        if not source.is_file():
            raise SystemExit(f"Ollama's copy of {tag} is missing {name}. Run: ollama pull {tag}")
        _copy_checked(source, dest / "blobs" / name)
        copied.append(f"blobs/{name}")
    (dest / manifest).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(store / manifest, dest / manifest)
    copied.append(manifest.as_posix())
    return copied


def install_ollama_model(bundle: Path, store: Path) -> list[str]:
    """Put every model in `bundle` into Ollama's `store`: missing blobs first (hash-checked), then the manifest,
    so Ollama never sees a model whose files aren't all there. Returns the manifests installed."""
    manifests = sorted(p for p in (bundle / "manifests").rglob("*") if p.is_file())
    if not manifests:
        raise SystemExit(f"There's no model in {bundle}")
    installed = []
    for manifest in manifests:
        for name in _blobs(manifest):
            target, source = store / "blobs" / name, bundle / "blobs" / name
            # A blob of the wrong size (cut short by an earlier failed copy) is copied again.
            if not target.is_file() or (source.is_file() and target.stat().st_size != source.stat().st_size):
                _copy_checked(source, target)
        relative = manifest.relative_to(bundle)
        (store / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, store / relative)
        installed.append(relative.as_posix())
    return installed


def collect_wheels(lock: Path, dest: Path, run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                   platform: str = sys.platform) -> None:
    """Download a Windows / Python 3.12 wheel for every package in `lock`, hash-checked, into `dest`."""
    if platform != "win32":
        # pip decides the lock's `sys_platform == "win32"` lines on the PC it runs on, so a Linux build
        # would leave out Windows-only packages.
        raise SystemExit("Build the offline installer on Windows: the wheels must be picked for Windows.")
    dest.mkdir(parents=True, exist_ok=True)
    result = run([sys.executable, "-m", "pip", "download", "--require-hashes", "--only-binary=:all:",
                  "--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp",
                  "-r", str(lock), "-d", str(dest)])
    if result.returncode != 0:
        raise SystemExit("pip couldn't download every wheel (see above: a package with no Windows wheel for "
                         "Python 3.12 is named there).")


def stage_size(folder: Path) -> int:
    """Bytes in every file under `folder`."""
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ARVEX's offline installer pieces (#92).")
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("install-model", help="put the bundled model into Ollama's store")
    install.add_argument("bundle", type=Path, help="the bundled store, e.g. offline\\ollama")
    install.add_argument("--store", type=Path, help="Ollama's models folder (default: OLLAMA_MODELS or "
                                                    "~/.ollama/models)")
    args = parser.parse_args(argv)
    store = args.store or default_store()
    try:
        installed = install_ollama_model(args.bundle, store)
    except OSError as exc:
        print(f"The model couldn't be copied into {store} ({exc.strerror or exc.__class__.__name__}).",
              file=sys.stderr)
        return 1
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Installed {', '.join(installed)} into {store}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
