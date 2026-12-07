import sqlite3
from pathlib import Path

import pytest

from arvex.config import DEFAULT_DB_PATH, Settings
from arvex.store import MIGRATIONS, Store, StoreError, StoreVersionError


def _add_notes(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT)")


def _broken(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE half_done (id INTEGER)")
    raise RuntimeError("boom")


def _tables(store: Store) -> set[str]:
    return {r["name"] for r in store.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_fresh_database_gets_all_migrations(tmp_path: Path) -> None:
    with Store(tmp_path / "arvex.db") as store:
        assert store.version == len(MIGRATIONS)
        assert "meta" in _tables(store)


def test_reopen_is_a_noop(tmp_path: Path) -> None:
    path = tmp_path / "arvex.db"
    with Store(path) as store:
        store.execute("INSERT INTO meta VALUES ('k', 'v')")
    with Store(path) as store:
        assert store.version == len(MIGRATIONS)
        assert [tuple(r) for r in store.execute("SELECT key, value FROM meta")] == [("k", "v")]


def test_upgrade_runs_only_missing_migrations(tmp_path: Path) -> None:
    path = tmp_path / "arvex.db"
    with Store(path, MIGRATIONS[:1]) as store:
        store.execute("INSERT INTO meta VALUES ('k', 'v')")
    with Store(path, [*MIGRATIONS[:1], _add_notes]) as store:
        assert store.version == 2
        assert "notes" in _tables(store)
        assert len(store.execute("SELECT * FROM meta")) == 1


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    path = tmp_path / "arvex.db"
    Store(path, MIGRATIONS[:1]).close()
    with pytest.raises(StoreError):
        Store(path, [*MIGRATIONS[:1], _broken])
    with Store(path, MIGRATIONS[:1]) as store:
        assert store.version == 1
        assert "half_done" not in _tables(store)


def test_newer_version_errors_and_file_is_untouched(tmp_path: Path) -> None:
    path = tmp_path / "arvex.db"
    with Store(path, [*MIGRATIONS[:1], _add_notes]):
        pass
    before = path.read_bytes()
    with pytest.raises(StoreVersionError, match="newer"):
        Store(path, MIGRATIONS[:1])
    assert path.read_bytes() == before


def test_missing_folder_is_created(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "arvex.db"
    Store(path).close()
    assert path.is_file()


def test_built_on_one_thread_used_from_executor_worker(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    with Store(tmp_path / "a.db") as store, ThreadPoolExecutor(1) as pool:
        rows = pool.submit(store.execute, "SELECT 1").result()
        assert rows[0][0] == 1


def test_failed_begin_raises_store_error(tmp_path: Path) -> None:
    path = tmp_path / "a.db"
    with Store(path):
        pass
    blocker = sqlite3.connect(path, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(StoreError):
            Store(path, [*MIGRATIONS, _add_notes], timeout=0)
    finally:
        blocker.close()


def test_db_path_setting(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ARVEX_DB_PATH", raising=False)
    assert Settings.from_env(tmp_path / "none.env").db_path == DEFAULT_DB_PATH
    monkeypatch.setenv("ARVEX_DB_PATH", str(tmp_path / "x.db"))
    assert Settings.from_env(tmp_path / "none.env").db_path == tmp_path / "x.db"
