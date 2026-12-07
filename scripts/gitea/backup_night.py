"""The 2am half of the backup (#1030): build the private tar and encrypt tonight's three archives with age.

Split out of backup_private.py (#1776), which re-exports every name here. Standard library only.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tarfile
from collections.abc import Callable, Iterable
from pathlib import Path

from backup_common import BIG_ARCHIVE, NO_KEY, BackupError, Encrypt, age_encryptor, archive_names, sha256


def private_sources(config: dict) -> list[tuple[str, Path]]:
    """(name inside the archive, path on this PC) for everything private, in a fixed order."""
    root = Path(config["arvex_root"])
    sources = [("arvex/.env", root / ".env"), ("arvex/data", root / "data")]
    for folder in config.get("extra", []):
        sources.append((f"extra/{Path(folder).name}", Path(folder)))
    if config.get("claude_memory"):
        sources.append(("claude-memory", Path(config["claude_memory"])))
    return sources


def _files(path: Path, skipped: list[str]) -> Iterable[Path]:
    if path.is_file():
        yield path
        return
    for dirpath, dirs, names in os.walk(path):
        for name in sorted(dirs):
            folder = Path(dirpath, name)
            if folder.is_symlink():  # os.walk doesn't go in: say so instead of losing it silently
                skipped.append(f"linked folder: {folder}")
        for name in sorted(names):
            yield Path(dirpath, name)


def _is_sqlite(path: Path) -> bool:
    if path.suffix != ".db":
        return False
    try:
        with path.open("rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _sqlite_copy(src: Path, dst: Path) -> None:
    """A consistent copy of a database ARVEX may be writing to (WAL), via SQLite's online backup."""
    try:
        source = sqlite3.connect(src, timeout=30)
        try:
            target = sqlite3.connect(dst)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    except sqlite3.Error as exc:
        dst.unlink(missing_ok=True)
        raise BackupError(f"could not back up the database {src.name} ({type(exc).__name__})") from None


def build_private_tar(config: dict, tar_path: Path, scratch: Path, extra_manifest: dict) -> dict:
    """Write the private tar (plain, for age to encrypt next) and return its manifest."""
    skipped: list[str] = []
    data_list: list[str] = []
    sources: dict[str, str] = {}
    size = 0
    scratch.mkdir(parents=True, exist_ok=True)
    # dereference: a linked file (SpeechBrain links its model files into data/voice) goes in as the file itself,
    # because safe_extract refuses link entries and would refuse the whole archive on restore day.
    with tarfile.open(tar_path, "w", dereference=True) as tar:
        for arc_root, path in private_sources(config):
            if not path.exists():
                skipped.append(f"missing: {path}")
                continue
            sources[arc_root] = str(path)
            for file in _files(path, skipped):
                rel = file.relative_to(path).as_posix() if path.is_dir() else ""
                arcname = f"{arc_root}/{rel}" if rel else arc_root
                if file.name.endswith(("-wal", "-shm")) and _is_sqlite(file.with_name(file.name[:-4])):
                    continue  # the online backup below already holds what these had
                # Copy to stage/ first: tarfile writes the header before the data, so a file that changes size or
                # hits a lock mid-read would leave a broken entry and misalign the rest of the tar.
                staged = scratch / "next"
                try:
                    if _is_sqlite(file):
                        _sqlite_copy(file, staged)  # a BackupError here fails the night, as before
                    else:
                        shutil.copy2(file, staged)
                    tar.add(staged, arcname=arcname, recursive=False)
                    size += staged.stat().st_size
                except OSError:
                    skipped.append(f"locked: {file}")  # in use, or a dangling link; the rest still counts
                    continue
                finally:
                    staged.unlink(missing_ok=True)
                if arc_root == "arvex/data":
                    data_list.append(rel)
        manifest = {**extra_manifest, "data_files": len(data_list), "data_list": data_list,
                    "sources": sources, "skipped": skipped, "plain_bytes": size}
        blob = json.dumps(manifest, indent=1).encode("utf-8")
        info = tarfile.TarInfo("manifest.json")
        info.size = len(blob)
        tar.addfile(info, io.BytesIO(blob))
    return manifest


def night(config: dict, out: Path, day: str, counts: dict[str, int], encrypt: Encrypt | None = None,
          say: Callable[[str], None] = print) -> list[str]:
    """Encrypt tonight's backup in `out`. Returns the problems; empty means every archive was made."""
    recipient = Path(config["recipient"])
    try:
        if not recipient.read_text(encoding="utf-8-sig").strip().startswith("age1"):
            return [NO_KEY]
    except OSError:
        return [NO_KEY]
    encrypt = encrypt or age_encryptor(config["age"], recipient)
    dump_age, bundles_age, private_age = (out / name for name in archive_names(day))
    for stale in out.glob("*.part"):  # plain leftovers of a night cut short (power loss)
        stale.unlink(missing_ok=True)
    problems: list[str] = []
    hashes: dict[str, str] = {}

    def step(name: str, action: Callable[[], None]) -> None:
        try:
            action()
        except BackupError as exc:
            problems.append(str(exc))
        except OSError as exc:
            problems.append(f"{name} failed ({type(exc).__name__})")

    dump = out / f"gitea-dump-{day}.zip"

    def do_dump() -> None:
        if not dump.is_file():
            raise BackupError("no Gitea dump to encrypt")
        encrypt(dump, dump_age)
        hashes[dump_age.name] = sha256(dump_age)

    def do_bundles() -> None:
        bundles = sorted(out.glob("*.bundle"))
        if not bundles:
            raise BackupError("no repo bundles to encrypt")
        part = out / f"bundles-{day}.tar.part"
        try:
            with tarfile.open(part, "w") as tar:
                for bundle in bundles:
                    tar.add(bundle, arcname=bundle.name)
            encrypt(part, bundles_age)
        finally:
            part.unlink(missing_ok=True)
        hashes[bundles_age.name] = sha256(bundles_age)

    step("encrypting the Gitea dump", do_dump)
    step("encrypting the bundles", do_bundles)

    def do_private() -> None:
        part = out / f"arvex-private-{day}.tar.part"
        scratch = out / "stage"
        try:
            manifest = build_private_tar(config, part, scratch, {"day": day, **counts, "hashes": hashes})
            encrypt(part, private_age)
        finally:
            part.unlink(missing_ok=True)
            shutil.rmtree(scratch, ignore_errors=True)
        for note in manifest["skipped"]:
            say(f"skipped: {note}")
        say(f"private archive: {manifest['data_files']} data files, {len(manifest['sources'])} folders")
        if private_age.stat().st_size > BIG_ARCHIVE:
            say(f"WARNING: the private archive is {private_age.stat().st_size / 1024**3:.1f} GB "
                "(voice samples or screens growing?)")

    if not problems:  # the manifest must hold both hashes, so a failed step above stops here
        step("building the private archive", do_private)
    if problems:
        for name in archive_names(day):
            (out / name).unlink(missing_ok=True)  # a half-made set never looks like a good night
    return problems
