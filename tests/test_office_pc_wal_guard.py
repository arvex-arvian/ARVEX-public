"""WAL guard (#2357): fake file sizes only, no Gitea, no database, no real push.

The nightly checkpoint that empties the WAL is tested in test_backup_wal_checkpoint.py.
"""

import importlib.util
import json
import pathlib
import types

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
_spec = importlib.util.spec_from_file_location("wal_guard", OFFICE / "wal_guard.py")
wg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wg)

MB = 1024 * 1024
NOW = 1_000_000


class FakeWal:
    """Stands in for gitea.db-wal: only `stat()`, so a test can never open a database. None: missing file."""

    def __init__(self, size=None, error=FileNotFoundError):
        self.size, self.error = size, error

    def stat(self):
        if self.size is None:
            raise self.error
        return types.SimpleNamespace(st_size=self.size)


class Env:
    def __init__(self, tmp_path):
        self.state = tmp_path / "wal_guard_state.json"
        self.pushes, self.logs = [], []
        self.wal = FakeWal(10 * MB)

    def run(self, now=NOW):
        return wg.check(lambda title, msg: self.pushes.append((title, msg)), self.logs.append, now=now,
                        state_path=self.state, wal_path=self.wal)

    def saved(self):
        return json.loads(self.state.read_text(encoding="utf-8"))


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_under_the_limit_pushes_nothing(env):
    env.wal = FakeWal(133 * MB)
    assert env.run() == "ok"
    assert env.pushes == [] and env.saved() == {"wal_mb": 133.0, "over": False, "at": NOW}


def test_exactly_the_limit_pushes_nothing(env):
    env.wal = FakeWal(wg.WAL_ALERT_MB * MB)
    assert env.run() == "ok"
    assert env.pushes == []


def test_over_the_limit_pushes_once_with_its_size_and_the_runbook_section(env):
    env.wal = FakeWal(1900 * MB)
    assert env.run() == "pushed"
    assert len(env.pushes) == 1
    title, msg = env.pushes[0]
    assert "1900 MB" in msg and '"WAL push arrived"' in msg and "runbook" in msg
    assert env.saved()["over"] is True


def test_one_push_per_episode_and_a_drop_rearms_it(env):
    env.wal = FakeWal(600 * MB)
    assert env.run(NOW) == "pushed"
    env.wal = FakeWal(900 * MB)
    assert env.run(NOW + 600) == "told"
    assert env.run(NOW + 86400) == "told"  # however long it lasts
    assert len(env.pushes) == 1
    env.wal = FakeWal(0)  # the 2am checkpoint or a restart emptied it
    assert env.run(NOW + 90000) == "back under"
    assert env.run(NOW + 90600) == "ok"
    env.wal = FakeWal(501 * MB)
    assert env.run(NOW + 91200) == "pushed"
    assert len(env.pushes) == 2


def test_a_push_that_failed_is_tried_again_next_round(env):
    env.wal = FakeWal(800 * MB)
    sent = []

    def push(title, msg):  # dl.push: False when notify.py failed or hung
        sent.append(title)
        return len(sent) > 1

    def run(now):
        return wg.check(push, env.logs.append, now=now, state_path=env.state, wal_path=env.wal)

    assert run(NOW) == "push failed" and env.saved()["over"] is False
    assert run(NOW + 600) == "pushed"
    assert run(NOW + 1200) == "told"
    assert len(sent) == 2


@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError, OSError])
def test_a_missing_or_unreadable_wal_pushes_nothing_and_keeps_the_episode(env, error):
    env.wal = FakeWal(None, error)
    assert env.run() == "no data"
    assert env.pushes == [] and not env.state.exists()
    env.wal = FakeWal(700 * MB)
    assert env.run(NOW + 600) == "pushed"
    env.wal = FakeWal(None, error)
    assert env.run(NOW + 1200) == "no data"  # a reading that failed does not end the episode
    env.wal = FakeWal(700 * MB)
    assert env.run(NOW + 1800) == "told"
    assert len(env.pushes) == 1


@pytest.mark.parametrize("text", ["", "{not json", "[1, 2]"])
def test_a_broken_state_file_starts_clean(env, text):
    env.state.write_text(text, encoding="utf-8")
    env.wal = FakeWal(700 * MB)
    assert env.run() == "pushed"
    assert env.saved()["over"] is True


def test_a_broken_state_file_starts_from_its_bak(env):
    env.wal = FakeWal(700 * MB)
    env.run(NOW)  # saved with a .bak
    env.state.write_text("", encoding="utf-8")  # cut off mid-write
    assert env.run(NOW + 600) == "told"  # the .bak still says this episode was pushed
    assert len([p for p in env.pushes if p[0] == wg.TITLE]) == 1


def test_the_push_has_no_path_url_or_token(env):
    env.wal = FakeWal(1900 * MB)
    env.run()
    text = (env.pushes[0][0] + env.pushes[0][1] + env.state.read_text(encoding="utf-8")).lower()
    for bad in ("http", "token", "c:", "/", "\\"):
        assert bad not in text, bad


def test_wal_mb_reads_only_the_file_size(tmp_path):
    wal = tmp_path / "gitea.db-wal"
    wal.write_bytes(b"\0" * (MB + MB // 2))
    assert wg.wal_mb(wal) == 1.5
    assert wg.wal_mb(tmp_path / "missing-wal") is None


def test_the_guard_never_opens_a_database():
    code = (OFFICE / "wal_guard.py").read_text(encoding="utf-8")
    assert "sqlite3" not in code and "checkpoint(" not in code.lower() and "open(" not in code


def test_limit_and_path_are_constants():
    assert wg.WAL_ALERT_MB == 500
    assert str(wg.WAL).replace("/", "\\").lower().endswith(r"gitea\data\gitea.db-wal")


def test_runs_first_in_the_round_before_any_gitea_call():
    text = (OFFICE / "lead_guards.py").read_text(encoding="utf-8")
    assert text.count("wal_guard.check(dl.push, dl.log)") == 1
    assert text.index("wal_guard.check(") < text.index("docker_guard.check(") < text.index("speed_guard.check(")
