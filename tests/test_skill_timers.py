"""Timers and alarms (#92): a fake clock, a fake notifier and a fake hub. No microphone, speakers or waiting."""

import asyncio
from datetime import datetime, timedelta

from arvex.commands import stop_command
from arvex.notify.policy import Urgency
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.timers import (
    SAID_NO_ALARMS,
    SAID_NO_STOPWATCH,
    SAID_NO_TIMERS,
    SAID_NOT_FOUND,
    SAID_STOPWATCH_RUNNING,
    SAID_STOPWATCH_STARTED,
    SAID_TOO_LONG,
    SAID_TOO_MANY,
    SAID_TOO_SHORT,
    TimerSkill,
    parse_command,
    spoken_duration,
)
from arvex.tools import Tier, ToolContext

START = datetime(2026, 10, 26, 22, 0, 0)


class Clock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


class FakeNotifier:
    def __init__(self, error=None):
        self.sent = []
        self.error = error

    async def notify(self, text, urgency=None):
        if self.error:
            raise self.error
        self.sent.append((text, urgency))


class FakeHub:
    def __init__(self):
        self.messages = []
        self.handlers = []

    async def broadcast(self, message):
        self.messages.append(message)

    def on_message(self, handler):
        self.handlers.append(handler)


def build(clock=None, notifier=None, hub=None):
    clock = clock or Clock()
    notifier = FakeNotifier() if notifier is None else notifier
    hub = hub or FakeHub()
    skill = TimerSkill(clock=clock)
    assert skill.setup(SkillContext(hub=hub, notifier=notifier))
    return skill, clock, notifier, hub


async def stop(skill):
    if skill._task is not None:
        skill._task.cancel()
        await asyncio.gather(skill._task, return_exceptions=True)


def test_ten_minute_timer_fires_once_at_ten_minutes():
    async def go():
        skill, clock, notifier, _ = build()
        assert await skill.set_timer(600) == ("Timer set. 10 minutes.", True)
        clock.advance(minutes=9, seconds=59)
        assert await skill.tick() == 0
        assert notifier.sent == []
        clock.advance(seconds=1)
        assert await skill.tick() == 1
        assert notifier.sent == [("Your 10 minute timer is done.", Urgency.URGENT)]
        clock.advance(minutes=5)
        assert await skill.tick() == 0
        assert len(notifier.sent) == 1
        await stop(skill)
    asyncio.run(go())


def test_two_named_timers_fire_on_their_own_time():
    async def go():
        skill, clock, notifier, _ = build()
        assert (await skill.set_timer(480, "Pasta"))[0] == "Pasta timer set. 8 minutes."
        await skill.set_timer(360, "eggs")
        clock.advance(minutes=6)
        await skill.tick()
        assert [t for t, _ in notifier.sent] == ["Your eggs timer is done."]
        clock.advance(minutes=2)
        await skill.tick()
        assert [t for t, _ in notifier.sent] == ["Your eggs timer is done.", "Your pasta timer is done."]
        await stop(skill)
    asyncio.run(go())


def test_how_long_left():
    async def go():
        skill, clock, _, _ = build()
        assert skill.left() == SAID_NO_TIMERS
        await skill.set_timer(480, "pasta")
        clock.advance(minutes=3, seconds=40)
        assert skill.left() == "4 minutes 20 seconds on the pasta timer."
        await skill.set_timer(600)
        clock.advance(seconds=20)
        assert skill.left() == "4 minutes on the pasta timer, and 9 minutes 40 seconds on the 10 minute timer."
        assert skill.left("pasta") == "4 minutes on the pasta timer."
        assert skill.left("rice") == SAID_NOT_FOUND
        await stop(skill)
    asyncio.run(go())


def test_one_unnamed_timer_left():
    async def go():
        skill, clock, _, _ = build()
        await skill.set_timer(65)
        assert skill.left() == "1 minute 5 seconds left."
        clock.advance(seconds=64, microseconds=500000)
        assert skill.left() == "1 second left."
        await stop(skill)
    asyncio.run(go())


def test_cancel_one_needs_no_name_two_asks_and_cancelled_never_fires():
    async def go():
        skill, clock, notifier, _ = build()
        assert (await skill.cancel())[0] == SAID_NO_TIMERS
        await skill.set_timer(480, "pasta")
        assert await skill.cancel() == ("Cancelled the pasta timer.", True)
        await skill.set_timer(480, "pasta")
        await skill.set_timer(360, "eggs")
        said, _ = await skill.cancel()
        assert said == "Which one, eggs or pasta?"
        assert len(skill.items) == 2
        assert await skill.cancel("eggs") == ("Cancelled the eggs timer.", True)
        assert await skill.cancel("rice") == (SAID_NOT_FOUND, False)
        clock.advance(hours=1)
        await skill.tick()
        assert [t for t, _ in notifier.sent] == ["Your pasta timer is done."]
        await stop(skill)
    asyncio.run(go())


def test_alarm_at_seven_set_at_ten_pm_rings_next_morning_as_urgent():
    async def go():
        skill, clock, notifier, _ = build()
        assert await skill.set_alarm("07:00") == ("Alarm set for 7 a.m. tomorrow.", True)
        clock.now = datetime(2026, 10, 27, 6, 59, 59)
        assert await skill.tick() == 0
        clock.now = datetime(2026, 10, 27, 7, 0, 0)
        assert await skill.tick() == 1
        assert notifier.sent == [("Good morning. It's 7 a.m., your alarm.", Urgency.URGENT)]
        await stop(skill)
    asyncio.run(go())


def test_alarm_later_today_and_afternoon_wording():
    async def go():
        skill, clock, notifier, _ = build(Clock(datetime(2026, 10, 26, 9, 0, 0)))
        assert (await skill.set_alarm("15:30"))[0] == "Alarm set for 3:30 p.m. today."
        clock.now = datetime(2026, 10, 26, 15, 30)
        await skill.tick()
        assert notifier.sent == [("It's 3:30 p.m., your alarm.", Urgency.URGENT)]
        assert (await skill.set_alarm("09:00"))[0] == "Alarm set for 9 a.m. tomorrow."  # today's has passed
        assert (await skill.set_alarm("25:00"))[1] is False
        assert (await skill.set_alarm(None))[1] is False
        await stop(skill)
    asyncio.run(go())


def test_limits():
    async def go():
        skill, clock, _, _ = build()
        assert await skill.set_timer(0.5) == (SAID_TOO_SHORT, False)
        assert await skill.set_timer(24 * 3600 + 1) == (SAID_TOO_LONG, False)
        assert (await skill.set_timer(24 * 3600))[1] is True
        assert (await skill.set_timer(None))[1] is False
        assert (await skill.set_timer(True))[1] is False
        assert (await skill.set_timer(float("nan")))[1] is False
        for _ in range(9):
            assert (await skill.set_timer(60))[1] is True
        assert await skill.set_timer(60) == (SAID_TOO_MANY, False)
        assert await skill.set_alarm("07:00") == (SAID_TOO_MANY, False)
        clock.advance(minutes=2)  # fired ones free their place
        await skill.tick()
        assert (await skill.set_timer(60))[1] is True
        await stop(skill)
    asyncio.run(go())


def test_hub_message_on_set_cancel_fire_and_reconnect():
    async def go():
        skill, clock, _, hub = build()
        await skill.set_timer(600, "pasta")
        assert hub.messages[-1] == {"type": "timer", "items": [{
            "id": 1, "kind": "timer", "label": "pasta", "ends_at": (START + timedelta(minutes=10)).timestamp(),
            "total_s": 600}]}
        await skill.cancel()
        assert hub.messages[-1] == {"type": "timer", "items": []}
        await skill.set_timer(5)
        clock.advance(seconds=5)
        await skill.tick()
        assert hub.messages[-1] == {"type": "timer", "items": []}
        await skill.set_timer(60)
        before = len(hub.messages)
        await hub.handlers[0]({"type": "face_shown", "face": "jarvis"})
        assert len(hub.messages) == before + 1 and len(hub.messages[-1]["items"]) == 1
        await hub.handlers[0]({"type": "other"})
        assert len(hub.messages) == before + 1
        await stop(skill)
    asyncio.run(go())


def test_items_are_sorted_soonest_first_in_the_message():
    async def go():
        skill, _, _, hub = build()
        await skill.set_timer(600, "soup")
        await skill.set_timer(60, "tea")
        assert [i["label"] for i in hub.messages[-1]["items"]] == ["tea", "soup"]
        await stop(skill)
    asyncio.run(go())


def test_notifier_failure_still_fires_once_and_continues():
    async def go():
        skill, clock, _, _ = build(notifier=FakeNotifier(error=OSError("boom")))
        await skill.set_timer(5)
        await skill.set_timer(6)
        clock.advance(seconds=10)
        assert await skill.tick() == 2
        assert skill.items == []
        assert await skill.tick() == 0
        await stop(skill)
    asyncio.run(go())


def test_waits_while_the_notifier_is_not_built():
    async def go():
        clock = Clock()
        skill = TimerSkill(clock=clock)
        ctx = SkillContext(hub=FakeHub())
        skill.setup(ctx)
        await skill.set_timer(5)
        clock.advance(seconds=10)
        assert await skill.tick() == 0
        assert len(skill.items) == 1  # not lost
        ctx.notifier = notifier = FakeNotifier()
        assert await skill.tick() == 1 and notifier.sent
        await stop(skill)
    asyncio.run(go())


def test_background_checker_fires_a_timer_then_rests_and_restarts():
    async def go():
        clock = Clock()
        notifier = FakeNotifier()
        skill = TimerSkill(clock=clock, interval=0.01)
        skill.setup(SkillContext(notifier=notifier))
        await skill.set_timer(5)
        clock.advance(seconds=5)
        for _ in range(100):
            if notifier.sent:
                break
            await asyncio.sleep(0.01)
        assert len(notifier.sent) == 1
        await asyncio.sleep(0.05)
        assert skill._task.done()  # nothing left to watch
        await skill.set_timer(5)  # and it starts again
        assert not skill._task.done()
        await stop(skill)
    asyncio.run(go())


def test_voice_commands_are_matched_without_claude():
    assert parse_command("How long left?").action == "left"
    assert parse_command("hey ARVEX, how much time is left on the pasta timer").name == "pasta"
    ask = parse_command("Cancel the pasta timer.")
    assert (ask.action, ask.name, ask.kind) == ("cancel", "pasta", "timer")
    assert parse_command("cancel the alarm").kind == "alarm"
    assert parse_command("cancel my timer").name == ""
    assert parse_command("how long is the left bank river") is None
    assert parse_command("cancel my subscription to the timer magazine") is None
    assert parse_command("set a timer for ten minutes") is None


def test_skill_matches_and_runs():
    async def go():
        skill, *_ = build()
        await skill.set_timer(90, "tea")
        found = find_skill([skill], "How long left?")
        assert found and await skill.run(SkillContext(), found[1]) == "1 minute 30 seconds on the tea timer."
        assert find_skill([skill], "what's the weather") is None
        found = find_skill([skill], "cancel the alarm")
        assert await skill.run(SkillContext(), found[1]) == SAID_NO_ALARMS
        found = find_skill([skill], "cancel the timer")
        assert await skill.run(SkillContext(), found[1]) == "Cancelled the tea timer."
        await stop(skill)
    asyncio.run(go())


def test_tools_say_the_skills_sentences():
    async def go():
        skill, *_ = build()
        tools = {t.name: t for t in skill.tools()}
        assert set(tools) == {"set_timer", "set_alarm", "timers_left", "cancel_timer"}
        assert all(t.tier is Tier.SAFE for t in tools.values())
        ctx = ToolContext(cancelled=asyncio.Event())
        result = await tools["set_timer"].run({"seconds": 600, "label": "pasta"}, ctx)
        assert result.ok and result.text == "Pasta timer set. 10 minutes."
        result = await tools["timers_left"].run({}, ctx)
        assert result.text == "10 minutes on the pasta timer."
        assert (await tools["cancel_timer"].run({"label": "pasta", "kind": "bogus"}, ctx)).ok
        assert (await tools["set_alarm"].run({"at": "07:00"}, ctx)).ok
        ctx.cancelled.set()
        assert not (await tools["set_timer"].run({"seconds": 60}, ctx)).ok
        await stop(skill)
    asyncio.run(go())


def test_off_with_arvex_timers_0(monkeypatch):
    monkeypatch.setenv("ARVEX_TIMERS", "0")
    hub = FakeHub()
    assert TimerSkill().setup(SkillContext(hub=hub)) is False
    assert hub.handlers == []


def test_skill_is_discovered():
    assert TimerSkill in discover()


def test_spoken_duration():
    assert spoken_duration(1) == "1 second"
    assert spoken_duration(3725) == "1 hour 2 minutes 5 seconds"
    assert spoken_duration(86400) == "24 hours"


def test_labels_are_cleaned():
    async def go():
        skill, *_ = build()
        said, _ = await skill.set_timer(60, "  The <b>Pasta</b>! " + "x" * 100)
        assert "<" not in said and len(skill.items[0].label) <= 30
        await stop(skill)
    asyncio.run(go())


def test_timer_rings_in_quiet_hours_with_a_real_notifier():
    from arvex.notify import Notifier, parse_quiet_hours

    class Channel:
        name, configured = "spoken", True

        def __init__(self):
            self.sent = []

        async def send(self, text, urgency):
            self.sent.append(text)
            return True

    async def go():
        channel = Channel()
        clock = Clock()  # 22:00, inside the quiet hours
        notifier = Notifier([channel], parse_quiet_hours("21:00-07:00"), presence=lambda: 1.0,
                            wall_clock=clock)
        skill, clock, _, _ = build(clock=clock, notifier=notifier)
        await skill.set_timer(600)
        clock.advance(minutes=10)
        assert await skill.tick() == 1
        assert channel.sent == ["Your 10 minute timer is done."]
        assert not notifier.held
        await stop(skill)
    asyncio.run(go())


def test_a_slow_announcement_does_not_delay_the_next():
    class SlowFirst(FakeNotifier):
        async def notify(self, text, urgency=None):
            if "pasta" in text:
                await asyncio.sleep(3600)
            await super().notify(text, urgency)

    async def go():
        skill, clock, notifier, _ = build(notifier=SlowFirst())
        await skill.set_timer(60, "pasta")
        await skill.set_timer(60, "tea")
        clock.advance(minutes=1)
        task = asyncio.ensure_future(skill.tick())
        await asyncio.sleep(0.05)
        assert [t for t, _ in notifier.sent if "tea" in t]  # announced while pasta still waits
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await stop(skill)
    asyncio.run(go())


# ---------------------------------------------------------------- the stopwatch (#708)


def test_stopwatch_start_query_stop():
    async def go():
        skill, clock, _, _ = build()
        assert await skill.start_stopwatch() == (SAID_STOPWATCH_STARTED, True)
        clock.advance(minutes=4, seconds=12, microseconds=900000)
        assert skill.stopwatch_time() == "4 minutes 12 seconds."
        clock.advance(hours=1)
        assert await skill.stop_stopwatch() == ("Stopwatch stopped at 1 hour 4 minutes 12 seconds.", True)
        assert skill.stopwatch is None
        assert skill.stopwatch_time() == SAID_NO_STOPWATCH
    asyncio.run(go())


def test_stopwatch_already_running_is_not_reset():
    async def go():
        skill, clock, _, hub = build()
        await skill.start_stopwatch()
        clock.advance(minutes=2)
        before = len(hub.messages)
        assert await skill.start_stopwatch() == (SAID_STOPWATCH_RUNNING, False)
        assert len(hub.messages) == before
        assert skill.stopwatch_time() == "2 minutes."
    asyncio.run(go())


def test_stopwatch_query_or_stop_with_none_running():
    async def go():
        skill, _, _, hub = build()
        assert skill.stopwatch_time() == SAID_NO_STOPWATCH
        assert await skill.stop_stopwatch() == (SAID_NO_STOPWATCH, False)
        assert hub.messages == []
    asyncio.run(go())


def test_stopwatch_needs_no_checker_and_is_outside_the_limit():
    async def go():
        skill, *_ = build()
        await skill.start_stopwatch()
        assert skill._task is None  # nothing to fire, so no background loop
        for _ in range(10):
            assert (await skill.set_timer(60))[1] is True
        assert (await skill.set_timer(60))[0] == SAID_TOO_MANY
        assert skill.stopwatch is not None
        await stop(skill)
    asyncio.run(go())


def test_stopwatch_face_message_on_start_stop_and_reconnect():
    async def go():
        skill, clock, _, hub = build()
        running = {"id": 1, "kind": "stopwatch", "label": "", "started_at": START.timestamp()}
        await skill.start_stopwatch()
        assert hub.messages[-1] == {"type": "timer", "items": [running]}
        await skill.set_timer(60, "tea")
        assert [i["kind"] for i in hub.messages[-1]["items"]] == ["stopwatch", "timer"]  # the stopwatch first
        assert hub.messages[-1]["items"][1]["id"] == 2  # ids never clash
        before = len(hub.messages)
        clock.advance(seconds=30)
        skill.stopwatch_time()
        assert len(hub.messages) == before  # never sent just because time passed
        await hub.handlers[0]({"type": "face_shown", "face": "jarvis"})
        assert len(hub.messages) == before + 1 and hub.messages[-1]["items"][0] == running
        await skill.cancel("tea")
        assert hub.messages[-1]["items"] == [running]
        await skill.stop_stopwatch()
        assert hub.messages[-1] == {"type": "timer", "items": []}
        await stop(skill)
    asyncio.run(go())


def test_a_timer_firing_keeps_the_stopwatch_on_the_face():
    async def go():
        skill, clock, _, hub = build()
        await skill.start_stopwatch()
        await skill.set_timer(5)
        clock.advance(seconds=5)
        assert await skill.tick() == 1
        assert [i["kind"] for i in hub.messages[-1]["items"]] == ["stopwatch"]
        await stop(skill)
    asyncio.run(go())


def test_stopwatch_guest_sees_and_stops_only_their_own():
    async def go():
        skill, clock, _, _ = build()
        await skill.start_stopwatch()  # Dilshan's
        clock.advance(seconds=10)
        assert skill.stopwatch_time(guest=True) == SAID_NO_STOPWATCH
        assert await skill.stop_stopwatch(guest=True) == (SAID_NO_STOPWATCH, False)
        assert skill.stopwatch is not None
        assert await skill.start_stopwatch(guest=True) == (SAID_STOPWATCH_RUNNING, False)
        await skill.stop_stopwatch()
        await skill.start_stopwatch(guest=True)  # the guest's own
        clock.advance(seconds=3)
        assert skill.stopwatch_time(guest=True) == "3 seconds."
        assert skill.stopwatch_time() == "3 seconds."  # Dilshan sees every one
        assert (await skill.stop_stopwatch(guest=True))[1] is True
    asyncio.run(go())


def test_stopwatch_voice_commands_are_matched():
    for said in ("start a stopwatch", "Start the stopwatch.", "ARVEX, start timing", "start timing please"):
        assert parse_command(said).action == "stopwatch_start", said
    for said in ("How long has it been?", "stopwatch time", "how long on the stopwatch?"):
        assert parse_command(said).action == "stopwatch_time", said
    for said in ("Stop the stopwatch.", "stop timing", "hey arvex stop my stopwatch"):
        assert parse_command(said).action == "stopwatch_stop", said


def test_stopwatch_non_triggers():
    assert parse_command("stop") is None
    assert parse_command("how long has it been since my last reminder") is None
    assert parse_command("how long left").action == "left"
    ask = parse_command("cancel the timer")
    assert (ask.action, ask.kind) == ("cancel", "timer")
    assert parse_command("start timing my run on strava") is None
    assert parse_command("what is a stopwatch") is None


def test_stopwatch_by_voice_through_the_skill():
    async def go():
        skill, clock, _, _ = build()
        await skill.set_timer(600, "tea")

        async def say(text):
            found = find_skill([skill], text)
            assert found is not None, text
            return await skill.run(SkillContext(), found[1])

        assert await say("start a stopwatch") == SAID_STOPWATCH_STARTED
        assert await say("start timing") == SAID_STOPWATCH_RUNNING
        clock.advance(minutes=4, seconds=12)
        assert await say("how long has it been?") == "4 minutes 12 seconds."
        assert await say("how long left") == "5 minutes 48 seconds on the tea timer."
        assert await say("stop the stopwatch") == "Stopwatch stopped at 4 minutes 12 seconds."
        assert await say("stopwatch time") == SAID_NO_STOPWATCH
        assert await say("stop timing") == SAID_NO_STOPWATCH
        assert await say("cancel the timer") == "Cancelled the tea timer."
        assert find_skill([skill], "stop") is None
        await stop(skill)
    asyncio.run(go())


def test_stopwatch_phrases_reach_the_timer_skill_among_all_skills(monkeypatch):
    monkeypatch.setenv("ARVEX_TIMERS", "1")
    skills = load_skills(SkillContext())
    for said in ("start a stopwatch", "start the stopwatch", "start timing", "how long has it been",
                 "stopwatch time", "how long on the stopwatch", "stop the stopwatch", "stop timing"):
        found = find_skill(skills, said)
        assert found is not None and found[0].name == "timers", said


def test_stopwatch_off_with_arvex_timers_0(monkeypatch):
    monkeypatch.setenv("ARVEX_TIMERS", "0")
    skills = load_skills(SkillContext())
    assert "timers" not in {s.name for s in skills}
    found = find_skill(skills, "start a stopwatch")
    assert found is None or found[0].name != "timers"


def test_every_normal_way_to_cancel_is_matched_without_claude():  # #728
    for said, name, kind in (
            ("can you cancel the timer", "", "timer"),
            ("could you clear my alarm", "", "alarm"),
            ("cancel the timer now", "", "timer"),
            ("cancel the pasta timer sir", "pasta", "timer"),
            ("stop the timer", "", "timer"),
            ("turn off the alarm", "", "alarm"),
            ("kill the timer", "", "timer"),
            ("Would you stop the pasta timer for me, please?", "pasta", "timer")):
        ask = parse_command(said)
        assert ask is not None and (ask.action, ask.name, ask.kind) == ("cancel", name, kind), said
    for said in ("how long left now", "time left sir"):
        assert parse_command(said).action == "left", said


def test_cancel_words_leave_other_sentences_alone():  # #728
    for said in ("stop", "stop everything", "why did the timer stop", "how do I cancel a timer on my phone",
                 "turn off the lights", "kill switch"):
        assert parse_command(said) is None, said
    for said in ("stop the stopwatch", "stop timing", "can you stop the stopwatch"):
        assert parse_command(said).action == "stopwatch_stop", said


def test_stop_the_timer_says_the_cancel_the_timer_line():  # #728
    async def go():
        skill, *_ = build()

        async def say(text):
            found = find_skill([skill], text)
            assert found is not None, text
            return await skill.run(SkillContext(), found[1])

        assert await say("stop the timer") == await say("cancel the timer") == SAID_NO_TIMERS
        for said in ("stop the timer", "turn off the timer", "kill the timer", "can you cancel the timer"):
            await skill.set_timer(90, "tea")
            assert await say(said) == "Cancelled the tea timer.", said
        await skill.set_timer(90, "pasta")
        assert await say("cancel the pasta timer sir") == "Cancelled the pasta timer."
        assert await say("turn off the alarm") == SAID_NO_ALARMS
        await stop(skill)
    asyncio.run(go())


def test_cancel_phrases_reach_the_timer_skill_among_all_skills(monkeypatch):  # #728
    monkeypatch.setenv("ARVEX_TIMERS", "1")
    skills = load_skills(SkillContext())
    for said in ("stop the timer", "turn off the alarm", "kill the timer", "can you cancel the timer",
                 "cancel the pasta timer sir", "how long left now"):
        found = find_skill(skills, said)
        assert found is not None and found[0].name == "timers", said


def test_kill_switch_phrases_still_win():  # #728
    for said in ("stop everything", "stop all", "kill switch"):
        assert stop_command(said) == "stop", said
        assert find_skill([TimerSkill()], said) is None, said
