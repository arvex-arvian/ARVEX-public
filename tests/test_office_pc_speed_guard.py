"""Speed guard (#1571): fake clocks, fake HTTP, a fake WAL file, no Gitea, no push.

The health page row and the Delivery Lead round tests are in test_office_pc_speed_row.py, the WAL ones (#1570) and
the no-secrets test in test_office_pc_speed_wal.py.
"""

import importlib.util
import json
import pathlib
import types

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sg = load_module("speed_guard")

NOW = 1_000_000


class FakeWal:
    """Stands in for gitea.db-wal: only `stat()`, so a test can never open a database. None bytes: missing file."""

    def __init__(self, size=None, error=FileNotFoundError):
        self.size, self.error = size, error

    def stat(self):
        if self.size is None:
            raise self.error
        return types.SimpleNamespace(st_size=self.size)


class Clock:
    """Each call moves time on by the next step, so a timed call takes `step` seconds."""

    def __init__(self):
        self.t = 0.0
        self.step = 0.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.calls % 2 == 0:  # the second reading of a pair (the end)
            self.t += self.step
        return self.t


class Env:
    def __init__(self, tmp_path):
        self.state = tmp_path / "speed.json"
        self.rounds = tmp_path / "round.json"
        self.pushes, self.logs = [], []
        self.hq, self.gitea, self.round = 1.0, 0.3, 40
        self.clock = Clock()
        self.wal = FakeWal(20 * 1024 * 1024)  # never the real C:\gitea\data\gitea.db-wal, even on the office PC
        self.fail = None
        self.write_round()

    def write_round(self):
        self.rounds.write_text(json.dumps({"round_seconds": self.round}), encoding="utf-8")

    def run(self, now):
        self.write_round()
        env = self

        def hq_fetch():
            env.clock.step = env.hq
            if env.fail == "hq":
                raise TimeoutError

        def call(method, path, timeout=None):
            env.clock.step = env.gitea
            if env.fail == "gitea":
                raise TimeoutError
            return []

        return sg.check(call, lambda t, m: self.pushes.append((t, m)), self.logs.append, now=now, hq_fetch=hq_fetch,
                        clock=self.clock, state_path=self.state, round_path=self.rounds, wal_path=self.wal)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_under_limits_no_push(env):
    assert env.run(NOW) == "ok"
    assert env.run(NOW + 600) == "ok"
    assert env.pushes == []
    saved = json.loads(env.state.read_text(encoding="utf-8"))
    assert (saved["hq"], saved["gitea"], saved["round"], saved["slow"]) == (1.0, 0.3, 40, False)


def test_one_slow_reading_no_push(env):
    env.hq = 9.0
    assert env.run(NOW) == "slow"
    assert env.pushes == []


def test_two_slow_in_a_row_push_once(env):
    env.hq = 9.0
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert len(env.pushes) == 1
    assert "HQ took 9 s" in env.pushes[0][1]


def test_slow_gitea_and_long_round_count(env):
    env.gitea = 6.0
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert "Gitea took 6 s" in env.pushes[0][1]
    env.gitea, env.round = 0.3, 591
    env.run(NOW + 1200)  # Gitea fast again but the round is long: still slow, nothing new pushed or cleared
    assert len(env.pushes) == 1
    assert json.loads(env.state.read_text(encoding="utf-8"))["slow"] is True


def test_long_round_alone_pushes(env):
    env.round = 591
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert "10 min" in env.pushes[0][1]


def test_a_fast_round_between_resets_the_count(env):
    env.hq = 9.0
    env.run(NOW)
    env.hq = 1.0
    env.run(NOW + 600)
    env.hq = 9.0
    assert env.run(NOW + 1200) == "slow"
    assert env.pushes == []


def test_repeats_only_every_two_hours(env):
    env.hq = 9.0
    env.run(NOW)
    env.run(NOW + 600)
    assert env.run(NOW + 600 + 7200 - 1) == "waiting"
    assert len(env.pushes) == 1
    assert env.run(NOW + 600 + 7200) == "pushed"
    assert len(env.pushes) == 2


def test_fast_again_pushes_once(env):
    env.hq = 9.0
    env.run(NOW)
    env.run(NOW + 600)
    env.hq = 1.0
    assert env.run(NOW + 1200) == "fast again"
    assert env.pushes[-1][0] == "ARVEX office is fast again"
    assert env.run(NOW + 1800) == "ok"
    assert len(env.pushes) == 2


def test_no_fast_again_without_an_alarm(env):
    env.hq = 9.0
    env.run(NOW)  # slow once, never told
    env.hq = 1.0
    assert env.run(NOW + 600) == "ok"
    assert env.pushes == []


def test_timeout_counts_as_slow(env):
    env.fail = "gitea"
    env.run(NOW)
    assert env.run(NOW + 600) == "pushed"
    assert json.loads(env.state.read_text(encoding="utf-8"))["gitea"] == sg.TIMEOUT
    env.fail = "hq"
    env.pushes.clear()
    assert env.run(NOW + 10_000) == "pushed"
    assert "HQ took 30 s" in env.pushes[0][1]


@pytest.mark.parametrize("junk", ["{not json", "[1, 2]", '{"streak": "x", "told": "y"}', ""])
def test_corrupt_state_starts_clean(env, junk):
    env.state.write_text(junk, encoding="utf-8")
    assert env.run(NOW) == "ok"
    assert json.loads(env.state.read_text(encoding="utf-8"))["streak"] == 0


def test_missing_round_file_is_no_data(env):
    env.rounds.unlink()
    assert sg.last_round(env.rounds) is None
    assert sg.check(lambda *a, **k: [], lambda *a: None, lambda *a: None, now=NOW, hq_fetch=lambda: None,
                    clock=env.clock, state_path=env.state, round_path=env.rounds, wal_path=env.wal) == "ok"
    assert json.loads(env.state.read_text(encoding="utf-8"))["round"] is None
