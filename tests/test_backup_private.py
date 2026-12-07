"""The encrypted nightly backup and the restore checks (#1030): scripts/gitea/backup_private.py.

A fake age (a byte flip) stands in for encryption, so nothing here needs age, Gitea, Google Drive or a real key.
One round trip uses the real age when it is installed, with a throwaway key made in the test.
"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GITEA = ROOT / "scripts" / "gitea"
_spec = importlib.util.spec_from_file_location("backup_private", GITEA / "backup_private.py")
bp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bp)

DAY = "2026-11-06"
FAKE_KEY = "sk-ant-test-not-a-real-key"
COUNTS = {"repos": 3, "issues": 120, "repo_dirs": 3}


def fake_encrypt(src: Path, dst: Path) -> None:
    dst.write_bytes(b"FAKEAGE" + bytes(b ^ 0x5A for b in src.read_bytes()))


def fake_decrypt(path: Path) -> bytes:
    blob = path.read_bytes()
    assert blob.startswith(b"FAKEAGE")
    return bytes(b ^ 0x5A for b in blob[7:])


def open_tar(path: Path) -> tarfile.TarFile:
    return tarfile.open(fileobj=io.BytesIO(fake_decrypt(path)))


@pytest.fixture
def pc(tmp_path):
    """A small copy of the host: ARVEX with .env and data, C:\\gitea folders, tonight's dump and bundles."""
    arvex = tmp_path / "ARVEX"
    (arvex / "data" / "voice").mkdir(parents=True)
    (arvex / ".env").write_text(f"ANTHROPIC_API_KEY={FAKE_KEY}\n")
    (arvex / "data" / "owner-rules.local.md").write_text("rules")
    (arvex / "data" / "contacts.toml").write_text("[mum]")
    (arvex / "data" / "voice" / "owner.npy").write_bytes(b"\x00\x01")
    gitea = tmp_path / "gitea"
    (gitea / "secrets").mkdir(parents=True)
    (gitea / "secrets" / "bot-token.txt").write_text("gitea-token-not-real")
    (gitea / "office-tools").mkdir()
    (gitea / "office-tools" / "notify.py").write_text("print()")
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "MEMORY.md").write_text("- a memory")
    recipient = gitea / "secrets" / "backup-recipient.txt"
    recipient.write_text("age1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq")
    out = gitea / "backups" / DAY
    out.mkdir(parents=True)
    (out / f"gitea-dump-{DAY}.zip").write_bytes(b"PK dump with app.ini SECRET_KEY=abc")
    (out / "arvex-ARVEX.bundle").write_bytes(b"# v2 git bundle")
    config = {"age": "age", "recipient": str(recipient), "python": sys.executable, "arvex_root": str(arvex),
              "claude_memory": str(memory),
              "extra": [str(gitea / n) for n in ("secrets", "office-tools", "dashboard", "setup")]}
    return {"config": config, "out": out, "arvex": arvex, "gitea": gitea, "memory": memory}


def test_the_archive_holds_every_private_folder_in_the_spec(pc):
    names = [name for name, _ in bp.private_sources(pc["config"])]
    assert names == ["arvex/.env", "arvex/data", "extra/secrets", "extra/office-tools", "extra/dashboard",
                     "extra/setup", "claude-memory"]


def test_a_good_night_makes_three_encrypted_archives_with_a_manifest(pc):
    said = []
    problems = bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt, say=said.append)
    assert problems == []
    out = pc["out"]
    assert sorted(p.name for p in out.glob("*.age")) == sorted(bp.archive_names(DAY))
    assert not list(out.glob("*.part")) and not (out / "stage").exists()
    with open_tar(out / f"arvex-private-{DAY}.tar.age") as tar:
        names = tar.getnames()
        env = tar.extractfile("arvex/.env").read().decode()
        manifest = json.load(tar.extractfile("manifest.json"))
    assert {"arvex/.env", "arvex/data/owner-rules.local.md", "arvex/data/contacts.toml", "arvex/data/voice/owner.npy",
            "extra/secrets/bot-token.txt", "extra/office-tools/notify.py", "claude-memory/MEMORY.md"} <= set(names)
    assert FAKE_KEY in env
    assert manifest["repos"] == 3 and manifest["issues"] == 120 and manifest["day"] == DAY
    assert manifest["data_files"] == 3
    sealed = (f"gitea-dump-{DAY}.zip.age", f"bundles-{DAY}.tar.age")
    assert manifest["hashes"] == {n: bp.sha256(out / n) for n in sealed}
    with open_tar(out / f"bundles-{DAY}.tar.age") as tar:
        assert tar.getnames() == ["arvex-ARVEX.bundle"]
    assert fake_decrypt(out / f"gitea-dump-{DAY}.zip.age").startswith(b"PK dump")


def test_missing_optional_folders_are_skipped_with_a_note_not_a_failure(pc):
    said = []
    assert bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt, say=said.append) == []
    skipped = [line for line in said if line.startswith("skipped:")]
    assert len(skipped) == 2 and any("dashboard" in s for s in skipped) and any("setup" in s for s in skipped)


def test_linked_files_go_in_as_plain_files_so_the_restore_accepts_the_archive(pc, tmp_path):
    cache = tmp_path / "hf-cache"
    cache.mkdir()
    (cache / "hyperparams.yaml").write_text("model: ecapa")
    model = pc["arvex"] / "data" / "voice" / "model"
    model.mkdir()
    try:
        (model / "hyperparams.yaml").symlink_to(cache / "hyperparams.yaml")  # how SpeechBrain fills its savedir
        (model / "gone.ckpt").symlink_to(cache / "deleted.ckpt")
        (pc["arvex"] / "data" / "linked-cache").symlink_to(cache, target_is_directory=True)
    except OSError:
        pytest.skip("this account can't make symlinks")
    (pc["arvex"] / "data" / "contacts-copy.toml").hardlink_to(pc["arvex"] / "data" / "contacts.toml")
    said = []
    assert bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt, say=said.append) == []
    plain = tmp_path / "private.tar"
    plain.write_bytes(fake_decrypt(pc["out"] / f"arvex-private-{DAY}.tar.age"))
    dest = tmp_path / "restored"
    bp.safe_extract(plain, dest)
    data = dest / "arvex" / "data"
    assert (data / "voice" / "model" / "hyperparams.yaml").read_text() == "model: ecapa"
    assert (data / "contacts-copy.toml").read_text() == "[mum]"
    assert any(line.startswith("skipped: locked:") and "gone.ckpt" in line for line in said)
    assert any(line.startswith("skipped: linked folder:") and "linked-cache" in line for line in said)
    manifest = json.loads((dest / "manifest.json").read_text())
    assert bp.data_present(manifest, data) == manifest["data_files"] == 5


def test_a_file_that_shrinks_while_it_is_read_cannot_misalign_the_archive(pc, monkeypatch):
    log = pc["arvex"] / "data" / "aaa-busy.log"
    log.write_bytes(b"x" * 4096)
    real = tarfile.TarFile.gettarinfo

    def racing(self, name=None, arcname=None, fileobj=None):
        info = real(self, name, arcname, fileobj)
        if name is not None and Path(name) == log:
            log.write_bytes(b"x")  # ARVEX rewrites it after tar took the size, before tar reads the data
        return info

    monkeypatch.setattr(tarfile.TarFile, "gettarinfo", racing)
    assert bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt) == []
    with open_tar(pc["out"] / f"arvex-private-{DAY}.tar.age") as tar:
        names = tar.getnames()
        manifest = json.load(tar.extractfile("manifest.json"))
    assert "claude-memory/MEMORY.md" in names and manifest["data_files"] == 4


def test_a_plain_leftover_from_a_night_cut_short_is_deleted(pc):
    stale = pc["out"] / "arvex-private-2026-11-05.tar.part"
    stale.write_text(f"ANTHROPIC_API_KEY={FAKE_KEY}")
    assert bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt) == []
    assert not stale.exists()


def test_no_password_set_up_fails_the_night_and_encrypts_nothing(pc):
    Path(pc["config"]["recipient"]).unlink()
    calls = []
    problems = bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=lambda s, d: calls.append(s))
    assert problems == [bp.NO_KEY]
    assert calls == [] and not list(pc["out"].glob("*.age"))


def test_no_config_file_exits_1_with_a_problem_line(tmp_path, capsys):
    code = bp.main(["night", "--config", str(tmp_path / "none.json"), "--out", str(tmp_path), "--day", DAY,
                    "--repos", "1", "--issues", "1", "--repo-dirs", "1"])
    assert code == 1
    assert capsys.readouterr().out.startswith(f"PROBLEM: {bp.NO_KEY}")


def test_a_failed_encryption_leaves_no_half_set_and_no_plain_tar(pc):
    def encrypt(src, dst):
        if "private" in src.name:
            raise bp.BackupError("age could not encrypt (exit 1)")
        fake_encrypt(src, dst)

    problems = bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=encrypt)
    assert problems == ["age could not encrypt (exit 1)"]
    out = pc["out"]
    assert not list(out.glob("*.age")) and not list(out.glob("*.part")) and not (out / "stage").exists()


def test_a_missing_dump_fails_before_the_private_archive(pc):
    (pc["out"] / f"gitea-dump-{DAY}.zip").unlink()
    problems = bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt)
    assert problems == ["no Gitea dump to encrypt"]
    assert not list(pc["out"].glob("*.age"))


@pytest.mark.skipif(sys.platform == "win32", reason="the fake age is a shebang script")
def test_the_night_log_never_shows_a_secret(pc, capsys):
    fake_age = pc["gitea"] / "age"
    fake_age.write_text(f"#!{sys.executable}\nimport shutil, sys\na = sys.argv[1:]\n"
                        "shutil.copyfile(a[-1], a[a.index('-o') + 1])\n")  # copies: what is logged is the point
    fake_age.chmod(0o755)
    pc["config"]["age"] = str(fake_age)
    cfg = pc["gitea"] / "backup.config.json"
    cfg.write_text(json.dumps(pc["config"]))
    code = bp.main(["night", "--config", str(cfg), "--out", str(pc["out"]), "--day", DAY,
                    "--repos", "1", "--issues", "1", "--repo-dirs", "1"])
    out = capsys.readouterr().out
    assert code == 0 and "private archive: 3 data files" in out
    assert FAKE_KEY not in out and "gitea-token" not in out and "ANTHROPIC" not in out and "sk-" not in out


def test_an_open_wal_database_is_copied_consistently(pc):
    db = pc["arvex"] / "data" / "arvex.db"
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE memories (text TEXT)")
    writer.executemany("INSERT INTO memories VALUES (?)", [("a",), ("b",)])
    writer.commit()  # still in arvex.db-wal, not checkpointed: a raw file copy would miss it
    try:
        assert (pc["arvex"] / "data" / "arvex.db-wal").exists()
        assert bp.night(pc["config"], pc["out"], DAY, COUNTS, encrypt=fake_encrypt) == []
    finally:
        writer.close()
    with open_tar(pc["out"] / f"arvex-private-{DAY}.tar.age") as tar:
        names = tar.getnames()
        copy = pc["out"].parent / "restored.db"
        copy.write_bytes(tar.extractfile("arvex/data/arvex.db").read())
    assert "arvex/data/arvex.db-wal" not in names and "arvex/data/arvex.db-shm" not in names
    con = sqlite3.connect(copy)
    assert con.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 2
    con.close()


@pytest.mark.skipif(sys.platform == "win32", reason="the fake age is a shebang script")
def test_age_failing_or_hanging_leaves_no_output(tmp_path, monkeypatch):
    src = tmp_path / "in.zip"
    src.write_bytes(b"x")
    dst = tmp_path / "in.zip.age"
    bad = tmp_path / "age"
    bad.write_text(f"#!{sys.executable}\nimport sys\nopen(sys.argv[sys.argv.index('-o') + 1], 'w').write('half')\n"
                   "sys.exit(1)\n")
    bad.chmod(0o755)
    with pytest.raises(bp.BackupError, match="exit 1"):
        bp.age_encryptor(str(bad), tmp_path / "r.txt")(src, dst)
    assert not dst.exists()
    with pytest.raises(bp.BackupError, match="FileNotFoundError"):
        bp.age_encryptor(str(tmp_path / "no-age"), tmp_path / "r.txt")(src, dst)

    def hung(cmd, **kw):
        assert kw["timeout"] == bp.AGE_TIMEOUT
        Path(cmd[cmd.index("-o") + 1]).write_text("half")
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(bp.subprocess, "run", hung)
    with pytest.raises(bp.BackupError, match="TimeoutExpired"):
        bp.age_encryptor("age", tmp_path / "r.txt")(src, dst)
    assert not dst.exists()


@pytest.mark.skipif(not (shutil.which("age") and shutil.which("age-keygen")), reason="age is not installed")
def test_real_age_round_trip_with_a_throwaway_key(pc, tmp_path):
    key = tmp_path / "throwaway.key"
    subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
    public = subprocess.run(["age-keygen", "-y", str(key)], check=True, capture_output=True, text=True).stdout
    Path(pc["config"]["recipient"]).write_text(public)
    pc["config"]["age"] = shutil.which("age")
    assert bp.night(pc["config"], pc["out"], DAY, COUNTS) == []
    sealed = pc["out"] / f"arvex-private-{DAY}.tar.age"
    assert FAKE_KEY.encode() not in sealed.read_bytes()
    plain = subprocess.run(["age", "-d", "-i", str(key), str(sealed)], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(plain)) as tar:
        assert FAKE_KEY in tar.extractfile("arvex/.env").read().decode()


def test_pick_day_takes_the_newest_complete_night():
    listing = [f"{d}/{n}" for d in ("2026-11-04", "2026-11-05") for n in bp.archive_names(d)]
    listing += ["2026-11-06/gitea-dump-2026-11-06.zip.age", "identity.age", "restore-kit/restore.ps1",
                "2026-10-20/gitea-dump-2026-10-20.zip"]
    assert bp.pick_day(listing) == "2026-11-05"
    assert bp.pick_day(listing, "2026-11-04") == "2026-11-04"
    assert bp.pick_day(listing, "2026-11-06") is None
    assert bp.pick_day(["2026-10-20/gitea-dump-2026-10-20.zip"]) is None


def test_check_hashes_finds_a_damaged_or_missing_download(tmp_path):
    (tmp_path / "a.age").write_bytes(b"good")
    manifest = {"hashes": {"a.age": bp.sha256(tmp_path / "a.age"), "b.age": "0" * 64}}
    assert bp.check_hashes(manifest, tmp_path) == ["b.age is missing"]
    (tmp_path / "a.age").write_bytes(b"bad")
    assert len(bp.check_hashes(manifest, tmp_path)) == 2


@pytest.mark.parametrize("bad", ["../evil.txt", "/etc/evil", "link"])
def test_extract_refuses_entries_outside_the_folder(tmp_path, bad):
    archive = tmp_path / "x.tar"
    with tarfile.open(archive, "w") as tar:
        info = tarfile.TarInfo(bad)
        if bad == "link":
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(info)
        else:
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(bp.BackupError, match="unsafe"):
        bp.safe_extract(archive, tmp_path / "dest")
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path / "dest" / "link").exists()


def test_extract_unpacks_plain_files(tmp_path):
    archive = tmp_path / "x.tar"
    with tarfile.open(archive, "w") as tar:
        info = tarfile.TarInfo("arvex/data/a.txt")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"hi"))
    assert bp.safe_extract(archive, tmp_path / "dest") == 1
    assert (tmp_path / "dest" / "arvex" / "data" / "a.txt").read_text() == "hi"


def make_gitea_db(path: Path, repos: int, issues: int) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE repository (id INTEGER)")
    con.execute("CREATE TABLE issue (id INTEGER)")
    con.executemany("INSERT INTO repository VALUES (?)", [(i,) for i in range(repos)])
    con.executemany("INSERT INTO issue VALUES (?)", [(i,) for i in range(issues)])
    con.commit()
    con.close()


def test_restore_db_rebuilds_from_the_dump_sql_and_never_overwrites(tmp_path):
    src = tmp_path / "src.db"
    make_gitea_db(src, 2, 5)
    con = sqlite3.connect(src)
    (tmp_path / "gitea-db.sql").write_text("\n".join(con.iterdump()))
    con.close()
    db = tmp_path / "data" / "gitea.db"
    bp.restore_db(tmp_path / "gitea-db.sql", db)
    assert bp.gitea_counts(db, tmp_path / "repos") == {"repos": 2, "issues": 5, "repo_dirs": 0}
    with pytest.raises(bp.BackupError, match="already exists"):
        bp.restore_db(tmp_path / "gitea-db.sql", db)
    (tmp_path / "broken.sql").write_text("CREATE TABLE")
    with pytest.raises(bp.BackupError, match="could not rebuild"):
        bp.restore_db(tmp_path / "broken.sql", tmp_path / "other.db")
    assert not (tmp_path / "other.db").exists()


def test_counts_include_repo_folders_and_fail_loudly_without_a_db(tmp_path):
    make_gitea_db(tmp_path / "gitea.db", 1, 4)
    (tmp_path / "repos" / "arvex" / "ARVEX.git").mkdir(parents=True)
    assert bp.gitea_counts(tmp_path / "gitea.db", tmp_path / "repos") == {"repos": 1, "issues": 4, "repo_dirs": 1}
    with pytest.raises(bp.BackupError, match="no Gitea database"):
        bp.gitea_counts(tmp_path / "none.db", tmp_path / "repos")


def test_drill_passes_only_when_counts_match_and_the_check_passed():
    manifest = {**COUNTS, "data_files": 2}
    passed, lines = bp.drill_verdict(manifest, dict(COUNTS), 2, 0)
    assert passed and lines[-1] == "DRILL PASS"
    passed, lines = bp.drill_verdict(manifest, {**COUNTS, "issues": 119}, 1, 1)
    assert not passed
    assert lines[-1] == "DRILL FAIL: issues 119 of 120; data files 1 of 2; arvex --check failed (exit 1)"
    passed, lines = bp.drill_verdict(manifest, {}, 2, 0)  # no database restored at all
    assert not passed and "repos None of 3" in lines[-1]


def test_drill_command_end_to_end(tmp_path, capsys):
    make_gitea_db(tmp_path / "gitea.db", 1, 2)
    (tmp_path / "repos" / "arvex" / "ARVEX.git").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("x")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"repos": 1, "issues": 2, "repo_dirs": 1, "data_files": 2,
                                    "data_list": ["a.txt", "voice/b.npy"]}))
    args = ["drill", "--manifest", str(manifest), "--gitea-db", str(tmp_path / "gitea.db"),
            "--repos-dir", str(tmp_path / "repos"), "--data-dir", str(tmp_path / "data"), "--check-exit", "0"]
    assert bp.main(args) == 1
    assert capsys.readouterr().out.strip().endswith("DRILL FAIL: data files 1 of 2")
    (tmp_path / "data" / "voice").mkdir()
    (tmp_path / "data" / "voice" / "b.npy").write_text("x")
    assert bp.main(args) == 0
    assert capsys.readouterr().out.strip().endswith("DRILL PASS")


def read(name: str) -> str:
    return (GITEA / name).read_text(encoding="utf-8")


def test_backup_uploads_only_encrypted_files_and_never_prunes_the_key():
    script = read("backup.ps1")
    copies = [line for line in script.splitlines() if " copy $Out " in line]
    assert copies and all('--include "*.age"' in line for line in copies)
    assert "if ((Test-Path $Conf) -and $Encrypted -and $Problems.Count -eq 0)" in script
    prune = next(line for line in script.splitlines() if "delete \"gdrive:ARVEX-backups\"" in line)
    assert "@Keep" in prune
    assert '"--exclude", "/identity.age"' in script and '"--exclude", "/restore-kit/**"' in script


def test_setup_and_restore_never_log_what_is_typed():
    for name in ("backup-setup.ps1", "restore.ps1"):
        code = "\n".join(line for line in read(name).splitlines() if not line.lstrip().startswith("#"))
        assert "Start-Transcript" not in code, name
        assert "-AsPlainText" not in code and "Set-Content $Key" not in code, name
    # The password-locked key is only ever opened into memory and piped to age.
    assert "$Key | & age -d -i - -o" in read("restore.ps1")


# -- #1455: the backup waits for running jobs before it stops Gitea

def make_jobs_db(path: Path, jobs: list[tuple[int, int]]) -> Path:
    """Gitea's action_run_job with (id, status) rows: 6 running, 5 waiting, 1 done, 2 failed, 7 blocked."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE action_run_job (id INTEGER, status INTEGER)")
    con.executemany("INSERT INTO action_run_job VALUES (?, ?)", jobs)
    con.commit()
    con.close()
    return path


def test_running_jobs_counts_only_running_ones_on_every_runner(tmp_path, capsys):
    db = make_jobs_db(tmp_path / "gitea.db", [(9, 6), (3, 6), (4, 5), (5, 1), (6, 2), (7, 7)])
    assert bp.running_jobs(db) == [3, 9]
    assert bp.main(["running-jobs", "--gitea-db", str(db)]) == 0
    assert json.loads(capsys.readouterr().out) == {"running": 2, "ids": [3, 9]}


def test_an_idle_office_is_zero_running(tmp_path, capsys):
    db = make_jobs_db(tmp_path / "gitea.db", [(4, 5), (5, 1)])
    assert bp.main(["running-jobs", "--gitea-db", str(db)]) == 0
    assert json.loads(capsys.readouterr().out) == {"running": 0, "ids": []}


def _no_jobs_table(tmp: Path) -> Path:
    make_gitea_db(tmp / "gitea.db", 1, 1)
    return tmp / "gitea.db"


def _junk(tmp: Path) -> Path:
    (tmp / "junk.db").write_bytes(b"not a database" * 100)
    return tmp / "junk.db"


@pytest.mark.parametrize("make", [lambda tmp: tmp / "none.db", _no_jobs_table, _junk])
def test_an_unreadable_database_is_exit_2_never_idle(tmp_path, capsys, make):
    db = make(tmp_path)
    assert bp.main(["running-jobs", "--gitea-db", str(db)]) == 2
    out = capsys.readouterr().out
    assert out.startswith("PROBLEM: ") and '"running"' not in out
    assert not (tmp_path / "none.db").exists()  # a missing database is never created


def test_running_jobs_opens_the_database_read_only(tmp_path, monkeypatch):
    db = make_jobs_db(tmp_path / "gitea.db", [(1, 6)])
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda path, **kw: opened.append(path) or real(path, **kw))
    bp.running_jobs(db)
    assert opened and all(str(p).endswith("?mode=ro") for p in opened)


def _code(name: str) -> list[str]:
    return [line.strip() for line in read(name).splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _at(lines: list[str], text: str) -> int:
    return next(i for i, line in enumerate(lines) if text in line)


def test_backup_waits_and_holds_before_gitea_stops_and_restarts_gitea_first():
    lines = _code("backup.ps1")
    order = ["$ids = Get-RunningJobs", "Stop-ScheduledTask -TaskName $task.TaskName", "Stop-Service gitea",
             'gitea.exe" dump', "} finally {", "Start-Service gitea", "/api/healthz",
             "Start-ScheduledTask -TaskName $name", "last-window.json", 'Get-ChildItem "$Root\\repos"']
    at = [_at(lines, text) for text in order]
    assert at == sorted(at), dict(zip(order, at, strict=True))
    assert lines.index("try {") < at[0]  # the wait and hold are inside the try, so the finally restarts what was held


def test_backup_rechecks_after_holding_and_caps_the_wait_without_killing_busy_runners():
    script = read("backup.ps1")
    assert "continue  # a runner may have taken a job in the gap: check again" in script
    assert "$WaitCap = 30 * 60" in script and "WAIT CAP:" in script
    idle = script.index("$ids.Count -eq 0")
    hold = script.index("Stop-ScheduledTask -TaskName $task.TaskName")
    cap = script.index("WAIT CAP:")
    assert idle < hold < cap  # a runner is only held once nothing runs
    assert "Stop-ScheduledTask" not in script[cap:]  # the cap path stops no runner
    # Unknown is never idle: a failed busy check returns $null, and only the cap ends that wait.
    assert 'if ($LASTEXITCODE -ne 0) { Say "BUSY CHECK UNKNOWN' in script


def test_backup_records_a_runner_or_gitea_that_wont_start_as_a_problem():
    script = read("backup.ps1")
    for text in ('$Problems += "could not start Gitea again: $_"',
                 '$Problems += "Gitea started but was not healthy within 2 minutes"',
                 '$Problems += "could not start the runner $name again: $_"'):
        assert text in script
    assert 'Set-Content "$Root\\backups\\last-failed.txt"' in script and "exit 1" in script


def test_backup_lists_held_runners_on_disk_so_a_killed_run_cannot_leave_one_stopped():  # #1558
    script = read("backup.ps1")
    held = script.index("$Held += $task.TaskName; Save-Held $Held")
    assert held < script.index("Stop-ScheduledTask -TaskName $task.TaskName")
    # a run that starts finds the list a dead run left and starts those runners before it does anything else
    start, window = script.index("if (Test-Path $HeldFile)"), script.index("$Window = [ordered]")
    assert start < window and "Start-ScheduledTask -TaskName $left" in script[start:window]
    # the list keeps a runner that would not start, and is written after the runners were started
    assert script.index("$Held = $Unstarted; Save-Held $Held") > script.index("} finally {")
    # a leftover that fails to start stays held (the finally retries it) and the list is not deleted blindly
    assert "$Held += $left" in script[start:window] and "Remove-Item $HeldFile" not in script[start:window]
    assert script.count("$Held = @()") == 1 and script.index("$Held = @()") < start  # no later reset wipes them


def test_backup_starts_no_runner_while_the_docker_guard_has_them_paused():  # #1648
    script = read("backup.ps1")
    assert '$GuardState = "$Root\\office-tools\\docker_guard_state.json"' in script
    # #1647: with the main file missing (a full disk), the guard's .bak still holds the pause
    guard = script[script.index("function Get-GuardPause"):]
    fallback = 'if (-not (Test-Path $file)) { $file = "$GuardState.bak" }'
    assert guard.index(fallback) < guard.index("Get-Content -Raw $file")
    # any non-empty paused_by is a pause; an unreadable file warns and is no pause
    assert "if ($st -and $st.paused_by) { return" in script and 'Say "WARNING docker guard state unreadable' in script
    skip = 'if ($Pause) { Say "runner start skipped: docker guard paused ($Pause): '
    # the leftovers from a killed run: checked before any start, and a skipped one stays held (so stays listed)
    start, window = script.index("if (Test-Path $HeldFile)"), script.index("$Window = [ordered]")
    leftovers = script[start:window]
    assert leftovers.index("$Pause = Get-GuardPause") < leftovers.index(skip) < leftovers.index("Start-ScheduledTask")
    assert skip + '$left"; $Held += $left; continue }' in leftovers
    # the normal start at the end: read again there, and a skipped one is kept in held-runners.txt
    end = script[script.index("} finally {"):]
    assert end.index("$Pause = Get-GuardPause") < end.index(skip) < end.index("Start-ScheduledTask -TaskName $name")
    assert skip + '$name"; $Unstarted += $name; continue }' in end
    assert end.index(skip) < end.index("$Held = $Unstarted; Save-Held $Held")
