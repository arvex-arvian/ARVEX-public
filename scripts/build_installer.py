"""Build ARVEX's one-click Windows installer (#332).

    python scripts\\build_installer.py              stage the app files and run Inno Setup
    python scripts\\build_installer.py --stage-only only stage them (any OS; used by the tests and CI)
    python scripts\\build_installer.py --offline    the offline installer (#92): brain, hearing and voice inside
    python scripts\\build_installer.py --offline --span   the same, split into an .exe and .bin files if too big

Stages the files git tracks, minus what only the developers and the office use (tests, the AI office,
prototypes, reports), into build/installer/stage, then runs Inno Setup's ISCC.exe on
installer/arvex.iss with the version from pyproject.toml. The result is
build/installer/ARVEX-Setup-<version>.exe, with its SHA-256 in ARVEX-Setup-<version>.exe.sha256
(publish-release.yml attaches both to the release, #93).

Needs Inno Setup 6 on Windows (free): `winget install -e --id JRSoftware.InnoSetup`, or set ISCC to
the path of ISCC.exe.

The offline build (#92) makes build/installer/ARVEX-Offline-Setup-<version>.exe, which installs on a PC with no
internet. Build it on Windows, with internet, on a PC where ARVEX already runs. It adds build/installer/stage/offline
(setup deletes it once it has installed from it) and the models ARVEX loads from models/:
  - the Python 3.12 installer and OllamaSetup.exe: download them by hand into build/installer/inputs
    (python-3.12.*-amd64.exe from https://www.python.org/downloads/windows/, OllamaSetup.exe from
    https://ollama.com/download/windows). Get OllamaSetup.exe on the day you pull the model, so their formats match;
  - a wheel for every package in requirements.lock, hash-checked by pip;
  - the local brain, qwen2.5:3b, copied from this PC's Ollama store (run `ollama pull qwen2.5:3b` first);
  - the speech-to-text model (small.en) from this PC's Hugging Face cache, or --whisper-dir;
  - the offline voice (Kokoro int8 and its voices), from models/kokoro or downloaded and checksum-checked.
That comes to about 4 GB. Inno Setup can't put much more than 4.2 GB in one .exe, so above 4.0 GB the build stops
and says so. With --span, Inno Setup writes ARVEX-Offline-Setup-<version>.exe plus ARVEX-Offline-Setup-<version>-1.bin,
-2.bin ...: copy them together and keep them in one folder, or setup can't find the rest.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from installer_offline import (  # noqa: E402, F401  (the offline installer's pieces, re-exported)
    OFFLINE_MODEL,
    OFFLINE_WHISPER,
    SIZE_LIMIT,
    THIRD_PARTY,
    _arvex_audio,
    _offline_bundle,
    _one,
    check_size,
    stage_offline,
)

ROOT = Path(__file__).resolve().parent.parent
ISS = ROOT / "installer" / "arvex.iss"
BUILD = ROOT / "build" / "installer"

# Tracked paths that never go into the installer: developer and office files, and anything private.
EXCLUDED_PREFIXES = (
    ".github/", ".claude/", "tests/", "prototypes/", "dilshans-requests/", "dashboard/", "installer/",
)
EXCLUDED_FILES = (".gitignore", ".gitattributes", "requirements-dev.txt", ".pre-commit-config.yaml")
# Files ARVEX can't run without: a stage missing one of these is refused.
REQUIRED = ("arvex/__main__.py", "requirements.txt", "requirements.lock", ".env.example", "scripts/setup.ps1",
            "scripts/setup-steps.ps1", "scripts/run.bat", "LICENSE", "web")


def version(pyproject: Path = ROOT / "pyproject.toml") -> str:
    """The version from pyproject.toml, checked to look like 1.2.3."""
    found = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.M)
    if not found or not re.fullmatch(r"\d+\.\d+\.\d+", found.group(1)):
        raise SystemExit("pyproject.toml has no version like 1.2.3")
    return found.group(1)


def tracked_files(root: Path = ROOT) -> list[str]:
    """Paths git tracks, with forward slashes."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def wanted(path: str) -> bool:
    if path.startswith(EXCLUDED_PREFIXES) or path in EXCLUDED_FILES:
        return False
    name = path.rsplit("/", 1)[-1]
    return name != ".env" and not name.startswith(".env.") or name == ".env.example"


def stage(dest: Path, root: Path = ROOT, files: list[str] | None = None) -> list[str]:
    """Copy the installer's files into `dest` (emptied first). Returns the staged paths."""
    if dest.exists():
        shutil.rmtree(dest)
    chosen = sorted(p for p in (files if files is not None else tracked_files(root)) if wanted(p))
    for path in chosen:
        source = root / path
        if not source.is_file():  # deleted but not yet committed
            continue
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    missing = [r for r in REQUIRED if not (dest / r).exists()]
    if missing:
        raise SystemExit(f"The installer would be missing: {', '.join(missing)}")
    return chosen


def find_iscc(env: dict[str, str] | None = None) -> str | None:
    """ISCC.exe from $ISCC, the PATH, or Inno Setup 6's usual folders."""
    env = dict(os.environ) if env is None else env
    if env.get("ISCC") and Path(env["ISCC"]).is_file():
        return env["ISCC"]
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = env.get(var)
        if not base:
            continue
        for sub in ("Inno Setup 6", "Programs/Inno Setup 6"):
            path = Path(base) / sub / "ISCC.exe"
            if path.is_file():
                return str(path)
    return None


def iscc_command(iscc: str, app_version: str, stage_dir: Path, iss: Path = ISS, offline: bool = False,
                 span: bool = False) -> list[str]:
    extra = (["/DOffline=1"] if offline else []) + (["/DSpan=1"] if span else [])
    return [iscc, f"/DAppVersion={app_version}", f"/DStageDir={stage_dir.resolve()}", *extra, str(iss)]


def output_name(app_version: str, offline: bool = False) -> str:
    return f"ARVEX-{'Offline-' if offline else ''}Setup-{app_version}.exe"


def write_checksum(exe: Path) -> Path:
    """Write `<exe>.sha256` in sha256sum's format ("<hex>  <name>"), so `sha256sum -c` can check it."""
    digest = hashlib.sha256()
    with exe.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    out = exe.with_name(exe.name + ".sha256")
    out.write_text(f"{digest.hexdigest()}  {exe.name}\n", encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build ARVEX's Windows installer.")
    parser.add_argument("--stage-only", action="store_true", help="copy the files, don't run Inno Setup")
    parser.add_argument("--offline", action="store_true", help="the offline installer, with the models inside")
    parser.add_argument("--span", action="store_true", help="with --offline: allow .bin files next to the .exe")
    parser.add_argument("--inputs", type=Path, help="where the Python and Ollama installers are "
                                                    "(default: build/installer/inputs)")
    parser.add_argument("--ollama-models", type=Path, help="Ollama's models folder (default: OLLAMA_MODELS or "
                                                           "~/.ollama/models)")
    parser.add_argument("--whisper-dir", type=Path, help="a folder with the small.en model (default: the "
                                                         "Hugging Face cache)")
    args = parser.parse_args(argv)
    if args.span and not args.offline:
        parser.error("--span only goes with --offline")
    app_version = version()
    stage_dir = BUILD / "stage"
    files = stage(stage_dir)
    print(f"Staged {len(files)} files for ARVEX {app_version} in {stage_dir}")
    if args.offline:
        store = args.ollama_models or _offline_bundle().default_store()
        size = stage_offline(stage_dir, args.inputs or BUILD / "inputs", store, args.whisper_dir)
        print(f"Staged the offline pieces: {size / 1e9:.2f} GB in all")
        check_size(size, args.span)
    if args.stage_only:
        return 0
    iscc = find_iscc()
    if iscc is None:
        print("Inno Setup 6 isn't installed. Install it with:\n  winget install -e --id JRSoftware.InnoSetup\n"
              "then run this again (or set ISCC to the path of ISCC.exe).", file=sys.stderr)
        return 1
    result = subprocess.run(iscc_command(iscc, app_version, stage_dir, offline=args.offline, span=args.span))
    if result.returncode != 0:
        return result.returncode
    exe = BUILD / output_name(app_version, args.offline)
    if not exe.is_file():
        print(f"Inno Setup finished but {exe} isn't there.", file=sys.stderr)
        return 1
    print(f"Built {exe} (SHA-256 in {write_checksum(exe).name})")
    if args.span:
        print("Keep the .bin files next to the .exe: setup needs them all in one folder.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
