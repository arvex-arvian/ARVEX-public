"""The nightly WAL checkpoint (#2357): backup_private.py `checkpoint`, on a temporary SQLite file in WAL mode.

No Gitea: each test makes its own small database with a write log, as Gitea's gitea.db has.
"""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

GITEA = Path(__file__).resolve().parents[1] / "scripts" / "gitea"
_spec = importlib.util.spec_from_file_location("backup_private", GITEA / "backup_private.py")
bp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bp)


@pytest.fixture
def wal_db(tmp_path):
    """gitea.db in WAL mode with about 2 MB in its write log, held by a connection that stays open (as a running
    Gitea's would until it stops) with checkpoints off, so the log is not folded in when the writer closes."""
    db = tmp_path / "gitea.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE issue (id INTEGER PRIMARY KEY, body TEXT)")
    con.executemany("INSERT INTO issue (body) VALUES (?)", [("x" * 1000,) for _ in range(2000)])
    con.commit()
    yield db, con
    con.close()


def wal(db: Path) -> Path:
    return db.with_name(db.name + "-wal")


def test_checkpoint_empties_the_wal_and_keeps_every_row(wal_db, capsys):
    db, writer = wal_db  # left open: closing the last connection would fold the log in by itself
    before = round(wal(db).stat().st_size / 1024**2, 1)
    assert before > 1
    assert bp.main(["checkpoint", "--gitea-db", str(db)]) == 0
    assert capsys.readouterr().out.strip() == f"WAL {before:g} MB before, 0 MB after"
    assert wal(db).stat().st_size == 0
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 2000
    con.close()


def test_checkpoint_truncates_a_wal_another_connection_keeps_open(wal_db):
    db, writer = wal_db  # a reader with nothing in flight does not block TRUNCATE
    before, after = bp.wal_checkpoint(db)
    assert before > 1 and after == 0.0 and wal(db).stat().st_size == 0


def test_a_database_still_being_read_fails_with_a_problem_line(wal_db, capsys):
    db, writer = wal_db
    reader = sqlite3.connect(db)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM issue").fetchone()  # a read in flight pins the log
    try:
        assert bp.main(["checkpoint", "--gitea-db", str(db)]) == 1
    finally:
        reader.close()
    out = capsys.readouterr().out
    assert out.startswith("PROBLEM: could not checkpoint gitea.db")
    assert wal(db).stat().st_size > 0  # nothing lost: the log is still there for the next night


def test_a_missing_database_is_a_problem_and_is_never_created(tmp_path, capsys):
    db = tmp_path / "gitea.db"
    assert bp.main(["checkpoint", "--gitea-db", str(db)]) == 1
    assert capsys.readouterr().out.startswith("PROBLEM: no Gitea database at")
    assert not db.exists() and not wal(db).exists()


def test_a_junk_file_is_a_problem_not_a_crash(tmp_path, capsys):
    db = tmp_path / "gitea.db"
    db.write_bytes(b"not a database" * 100)
    assert bp.main(["checkpoint", "--gitea-db", str(db)]) == 1
    assert capsys.readouterr().out.startswith("PROBLEM: could not checkpoint gitea.db")


def _code(name: str) -> str:
    text = (GITEA / name).read_text(encoding="utf-8")
    return "\n".join(line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#"))


def test_backup_checkpoints_only_after_a_confirmed_stop_and_before_the_dump():
    code = _code("backup.ps1")
    stop = code.index("Stop-Service gitea -ErrorAction Stop; $Window.gitea_stopped = Stamp")
    call = ('if ($Window.gitea_stopped) { $Problems += @(Invoke-WalCheckpoint $Config.python $Helper '
            '"$Root\\data\\gitea.db") }')
    assert code.count("Invoke-WalCheckpoint") == 1 and call in code
    check = code.index(call)
    assert stop < check < code.index("$Helper counts") < code.index('gitea.exe" dump') < code.index("} finally {")
    assert code.rindex("if ($Config) {", 0, check) > stop  # needs the python from backup.config.json


def test_the_checkpoint_step_logs_the_sizes_and_a_failure_is_a_problem_not_a_stop():
    code = _code("backup-steps.ps1")
    body = code[code.index("function Invoke-WalCheckpoint($Python, $Helper, $Db) {"):]
    body = body[:body.index("\n}")]
    assert "& $Python $Helper checkpoint --gitea-db $Db" in body
    assert ('{ Say "checkpoint: $raw" } else { "WAL checkpoint failed ($LASTEXITCODE): $raw" }') in body
    assert "exit" not in body and "throw" not in body and "$Problems" not in body  # the caller adds the line


def test_the_setup_copies_the_helper_that_holds_the_checkpoint():
    assert '"$PSScriptRoot\\backup_common.py"' in (GITEA / "backup-setup.ps1").read_text(encoding="utf-8")
