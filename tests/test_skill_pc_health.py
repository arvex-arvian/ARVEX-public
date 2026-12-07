import asyncio

import pytest

from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.pc_health import Battery, Disk, PcHealthSkill

GB = 1_000_000_000


class FakeReader:
    """Follows the HealthReader protocol; `values` can be changed between ticks, `broken` makes a reading raise."""

    def __init__(self, battery="full", disks=None, cpu=12.0, memory=40.0):  # battery=None: no battery
        self.values = {"battery": Battery(80, True) if battery == "full" else battery,
                       "disks": [Disk("C", 50.0, 120 * GB)] if disks is None else disks,
                       "cpu": cpu, "memory": memory}
        self.broken: set[str] = set()

    def _get(self, key):
        if key in self.broken:
            raise OSError("no sensor")
        return self.values[key]

    def battery(self):
        return self._get("battery")

    def disks(self):
        return self._get("disks")

    def cpu(self):
        return self._get("cpu")

    def memory(self):
        return self._get("memory")


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=None):
        self.sent.append(text)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def health(monkeypatch):
    monkeypatch.delenv("ARVEX_PC_HEALTH_ALERTS", raising=False)
    monkeypatch.setenv("SystemDrive", "C:")
    ctx = SkillContext(notifier=FakeNotifier())
    skill = PcHealthSkill()
    skill.reader = FakeReader()
    skill.clock = Clock()
    assert skill.setup(ctx)
    return skill, ctx


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


def test_skill_is_discovered():
    assert PcHealthSkill in discover()


@pytest.mark.parametrize("text, expected", [
    ("How's the PC doing?", "status"),
    ("Hey ARVEX, PC status", "status"),
    ("how's my computer", "status"),
    ("turn on PC health alerts", "on"),
    ("Turn off PC health alerts.", "off"),
])
def test_match(text, expected):
    assert PcHealthSkill().match(text) == expected


@pytest.mark.parametrize("text", ["how's the weather", "how's the PC game going to end today", "turn on the lights"])
def test_match_ignores_other_requests(text):
    assert find_skill([PcHealthSkill()], text) is None


async def test_summary_with_battery(health):
    skill, ctx = health
    assert await say(skill, ctx, "how's the PC doing") == (
        "All good. CPU at 12 percent, memory at 40 percent, C drive has 120 gigabytes free, "
        "battery at 80 and charging.")


async def test_summary_without_battery(health):
    skill, ctx = health
    skill.reader = FakeReader(battery=None)
    said = await say(skill, ctx, "PC status")
    assert "battery" not in said and "can't read" not in said and said.startswith("All good.")


async def test_summary_says_heads_up_first(health):
    skill, ctx = health
    skill.reader = FakeReader(battery=Battery(15, False), cpu=95.0, disks=[Disk("C", 4.0, 5 * GB)])
    said = await say(skill, ctx, "PC status")
    assert said.startswith("Heads up: ")
    assert "the CPU is at 95 percent" in said and "the C drive is nearly full" in said
    assert "the battery is at 15 percent and not charging" in said
    assert "All good" not in said


async def test_summary_when_a_reading_raises(health):
    skill, ctx = health
    skill.reader.broken = {"cpu", "battery", "disks"}
    said = await say(skill, ctx, "PC status")
    assert "I can't read the CPU or the disk or the battery." in said
    assert "memory at 40 percent" in said


async def test_summary_reports_the_system_drive(health):
    skill, ctx = health
    skill.reader = FakeReader(disks=[Disk("D", 50.0, 1 * GB), Disk("C", 50.0, 2 * GB)])
    said = await say(skill, ctx, "PC status")
    assert "C drive has 2 gigabytes free" in said and "D drive has" not in said


async def test_alerts_off_by_default(health):
    skill, ctx = health
    skill.reader = FakeReader(battery=Battery(5, False))
    assert skill.alerts_on is False
    assert await skill.tick() == []
    assert ctx.notifier.sent == []


async def test_env_turns_alerts_on_at_start(monkeypatch):
    monkeypatch.setenv("ARVEX_PC_HEALTH_ALERTS", "1")
    skill = PcHealthSkill()
    skill.reader = FakeReader(battery=Battery(5, False))
    skill.interval = 3600
    ctx = SkillContext(notifier=FakeNotifier())
    assert skill.setup(ctx)
    try:
        assert skill.alerts_on
        for _ in range(100):
            if ctx.notifier.sent:
                break
            await asyncio.sleep(0.01)
        assert len(ctx.notifier.sent) == 1
    finally:
        await skill.close()


def count_passes(skill):
    """Wrap tick() so a test can wait for the checker's own pass, with no sleeping.

    Returns the event the wrapper sets after each pass, and the real tick() for the test's own passes.
    """
    done = asyncio.Event()
    real_tick = skill.tick

    async def tick():
        try:
            return await real_tick()
        finally:
            done.set()

    skill.tick = tick
    return done, real_tick


async def test_voice_on_and_off(health):
    # "turn on" starts the real checker. Its first pass runs while the battery is fine and the test waits for
    # it, so the test's own pass is the only one that can see the low battery (the order is fixed, not luck).
    skill, ctx = health
    skill.interval = 3600  # the checker makes one pass, then sleeps for the rest of the test
    first_pass, real_tick = count_passes(skill)
    assert await say(skill, ctx, "turn on PC health alerts") == "PC health alerts on."
    assert skill.alerts_on
    await asyncio.wait_for(first_pass.wait(), 5)
    assert ctx.notifier.sent == []
    skill.reader = FakeReader(battery=Battery(5, False))
    assert len(await real_tick()) == 1
    assert len(ctx.notifier.sent) == 1
    assert await say(skill, ctx, "turn off PC health alerts") == "PC health alerts off."
    assert not skill.alerts_on
    skill.reader = FakeReader(battery=Battery(4, False))
    assert await real_tick() == []
    assert len(ctx.notifier.sent) == 1
    await skill.close()


async def test_voice_on_sends_one_alert_whichever_pass_sees_it_first(health):
    # The battery is already low when alerts go on: the checker's pass sends the one alert and the test's
    # own pass finds it already fired.
    skill, ctx = health
    skill.interval = 3600
    skill.reader = FakeReader(battery=Battery(5, False))
    first_pass, real_tick = count_passes(skill)
    await say(skill, ctx, "turn on PC health alerts")
    await asyncio.wait_for(first_pass.wait(), 5)
    assert await real_tick() == []
    assert len(ctx.notifier.sent) == 1
    await skill.close()


async def test_battery_alert_fires_once_and_again_after_recovery(health):
    skill, ctx = health
    skill.alerts_on = True
    values = skill.reader.values
    values["battery"] = Battery(19, False)
    await skill.tick()
    assert ctx.notifier.sent == ["Heads up, the battery is at 19 percent and not charging."]
    await skill.tick()
    values["battery"] = Battery(18, False)
    await skill.tick()
    assert len(ctx.notifier.sent) == 1  # no spam
    values["battery"] = Battery(24, False)  # 25 is recovered, 24 is not
    await skill.tick()
    values["battery"] = Battery(10, False)
    await skill.tick()
    assert len(ctx.notifier.sent) == 1
    values["battery"] = Battery(10, True)  # charging is recovered
    await skill.tick()
    values["battery"] = Battery(10, False)
    await skill.tick()
    assert len(ctx.notifier.sent) == 2


async def test_battery_charging_does_not_alert(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader.values["battery"] = Battery(5, True)
    await skill.tick()
    assert ctx.notifier.sent == []


async def test_disk_alert_names_the_letter_and_recovers(health):
    skill, ctx = health
    skill.alerts_on = True
    values = skill.reader.values
    values["disks"] = [Disk("C", 50.0, GB), Disk("D", 9.0, GB)]
    await skill.tick()
    await skill.tick()
    assert ctx.notifier.sent == ["Heads up, the D drive has under 10 percent free."]
    values["disks"] = [Disk("C", 50.0, GB), Disk("D", 11.9, GB)]  # 12 is recovered, 11.9 is not
    await skill.tick()
    values["disks"] = [Disk("C", 50.0, GB), Disk("D", 9.0, GB)]
    await skill.tick()
    assert len(ctx.notifier.sent) == 1
    values["disks"] = [Disk("C", 50.0, GB), Disk("D", 12.0, GB)]
    await skill.tick()
    values["disks"] = [Disk("C", 50.0, GB), Disk("D", 9.0, GB)]
    await skill.tick()
    assert len(ctx.notifier.sent) == 2


@pytest.mark.parametrize("field, label", [("cpu", "the CPU"), ("memory", "memory")])
async def test_sustained_load_needs_five_minutes(health, field, label):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader.values[field] = 95.0
    await skill.tick()  # t = 0
    skill.clock.now += 299
    await skill.tick()  # 4 min 59 s
    assert ctx.notifier.sent == []
    skill.clock.now += 1
    await skill.tick()
    assert ctx.notifier.sent == [f"Heads up, {label} has been above 90 percent for 5 minutes."]
    skill.clock.now += 600
    await skill.tick()  # still high: no spam
    assert len(ctx.notifier.sent) == 1


async def test_a_dip_restarts_the_five_minutes(health):
    skill, ctx = health
    skill.alerts_on = True
    values = skill.reader.values
    values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 200
    values["cpu"] = 50.0
    await skill.tick()
    skill.clock.now += 200
    values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 299
    await skill.tick()
    assert ctx.notifier.sent == []
    skill.clock.now += 1
    await skill.tick()
    assert len(ctx.notifier.sent) == 1


async def test_load_recovers_below_eighty_and_fires_again(health):
    skill, ctx = health
    skill.alerts_on = True
    values = skill.reader.values
    values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 300
    await skill.tick()
    assert len(ctx.notifier.sent) == 1
    values["cpu"] = 85.0  # under 90 but not under 80: still counts as fired
    await skill.tick()
    values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 300
    await skill.tick()
    assert len(ctx.notifier.sent) == 1
    values["cpu"] = 79.0
    await skill.tick()
    values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 300
    await skill.tick()
    assert len(ctx.notifier.sent) == 2


async def test_readers_that_raise_never_crash_a_tick(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader.broken = {"battery", "disks", "cpu", "memory"}
    assert await skill.tick() == []
    assert ctx.notifier.sent == []


async def test_unreadable_cpu_breaks_the_run_of_high_readings(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader.values["cpu"] = 95.0
    await skill.tick()
    skill.clock.now += 200
    skill.reader.broken = {"cpu"}
    await skill.tick()
    skill.reader.broken = set()
    skill.clock.now += 200
    await skill.tick()
    assert ctx.notifier.sent == []


async def test_one_failing_reading_does_not_hide_another(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader = FakeReader(battery=Battery(5, False))
    skill.reader.broken = {"cpu"}
    await skill.tick()
    assert len(ctx.notifier.sent) == 1


async def test_notifier_that_raises_does_not_crash_or_resend(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader = FakeReader(battery=Battery(5, False))
    calls = []

    async def boom(text, urgency=None):
        calls.append(text)
        raise RuntimeError("down")

    ctx.notifier.notify = boom
    await skill.tick()
    await skill.tick()
    assert len(calls) == 1


async def test_no_notifier_yet_loses_nothing(health):
    skill, ctx = health
    skill.alerts_on = True
    skill.reader = FakeReader(battery=Battery(5, False))
    notifier, ctx.notifier = ctx.notifier, None
    assert await skill.tick() == []
    ctx.notifier = notifier
    assert len(await skill.tick()) == 1


async def test_checker_loop_survives_a_failing_tick(health):
    skill, ctx = health
    skill.interval = 0.01
    calls = []

    async def tick():
        calls.append(1)
        raise RuntimeError("bad pass")

    skill.tick = tick
    await skill.run(ctx, "on")
    await asyncio.sleep(0.1)
    await skill.close()
    assert len(calls) >= 2


async def test_close_never_hangs_when_its_cancel_lands_as_a_step_finishes(health):
    # Before Python 3.12, asyncio.wait_for swallows a cancel that arrives just as the call it waits on
    # finishes. close() must still stop the checker, not wait out the sleep (#946).
    skill, ctx = health
    skill.interval = 3600
    skill.reader = FakeReader(battery=Battery(5, False))
    closing = []

    async def notify(text, urgency=None):
        closing.append(asyncio.ensure_future(skill.close()))

    ctx.notifier.notify = notify
    await skill.run(ctx, "on")
    for _ in range(100):
        if closing:
            break
        await asyncio.sleep(0.01)
    await asyncio.wait_for(closing[0], 5)
    assert skill._task is None
