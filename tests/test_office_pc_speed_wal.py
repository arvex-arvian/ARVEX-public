"""Speed guard, Gitea's write log (#1570): fake file sizes only, no Gitea, no database, no push."""

import json

import pytest

from tests.test_office_pc_speed_guard import NOW, Env, FakeWal, sg

MB = 1024 * 1024


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def saved(env):
    return json.loads(env.state.read_text(encoding="utf-8"))


def test_small_wal_is_saved_and_not_slow(env):
    env.wal = FakeWal(int(12.34 * MB))
    assert env.run(NOW) == "ok"
    assert saved(env)["wal_mb"] == 12.3 and saved(env)["slow"] is False
    assert env.pushes == []


def test_large_wal_for_one_round_pushes_nothing(env):
    env.wal = FakeWal(445 * MB)
    assert env.run(NOW) == "slow"
    assert env.pushes == [] and saved(env)["wal_mb"] == 445.0 and saved(env)["slow"] is True


def test_large_wal_two_rounds_in_a_row_pushes_its_size(env):
    env.wal = FakeWal(445 * MB)
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert len(env.pushes) == 1 and "445 MB" in env.pushes[0][1] and "WAL" in env.pushes[0][1]
    assert env.run(NOW + 1200) == "waiting"  # at most every 2 hours
    assert env.run(NOW + 600 + 7200) == "pushed"
    assert len(env.pushes) == 2


def test_wal_draining_says_fast_again_once(env):
    env.wal = FakeWal(445 * MB)
    env.run(NOW)
    env.run(NOW + 600)
    env.wal = FakeWal(10 * MB)
    assert env.run(NOW + 1200) == "fast again"
    assert "WAL 10 MB" in env.pushes[-1][1]
    assert env.run(NOW + 1800) == "ok"
    assert len(env.pushes) == 2


def test_exactly_the_limit_is_not_slow(env):
    env.wal = FakeWal(int(sg.SLOW_WAL_MB * MB))
    assert env.run(NOW) == "ok"


@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError, OSError])
def test_missing_or_unreadable_wal_is_null_and_no_push(env, error):
    env.wal = FakeWal(None, error)
    assert env.run(NOW) == "ok"
    assert env.run(NOW + 600) == "ok"
    assert saved(env)["wal_mb"] is None and env.pushes == []


def test_missing_wal_does_not_hide_another_slow_reading(env):
    env.wal = FakeWal(None)
    env.hq = 9.0
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert "WAL" not in env.pushes[0][1]


def test_old_state_file_without_wal_mb(env):
    env.state.write_text(json.dumps({"hq": 1.0, "gitea": 0.3, "round": 40, "slow": True, "streak": 1}),
                         encoding="utf-8")
    env.wal = FakeWal(445 * MB)
    assert env.run(NOW) == "pushed"  # its streak carries on
    assert saved(env)["wal_mb"] == 445.0


def test_wal_mb_reads_only_the_file_size(tmp_path):
    wal = tmp_path / "gitea.db-wal"
    wal.write_bytes(b"\0" * (MB + MB // 2))
    assert sg.wal_mb(wal) == 1.5
    assert sg.wal_mb(tmp_path / "missing-wal") is None


def test_no_secret_in_state_or_push(env):
    env.hq = 9.0
    env.wal = FakeWal(445 * MB)
    env.run(NOW)
    env.run(NOW + 600)
    text = env.state.read_text(encoding="utf-8") + env.pushes[0][1]
    assert "token" not in text.lower() and "http" not in text.lower() and "gitea.db" not in text.lower()


def test_limits_and_path_are_constants():
    assert sg.SLOW_WAL_MB == 300.0
    assert str(sg.WAL).replace("/", "\\").lower().endswith(r"gitea\data\gitea.db-wal")
