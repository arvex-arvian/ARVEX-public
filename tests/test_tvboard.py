"""Alerts and job status on the TV (#84): the board, the face channel, the notifier side send and the jobs feed."""

import asyncio
import logging
from datetime import datetime, time
from types import SimpleNamespace

import pytest

from arvex.config import Settings
from arvex.jobs import FINISHED, RUNNING, JobManager
from arvex.monitors import Monitor
from arvex.notify import Notifier, Urgency
from arvex.notify.channels import FaceChannel
from arvex.notify.notifier import NOT_CONFIGURED
from arvex.screens import ScreenPlan
from arvex.tvboard import (
    HOLD_SECONDS,
    MASKED,
    MAX_TV_TEXT,
    PRIVATE_SECONDS,
    TvBoard,
    board_of,
    configured_tv,
    split_title,
    tv_safe,
)
from arvex.vault.redact import REDACTOR

from .fakes import RecordingHub
from .test_notify import Clock, FakeChannel

MAIN, TOP, TV = Monitor(1, 0, 0, 1920, 1080, primary=True), Monitor(2, 0, -1080, 1920, 1080), Monitor(3, 1920, 0,
                                                                                                    3840, 2160)
NOON = datetime(2026, 11, 9, 21, 4).timestamp()


class Rig:
    """A board with fake screens, a fake clock and a recording hub."""

    def __init__(self, tv=3, face=1, side=(2, 3), monitors=(MAIN, TOP, TV)):
        self.hub = RecordingHub()
        self.now = NOON
        self.mono = 0.0
        self.tv = tv
        self.monitors = list(monitors)
        self.reads = 0
        self.guest_at = None
        by_number = {m.number: m for m in self.monitors}
        self.screens = SimpleNamespace(
            plan=ScreenPlan(by_number.get(face), (), tuple(self.monitors)), on=True,
            by_number={n: object() for n in side if n != face and n in by_number})
        self.cancelled = 0
        self.board = TvBoard(self.hub, lambda: self.screens, lambda: self.tv, self.read,
                             lambda: self.guest_at, clock=lambda: self.now, mono=lambda: self.mono)
        self.board.cancel_urgent = self.cancel

    def read(self):
        self.reads += 1
        return list(self.monitors)

    def cancel(self):
        self.cancelled += 1
        return True

    def alerts(self):
        return self.hub.of_type("alert")

    async def settle(self):
        """Wait for the board's background updates (job events, startup, a guest turn).

        A task can be done while its done callback (which takes it out of `_tasks`) is still queued on the loop. On
        Python 3.12 `gather()` over only-done tasks finishes eagerly, so `await gather(...)` then returns without
        yielding and the queued callback never gets its turn: this loop spun for ever (#2069, a 40-minute hang on
        Windows, where the loop's ordering left a task in that state). One `sleep(0)` per round lets the callbacks
        run. The 5 s limit fails this one test if an update never finishes; a spin that never yields can't be timed
        out, so the round count catches that instead of hanging the run."""

        async def drain():
            for _ in range(10_000):
                if not self.board._tasks:
                    return
                await asyncio.gather(*self.board._tasks, return_exceptions=True)
                await asyncio.sleep(0)
            raise AssertionError(f"the board's updates never settled: {[t.get_name() for t in self.board._tasks]}")

        await asyncio.wait_for(drain(), 5)  # not asyncio.timeout: Python 3.10 is supported


async def test_settle_returns_when_a_done_task_still_waits_for_its_callback():
    """#2069: the state that hung the run, made on purpose: a tracked task is done, its done callback still queued."""
    rig = Rig()
    loop = asyncio.get_running_loop()
    woke = loop.create_future()
    loop.call_soon(woke.set_result, None)  # queued before the task's first step, so it wakes us before the callback

    async def quick():
        return None

    rig.board._track(quick(), "arvex-tv-test")
    await woke
    assert rig.board._tasks and all(t.done() for t in rig.board._tasks)  # done, still tracked
    await asyncio.wait_for(rig.settle(), 2)
    assert not rig.board._tasks


# --- text safety ------------------------------------------------------------------------------------------------
def test_tv_safe_masks_codes_and_tokens_and_cuts_to_120():
    assert tv_safe("Your code is 482913") == f"Your code is {MASKED}"
    assert tv_safe("CI: token ghp_abcdefghijklmnopqrstuvwx leaked") == f"CI: token {MASKED} leaked"
    assert tv_safe("build 12345 done") == "build 12345 done"  # short numbers stay
    assert len(tv_safe("word " * 100)) <= MAX_TV_TEXT
    assert tv_safe("  a\n\n b  ") == "a b"


def test_tv_safe_runs_the_vault_redaction():
    REDACTOR.learn("hunter2pass")
    try:
        assert "hunter2pass" not in tv_safe("login hunter2pass failed")
    finally:
        REDACTOR.clear()


@pytest.mark.parametrize("text, wanted", [
    ("CI failed: arvex main: tests red", ("CI failed", "arvex main: tests red")),
    ("Build finished - the tests passed", ("Build finished", "the tests passed")),
    ("Time to stretch", ("ARVEX", "Time to stretch")),
    ("x" * 41 + ": body", ("ARVEX", "x" * 41 + ": body")),
    ("Nothing after:", ("ARVEX", "Nothing after:")),
    ("Reminder at 9:30 call mum", ("ARVEX", "Reminder at 9:30 call mum")),  # a time is not a title
    ("https://ci.example.com is down", ("ARVEX", "https://ci.example.com is down")),
    ("Reminder at 9:30: call mum", ("Reminder at 9:30", "call mum")),
])
def test_split_title(text, wanted):
    assert split_title(text) == wanted


def test_configured_tv_prefers_the_setting_over_the_nickname():
    assert configured_tv(SimpleNamespace(tv_screen="3", monitor_names="5:tv")) == 3
    assert configured_tv(SimpleNamespace(tv_screen="", monitor_names="1:left,5:tv")) == 5
    assert configured_tv(SimpleNamespace(tv_screen="", monitor_names="")) is None


def test_setting_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_TV_SCREEN", "3")
    assert Settings.from_env(tmp_path / "missing.env").tv_screen == "3"
    monkeypatch.setenv("ARVEX_TV_SCREEN", "")
    assert Settings.from_env(tmp_path / "missing.env").tv_screen == ""
    for bad in ("tv", "0", "12"):
        monkeypatch.setenv("ARVEX_TV_SCREEN", bad)
        with pytest.raises(ValueError, match="ARVEX_TV_SCREEN"):
            Settings.from_env(tmp_path / "missing.env")


# --- where it goes ----------------------------------------------------------------------------------------------
async def test_face_on_the_tv_gets_the_card_over_the_websocket():
    rig = Rig(face=3, side=(2,))
    assert await rig.board.alert("CI failed: arvex main: tests red", urgent=False)
    assert rig.alerts() == [{"type": "alert", "id": rig.alerts()[0]["id"], "title": "CI failed",
                             "text": "arvex main: tests red", "at": int(NOON), "urgent": False,
                             "hold_s": HOLD_SECONDS}]
    assert rig.hub.tv is None and rig.hub.states() == []  # the face's state never changes


async def test_side_screen_tv_gets_it_through_health_only():
    rig = Rig(face=1, side=(2, 3))
    assert await rig.board.alert("Build finished: all green", urgent=False)
    assert rig.alerts() == []  # the main face on another screen shows nothing
    tv = rig.hub.tv
    assert tv["screen"] == 3 and tv["v"] == 1 and tv["running"] == 0 and tv["jobs"] == []
    assert [a["title"] for a in tv["alerts"]] == ["Build finished"]
    assert tv["last"] == {"title": "Build finished", "at": int(NOON)}


async def test_no_tv_set_shows_nothing():
    rig = Rig(tv=None)
    assert not await rig.board.alert("CI failed: red", urgent=False)
    assert rig.alerts() == [] and rig.hub.tv is None and rig.reads == 0
    assert rig.board.last() == "At 9:04: CI failed. red"  # still remembered for "what was that alert?"


async def test_tv_not_on_any_open_window_shows_nothing():
    rig = Rig(face=1, side=(2,))
    assert not await rig.board.alert("x", urgent=False)
    rig.screens.on, rig.screens.by_number = False, {3: object()}  # side screens closed or asleep
    rig.mono += 31
    assert not await rig.board.alert("y", urgent=False)
    assert rig.alerts() == [] and rig.hub.tv is None


async def test_missing_tv_warns_once_and_changes_nothing(caplog):
    rig = Rig(tv=5, face=1)
    with caplog.at_level(logging.WARNING, logger="arvex.tvboard"):
        for _ in range(3):
            assert not await rig.board.alert("CI failed: red", urgent=False)
            rig.mono += 31
    assert [r.message for r in caplog.records].count(
        "The TV is set to screen 5, but that screen isn't connected; no alerts on the TV.") == 1
    assert rig.hub.sent == [] and rig.hub.tv is None


async def test_screens_are_read_at_most_every_30_seconds():
    rig = Rig(face=3)
    for _ in range(5):
        await rig.board.alert("a", urgent=False)
    assert rig.reads == 1
    rig.mono += 31
    await rig.board.alert("b", urgent=False)
    assert rig.reads == 2


async def test_a_tv_connected_later_is_found_after_the_cache():
    rig = Rig(face=1, monitors=(MAIN, TOP))
    rig.screens.by_number = {2: object()}
    assert not await rig.board.alert("a", urgent=False)
    rig.monitors.append(TV)  # Win+K
    rig.screens.by_number[3] = object()
    assert not await rig.board.alert("b", urgent=False)  # cached
    rig.mono += 31
    assert await rig.board.alert("c", urgent=False)


async def test_two_alerts_at_once_on_a_cold_cache_both_show():
    rig = Rig(face=3)
    shown = await asyncio.gather(rig.board.alert("Timer: done", urgent=False),
                                 rig.board.alert("Job finished: the build", urgent=False))
    assert shown == [True, True] and len(rig.alerts()) == 2
    assert rig.reads == 1  # the second waited for the first read instead of reading again


async def test_failed_screen_read_keeps_the_last_layout(caplog):
    rig = Rig(face=3)
    assert await rig.board.alert("a", urgent=False)

    def broken():
        raise OSError("no display API")

    rig.board._read_monitors = broken
    rig.mono += 31
    with caplog.at_level(logging.WARNING, logger="arvex.tvboard"):
        assert await rig.board.alert("b", urgent=False)
    assert "Couldn't read the screens for the TV (OSError)." in caplog.text


async def test_no_readable_monitors_falls_back_to_the_start_up_layout():
    rig = Rig(face=3, monitors=(MAIN, TOP, TV))
    rig.board._read_monitors = lambda: []  # not Windows
    assert await rig.board.alert("a", urgent=False)


# --- private ----------------------------------------------------------------------------------------------------
async def test_guest_heard_recently_hides_the_text():
    rig = Rig(face=3)
    rig.guest_at = NOON - 5 * 60
    await rig.board.alert("CI failed: arvex main: tests red", urgent=True)
    sent = rig.alerts()[-1]
    assert sent == {"type": "alert", "id": sent["id"], "private": True, "count": 1, "at": int(NOON), "urgent": True}
    assert "CI" not in str(rig.hub.sent)
    await rig.board.alert("Second: one", urgent=False)
    assert rig.alerts()[-1]["count"] == 2


async def test_private_side_screen_has_no_title_anywhere():
    rig = Rig(face=1)
    rig.guest_at = NOON - 60
    await rig.board.alert("CI failed: arvex main: tests red", urgent=False)
    assert "CI" not in str(rig.hub.tv) and rig.hub.tv["last"] == {"at": int(NOON)}


async def test_a_guest_heard_long_ago_or_never_shows_text():
    rig = Rig(face=3)
    rig.guest_at = NOON - PRIVATE_SECONDS - 1
    await rig.board.alert("CI failed: red", urgent=False)
    assert rig.alerts()[-1]["title"] == "CI failed"


async def test_private_by_voice_beats_the_automatic_rule():
    rig = Rig(face=3)
    rig.board.private_forced = True
    await rig.board.alert("CI failed: red", urgent=False)
    assert rig.alerts()[-1]["private"] is True
    rig.board.private_forced = False
    rig.guest_at = NOON - 60
    await rig.board.alert("CI failed: red", urgent=False)
    assert rig.alerts()[-1]["title"] == "CI failed"


async def test_keep_the_tv_private_hides_an_urgent_card_already_up():
    rig = Rig(face=3)
    await rig.board.alert("CI failed: arvex main: tests red", urgent=True)
    await rig.board.alert("Build finished: ok", urgent=False)
    first, second = (a["id"] for a in rig.alerts())
    rig.board.private_forced = True
    await rig.board.privacy_changed()
    assert rig.hub.sent[2:] == [
        {"type": "alert_dismiss", "id": first},
        {"type": "alert", "id": first, "private": True, "count": 1, "at": int(NOON), "urgent": True},
        {"type": "alert_dismiss", "id": second},
        {"type": "alert", "id": second, "private": True, "count": 2, "at": int(NOON), "urgent": False},
    ]
    await rig.board.privacy_changed()
    assert len(rig.hub.sent) == 6  # nothing changed, nothing sent again


async def test_a_guest_voice_hides_the_side_screen_cards_already_up():
    rig = Rig(face=1)
    await rig.board.alert("CI failed: arvex main: tests red", urgent=True)
    assert "CI failed" in str(rig.hub.tv)
    rig.guest_at = NOON
    rig.board.guest_heard()
    await rig.settle()
    assert "CI" not in str(rig.hub.tv) and rig.hub.tv["alerts"][0]["private"] is True


async def test_a_guest_turn_runs_the_board_hook():
    from arvex.notify import build_tv_board

    assistant = SimpleNamespace(screens=None, guest_heard_at=None, jobs=None, on_guest=None)
    settings = SimpleNamespace(db_path=None, screen_numbers="", tv_screen="", monitor_names="")
    board = build_tv_board(settings, RecordingHub(), assistant)
    assert assistant.on_guest == board.guest_heard


async def test_alert_text_is_masked_before_it_is_sent():
    rig = Rig(face=3)
    await rig.board.alert("Login code: 994411 for the bank " + "z" * 200, urgent=False)
    sent = rig.alerts()[-1]
    assert "994411" not in str(sent) and len(sent["title"]) + len(sent["text"]) < MAX_TV_TEXT
    assert "994411" not in (rig.board.last() or "")


# --- cards ------------------------------------------------------------------------------------------------------
async def test_at_most_three_cards_and_normal_ones_expire():
    rig = Rig(face=1)
    for n in range(5):
        await rig.board.alert(f"Alert {n}: body", urgent=False)
    assert [a["title"] for a in rig.hub.tv["alerts"]] == ["Alert 2", "Alert 3", "Alert 4"]
    rig.now += HOLD_SECONDS
    await rig.board.alert("Urgent: disk full", urgent=True)
    assert [a["title"] for a in rig.hub.tv["alerts"]] == ["Urgent"]
    rig.now += 3600
    assert rig.board.dismissable()  # an urgent card stays until dismissed


async def test_a_full_board_drops_the_oldest_normal_card_before_an_urgent_one():
    rig = Rig(face=1)
    await rig.board.alert("Disk: full", urgent=True)
    for n in range(3):
        await rig.board.alert(f"Alert {n}: body", urgent=False)
    assert [a["title"] for a in rig.hub.tv["alerts"]] == ["Disk", "Alert 1", "Alert 2"]
    for n in range(2):
        await rig.board.alert(f"Urgent {n}: body", urgent=True)
    assert [a["title"] for a in rig.hub.tv["alerts"]] == ["Disk", "Urgent 0", "Urgent 1"]
    await rig.board.alert("Last: body", urgent=False)  # all three are urgent: the oldest goes
    assert [a["title"] for a in rig.hub.tv["alerts"]] == ["Urgent 0", "Urgent 1", "Last"]


async def test_dismiss_window_and_newest_first():
    rig = Rig(face=3)
    assert not rig.board.dismissable()
    await rig.board.alert("One: a", urgent=False)
    await rig.board.alert("Two: b", urgent=False)
    first, second = (a["id"] for a in rig.alerts())
    assert rig.board.dismissable()
    assert await rig.board.dismiss()
    assert rig.hub.of_type("alert_dismiss") == [{"type": "alert_dismiss", "id": second}]
    rig.now += HOLD_SECONDS
    assert not rig.board.dismissable() and not await rig.board.dismiss()
    assert rig.cancelled == 0


async def test_dismissing_an_urgent_card_stops_the_phone_repeats():
    rig = Rig(face=3)
    await rig.board.alert("CI failed: red", urgent=True)
    await rig.board.alert("Build finished: ok", urgent=False)
    assert await rig.board.dismiss(urgent_only=True)
    assert rig.cancelled == 1
    assert not await rig.board.dismiss(urgent_only=True)


async def test_the_face_a_key_dismisses_by_id():
    rig = Rig(face=3)
    await rig.board.alert("CI failed: red", urgent=True)
    alert_id = rig.alerts()[0]["id"]
    await rig.hub.handle_message({"type": "something_else"})
    rig.hub.on_message(rig.board.on_face_message)
    await rig.hub.handle_message({"type": "alert_dismiss", "id": "nope"})
    await rig.hub.handle_message({"type": "alert_dismiss", "id": 5})
    await rig.hub.handle_message({"type": "alert_dismiss"})
    assert rig.board.dismissable() and rig.cancelled == 0  # only the card named goes, never "the newest"
    await rig.hub.handle_message({"type": "alert_dismiss", "id": alert_id})
    assert not rig.board.dismissable() and rig.cancelled == 1


async def test_switched_off_shows_nothing_and_takes_cards_down():
    rig = Rig(face=3)
    await rig.board.alert("One: a", urgent=True)
    await rig.board.set_on(False)
    assert len(rig.hub.of_type("alert_dismiss")) == 1 and rig.cancelled == 0  # the phone repeats carry on
    assert not await rig.board.alert("Two: b", urgent=False)
    assert len(rig.alerts()) == 1
    assert rig.board.last() == "At 9:04: Two. b"
    await rig.board.set_on(True)
    assert await rig.board.alert("Three: c", urgent=False)


async def test_last_alert_is_for_today_only():
    rig = Rig(tv=None)
    assert rig.board.last() is None
    await rig.board.alert("Time to stretch", urgent=False)
    assert rig.board.last() == "At 9:04: Time to stretch"
    rig.now += 24 * 3600
    assert rig.board.last() is None


# --- jobs -------------------------------------------------------------------------------------------------------
async def test_jobs_feed_the_pc_strip_and_the_side_screen():
    rig = Rig(face=1)  # a fresh board: no alert and no refresh() first
    jobs = JobManager(on_change=rig.board.job_changed)
    gate = asyncio.Event()
    first = jobs.start_task("the build", gate.wait)
    jobs.start_task("the tests", asyncio.Event().wait)
    await asyncio.sleep(0)
    sent = rig.hub.of_type("job")
    assert [(m["title"], m["status"], m["running"]) for m in sent] == [("the build", RUNNING, 1),
                                                                       ("the tests", RUNNING, 2)]
    await rig.settle()
    assert rig.hub.tv["screen"] == 3 and rig.hub.tv["running"] == 2
    gate.set()
    await asyncio.sleep(0.01)
    await rig.settle()
    assert rig.hub.of_type("job")[-1] == {"type": "job", "id": first, "title": "the build", "status": FINISHED,
                                          "running": 1}
    tv = rig.hub.tv
    assert tv["running"] == 1
    assert [(j["title"], j["status"]) for j in tv["jobs"]] == [("the tests", RUNNING), ("the build", FINISHED)]
    assert tv["jobs"][1]["until"] == int(NOON) + HOLD_SECONDS
    rig.now += HOLD_SECONDS
    rig.board._publish("side")
    assert [j["title"] for j in rig.hub.tv["jobs"]] == ["the tests"]  # the finished row dropped off
    await jobs.close()
    await rig.settle()


async def test_the_side_screen_tv_is_read_at_startup():
    rig = Rig(face=1)
    rig.board.start()
    await rig.settle()
    assert rig.hub.tv["screen"] == 3 and rig.hub.tv["alerts"] == [] and rig.reads == 1


async def test_job_rows_follow_a_tv_connected_later():
    rig = Rig(face=1, monitors=(MAIN, TOP))
    rig.screens.by_number = {2: object()}
    jobs = JobManager(on_change=rig.board.job_changed)
    jobs.start_task("the build", asyncio.Event().wait)
    await rig.settle()
    assert rig.hub.tv is None
    rig.monitors.append(TV)  # Win+K
    rig.screens.by_number[3] = object()
    rig.mono += 31
    jobs.start_task("the tests", asyncio.Event().wait)
    await rig.settle()
    assert [j["title"] for j in rig.hub.tv["jobs"]] == ["the tests", "the build"]
    await jobs.close()
    await rig.settle()


async def test_jobs_reach_the_pc_strip_with_no_tv():
    rig = Rig(tv=None)
    jobs = JobManager(on_change=rig.board.job_changed)
    jobs.start_task("the build", asyncio.Event().wait)
    await asyncio.sleep(0)
    assert [m["status"] for m in rig.hub.of_type("job")] == [RUNNING] and rig.hub.tv is None
    await jobs.close()
    await asyncio.sleep(0)
    assert rig.hub.of_type("job")[-1]["status"] == "cancelled" and rig.hub.of_type("job")[-1]["running"] == 0
    await rig.settle()
    assert rig.hub.tv is None


async def test_a_broken_job_listener_never_breaks_a_job(caplog):
    def boom(_job):
        raise RuntimeError("listener")

    async def work():
        return None

    jobs = JobManager(on_change=boom)
    job_id = jobs.start_task("the build", work)
    await asyncio.sleep(0.01)
    assert jobs.get(job_id).status == FINISHED
    assert "A job listener failed" in caplog.text


async def test_a_failed_job_broadcast_is_logged(caplog):
    rig = Rig(tv=None)

    async def broken(_message):
        raise ConnectionError("gone")

    rig.hub.broadcast = broken
    jobs = JobManager(on_change=rig.board.job_changed)
    jobs.start_task("the build", asyncio.Event().wait)
    await rig.settle()
    assert "A job update for the face failed: ConnectionError" in caplog.text
    await jobs.close()
    await rig.settle()


# --- the channel and the notifier -------------------------------------------------------------------------------
def notifier_with_tv(at_pc=False, quiet=None, clock=None, face=3):
    rig = Rig(face=face)
    clock = clock or Clock()
    chans = {n: FakeChannel(n) for n in ("spoken", "desktop", "toast", "telegram", "ntfy")}
    notifier = Notifier([FaceChannel(rig.board), *chans.values()], quiet, lambda: 10.0 if at_pc else 9999.0,
                        clock=clock.mono, wall_clock=clock.wall)
    return notifier, chans, rig


async def test_every_alert_shows_on_the_tv_and_the_routing_is_unchanged():
    notifier, chans, rig = notifier_with_tv(at_pc=True)
    await notifier.notify("CI failed: red")
    assert len(rig.alerts()) == 1
    assert [t for t, _ in chans["spoken"].sent] == ["CI failed: red"]
    assert chans["desktop"].sent == [] and chans["telegram"].sent == []  # the TV never counts as delivered


async def test_away_the_phone_still_gets_it():
    notifier, chans, rig = notifier_with_tv(at_pc=False)
    await notifier.notify("CI failed: red")
    await notifier.notify("Disk full", Urgency.URGENT)
    assert [t for t, _ in chans["telegram"].sent] == ["CI failed: red", "Disk full"]
    assert [t for t, _ in chans["ntfy"].sent] == ["Disk full"]
    assert [a["urgent"] for a in rig.alerts()] == [False, True]


async def test_quiet_hours_hold_the_card_too_and_a_retried_digest_makes_one_card():
    clock = Clock(hour=23)
    notifier, chans, rig = notifier_with_tv(quiet=(time(22), time(7)), clock=clock)
    await notifier.notify("one")
    await notifier.notify("two")
    assert rig.alerts() == []
    clock.hour = 7
    for name in ("spoken", "desktop", "toast", "telegram"):
        chans[name].ok = False
    await notifier.release_held()
    await notifier.release_held()
    assert rig.alerts() == []
    chans["telegram"].ok = True
    await notifier.release_held()
    await notifier.release_held()
    assert [(a["title"], a["text"]) for a in rig.alerts()] == [("2 held alerts", "one; two")]


async def test_send_to_skips_the_tv():
    notifier, _, rig = notifier_with_tv()
    assert await notifier.send_to("face", "message me this") == NOT_CONFIGURED
    assert rig.hub.sent == []


async def test_a_failing_tv_never_stops_the_phone(caplog):
    class Boom:
        name, configured = "face", True

        async def send(self, text, urgency):
            raise RuntimeError("boom")

    chans = {n: FakeChannel(n) for n in ("spoken", "desktop", "toast", "telegram", "ntfy")}
    notifier = Notifier([Boom(), *chans.values()], None, lambda: None)
    await notifier.notify("CI failed: red")
    assert [t for t, _ in chans["telegram"].sent] == ["CI failed: red"]
    assert "Alert on the TV failed: RuntimeError" in caplog.text


async def test_face_channel_catches_board_errors():
    rig = Rig(face=3)

    async def broken(_message):
        raise ConnectionError("gone")

    rig.hub.broadcast = broken
    channel = FaceChannel(rig.board)
    await rig.board.refresh()
    assert channel.configured
    assert await channel.send("x", Urgency.NORMAL) is False


def test_board_of():
    rig = Rig()
    assert board_of(SimpleNamespace(channels={"face": FaceChannel(rig.board)})) is rig.board
    assert board_of(SimpleNamespace(channels={})) is None and board_of(None) is None
