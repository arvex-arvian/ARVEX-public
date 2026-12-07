"""#1665 part 2: a fresh paused report from PRIVATE keeps "Runner offline" quiet (office alarm and ARVEX's own
office alerts); a stale one, or DILSHAN-2 offline, is told as before. Fake Gitea, fake ntfy, the report in tmp."""

from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch import runner_report
from arvex.watch.office_read import read_office
from tests.test_office_alarm import FakeGitea, World

OFFLINE = "A test runner is offline."


class TwoRunners(FakeGitea):
    """DILSHAN-2 and PRIVATE, each online or offline."""

    def __init__(self, clock):
        super().__init__(clock)
        self.online = {"DILSHAN-2": True, "PRIVATE": False}

    async def call(self, method, path, params=None, body=None):
        if path != "/actions/runners":
            return await super().call(method, path, params, body)
        self.calls.append((method, path))
        return {"runners": [{"id": i, "name": n, "status": "online" if up else "offline", "busy": False}
                            for i, (n, up) in enumerate(self.online.items(), 1)]}


def report(minutes_old, state="paused", name="PRIVATE"):
    """A report DILSHAN saved `minutes_old` ago, by the real clock (the read side uses it)."""
    came = datetime.now(timezone.utc) - timedelta(minutes=minutes_old)
    runner = {"state": state, "reason": "in use", "since": runner_report._iso(came - timedelta(minutes=1))}
    runner_report.DEFAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    runner_report.save_report(runner_report.DEFAULT_PATH, name, runner_report.parse_runner(runner, came), came)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.gitea = TwoRunners(lambda: w.now)
    return w


async def told_offline(world, minutes):
    await world.run()
    await world.run(minutes)
    return [text for text, _ in world.ntfy.sent if text == OFFLINE]


async def test_private_offline_12_minutes_with_a_1_minute_old_pause_report_is_not_told(world):
    report(1)
    assert await told_offline(world, 12) == []


@pytest.mark.parametrize("state", ["paused", "draining"])
async def test_a_draining_or_paused_report_both_count(world, state):
    report(1, state)
    assert await told_offline(world, 6) == []


async def test_private_offline_20_minutes_with_a_16_minute_old_report_is_told_as_before(world):
    report(16)
    assert await told_offline(world, 20) == [OFFLINE]


async def test_no_report_or_a_running_report_is_told_as_before(world, tmp_path):
    assert await told_offline(world, 6) == [OFFLINE]
    other = World(tmp_path / "again")
    other.gitea = TwoRunners(lambda: other.now)
    report(1, "running")
    assert await told_offline(other, 6) == [OFFLINE]


async def test_dilshan_2_offline_is_told_while_private_is_on_a_reported_pause(world):
    report(1)
    world.gitea.online = {"DILSHAN-2": False, "PRIVATE": False}
    assert await told_offline(world, 6) == [OFFLINE]


async def test_arvex_office_alerts_leave_a_paused_private_out_too(tmp_path):
    gitea = TwoRunners(lambda: datetime.now(timezone.utc))
    snapshot, _ = await read_office(gitea)
    assert [r.online for r in snapshot.runners] == [True, False]
    report(1)
    snapshot, failed = await read_office(gitea)
    assert [r.online for r in snapshot.runners] == [True] and "runners" not in failed


def test_the_alarms_read_the_file_the_beat_route_writes():
    """The route saves next to rc_beats.json; the alarms read DEFAULT_PATH (moved to tmp for tests by conftest)."""
    from arvex.phone_limits import RC_DATA
    from arvex.watch.rc_warm import BEATS_FILE

    written = (RC_DATA / BEATS_FILE).with_name(runner_report.REPORT_FILE)
    assert written == runner_report.PROJECT_ROOT / "data" / runner_report.REPORT_FILE
