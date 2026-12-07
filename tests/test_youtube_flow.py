"""The Flow clip chain (#1109): the plan, the credit cap, the ledger and the report, with a fake driver and ffmpeg.
No browser, no Flow, no credits and no network."""

import asyncio
import json
from datetime import datetime
from pathlib import Path

import pytest

from arvex.youtube import flow, storyboard
from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.flow import FlowClipFailed, FlowPaidDialog, LogUnreadable

from .test_youtube_storyboard import approve_now, saved_short

NOW = datetime(2026, 11, 2, 10, 0, 0)
TODAY = NOW.date().isoformat()


class FakeDriver:
    def __init__(self, balance=50, cost=10):
        self.balance, self.cost = balance, cost
        self.calls: list[tuple] = []
        self.errors: dict[int, BaseException] = {}  # call number (1-based) -> raised instead of a clip
        self.skip_file: set[int] = set()
        self.after_clip = None  # called after each clip, to change the world mid-run
        self.read_error: BaseException | None = None

    async def open(self):
        pass

    async def credits_left(self):
        if self.read_error:
            raise self.read_error
        return self.balance

    async def clip_cost(self, model):
        return self.cost

    async def make_clip(self, prompt, seconds, start_image, out, timeout):
        self.calls.append((prompt, seconds, start_image, out))
        n = len(self.calls)
        if n in self.errors:
            raise self.errors[n]
        self.balance -= self.cost
        if n not in self.skip_file:
            out.write_bytes(b"mp4")
        if self.after_clip:
            self.after_clip(n)


class FakeFfmpeg:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.error: Exception | None = None

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if self.error:
            raise self.error
        Path(args[-1]).write_bytes(b"png")


def chain_of(folder, driver, cost=10, credits=50, spent=0, cap=50):
    numbers = [s["n"] for s in storyboard.shots_of(storyboard.read(folder))]
    return flow.plan(numbers, flow.read_log(folder), credits, cost, spent, cap)


def run(folder, driver, chain, ffmpeg=None, stop=None, cap=50):
    ffmpeg = ffmpeg or FakeFfmpeg()
    stop = stop or asyncio.Event()
    return asyncio.run(flow.run_chain(folder, driver, chain, stop, cap=cap, now=lambda: NOW, runner=ffmpeg))


@pytest.fixture
def folder(tmp_path):
    f = saved_short(tmp_path, lines=6)
    assert approve_now(f)
    return f


# --- the plan ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("credits,cost,spent,cap,fits", [
    (50, 10, 0, 50, 5),    # the free day: 5 clips of 8 s
    (30, 10, 0, 50, 3),    # Flow shows fewer credits than the setting
    (50, 10, 20, 50, 3),   # the ledger already spent 20 today
    (50, 10, 0, 80, 5),    # a setting above 50 is clamped to 50
    (50, 10, 0, 20, 2),    # a lower setting wins
    (50, 20, 0, 50, 2),    # Fast costs 20: only 2 clips
    (9, 10, 0, 50, 0),     # not enough for one
    (50, 0, 0, 50, 0),     # a cost that reads as zero plans nothing
])
def test_plan_never_goes_over_what_is_left_or_the_cap(credits, cost, spent, cap, fits):
    chain = flow.plan([1, 2, 3, 4, 5, 6], [], credits, cost, spent, cap)
    assert len(chain.shots) == fits
    assert chain.total <= max(0, min(credits, min(cap, 50) - spent))
    assert chain.want == 6 and chain.seconds == fits * 8


def test_a_shot_with_a_row_is_not_planned_again_and_a_failed_one_before_it_breaks_the_chain():
    ok = {"shot": 1, "state": "ok"}
    assert flow.plan([1, 2, 3], [ok], 50, 10, 0, 50).shots == [2, 3]
    assert flow.remaining([1, 2, 3], [ok, {"shot": 2, "state": "failed"}]) is None
    assert flow.remaining([1, 2, 3], [ok, {"shot": 2, "state": "started"}]) is None
    assert flow.plan([1, 2, 3], [ok, {"shot": 2, "state": "failed"}], 50, 10, 0, 50).shots == []


# --- the chain ----------------------------------------------------------------------------------------------------

def test_each_clip_starts_from_the_last_frame_of_the_one_before_and_the_ledger_has_a_row_each(folder):
    driver, ffmpeg = FakeDriver(), FakeFfmpeg()
    result = run(folder, driver, chain_of(folder, driver), ffmpeg)
    assert (result.made, result.total, result.spent, result.stop) == (5, 5, 50, None)
    starts = [c[2] for c in driver.calls]
    assert starts[0] is None
    assert starts[1:] == [flow.last_frame_path(folder, n) for n in (1, 2, 3, 4)]
    assert [c[3] for c in driver.calls] == [folder.path / "clips" / f"shot-0{n}.mp4" for n in range(1, 6)]
    assert all(c[1] == 8 for c in driver.calls)
    assert "Camera:" in driver.calls[0][0]  # the shot's Veo prompt
    assert ffmpeg.calls[0][:4] == ["-sseof", "-0.1", "-i", str(folder.path / "clips" / "shot-01.mp4")]
    rows = flow.read_log(folder)
    assert [(r["shot"], r["state"], r["credits_before"], r["credits_after"]) for r in rows] == [
        (n, "ok", 50 - 10 * (n - 1), 50 - 10 * n) for n in range(1, 6)]
    assert all(r["seconds"] is not None and r["cost"] == 10 for r in rows)


def test_the_cap_holds_even_when_flow_shows_plenty_of_credits(folder):
    driver = FakeDriver(balance=500)
    result = run(folder, driver, chain_of(folder, driver, credits=500, cap=500), cap=20)  # cap 20 on this run
    assert result.made == 2 and result.stop == "cap_reached" and len(driver.calls) == 2


def test_it_stops_when_the_balance_on_screen_no_longer_covers_the_next_clip(folder):
    driver = FakeDriver(balance=50)
    driver.after_clip = lambda n: setattr(driver, "balance", 5)  # something else spent them
    result = run(folder, driver, chain_of(folder, driver))
    assert result.made == 1 and result.stop == "cap_reached" and len(driver.calls) == 1


def test_a_cost_that_jumps_mid_run_stops_the_run_before_the_next_generate(folder):
    driver = FakeDriver()
    driver.after_clip = lambda n: setattr(driver, "cost", 100)
    result = run(folder, driver, chain_of(folder, driver))
    assert result.made == 1 and result.stop == "cost_jumped" and result.detail == {"cost": 100, "planned": 10}
    assert len(driver.calls) == 1


def test_an_edited_storyboard_stops_the_run_before_the_next_clip(folder):
    def edit(n):
        board = json.loads((folder.path / storyboard.BOARD).read_text())
        board["title"] = "changed"
        (folder.path / storyboard.BOARD).write_text(json.dumps(board))
    driver = FakeDriver()
    driver.after_clip = edit
    result = run(folder, driver, chain_of(folder, driver))
    assert result.made == 1 and result.stop == "board_changed" and len(driver.calls) == 1


def test_a_storyboard_that_is_not_approved_makes_nothing(tmp_path):
    f = saved_short(tmp_path, lines=4)  # never approved
    driver = FakeDriver()
    result = run(f, driver, chain_of(f, driver))
    assert result.stop == "board_changed" and driver.calls == [] and flow.read_log(f) == []


def test_stop_set_before_a_clip_makes_no_more_clips(folder):
    stop = asyncio.Event()
    driver = FakeDriver()
    driver.after_clip = lambda n: stop.set()
    result = run(folder, driver, chain_of(folder, driver), stop=stop)
    assert result.made == 1 and result.stop == "stopped" and len(driver.calls) == 1


def test_a_failed_clip_stops_the_chain_counts_as_spent_and_is_never_retried(folder):
    driver = FakeDriver()
    driver.errors[2] = FlowClipFailed("error text in Flow")
    result = run(folder, driver, chain_of(folder, driver))
    assert (result.made, result.stop, result.stop_shot, result.spent) == (1, "failed", 2, 20)
    assert len(driver.calls) == 2  # clip 2 was tried once
    rows = flow.read_log(folder)
    assert [r["state"] for r in rows] == ["ok", "failed"]
    # A second run doesn't start from the failed shot, and the credits count toward today.
    assert flow.remaining([1, 2, 3, 4, 5, 6], rows) is None
    assert flow.spent_on(rows, TODAY) == 20


def test_a_run_cut_off_by_the_kill_switch_leaves_a_started_row_that_counts_as_spent(folder):
    driver = FakeDriver()
    driver.errors[2] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        run(folder, driver, chain_of(folder, driver))
    rows = flow.read_log(folder)
    assert [r["state"] for r in rows] == ["ok", "started"]
    assert flow.spent_on(rows, TODAY) == 20 and flow.remaining([1, 2, 3, 4, 5, 6], rows) is None


def test_a_paid_dialog_stops_the_run_without_another_attempt(folder):
    driver = FakeDriver()
    driver.errors[2] = FlowPaidDialog("a dialog mentions payment")
    result = run(folder, driver, chain_of(folder, driver))
    assert result.stop == "paid_dialog" and len(driver.calls) == 2


def test_a_driver_that_says_it_made_a_clip_but_saved_nothing_is_a_failure(folder):
    driver = FakeDriver()
    driver.skip_file = {1}
    result = run(folder, driver, chain_of(folder, driver))
    assert result.made == 0 and result.stop == "failed"
    assert flow.read_log(folder)[0]["state"] == "failed"


def test_a_missing_last_frame_stops_the_chain_but_keeps_the_clip(folder):
    ffmpeg = FakeFfmpeg()
    ffmpeg.error = FfmpegError("ffmpeg failed (exit code 1)")
    driver = FakeDriver()
    result = run(folder, driver, chain_of(folder, driver), ffmpeg)
    assert result.made == 1 and result.stop == "frame_failed" and len(driver.calls) == 1
    assert flow.read_log(folder)[0]["state"] == "ok"


def test_a_page_that_cant_be_read_before_a_clip_stops_without_spending(folder):
    driver2 = FakeDriver()
    driver2.read_error = flow.FlowSignedOut("sign-in page")
    result = run(folder, driver2, chain_of(folder, driver2))
    assert result.stop == "signed_out" and driver2.calls == [] and result.spent == 0


def test_an_unreadable_ledger_makes_nothing(folder):
    (folder.path / flow.LOG).write_text("{not json", encoding="utf-8")
    driver = FakeDriver()
    chain = flow.plan([1, 2, 3], [], 50, 10, 0, 50)
    with pytest.raises(LogUnreadable):
        run(folder, driver, chain)
    assert driver.calls == [] and (folder.path / flow.LOG).read_text() == "{not json"  # and not overwritten


def test_todays_spend_counts_only_todays_rows():
    rows = [{"shot": 1, "cost": 10, "at": "2026-11-01T09:00:00"}, {"shot": 2, "cost": 10, "at": "2026-11-02T09:00:00"},
            {"shot": 3, "state": "started", "cost": 10, "at": "2026-11-02T09:10:00"}]
    assert flow.spent_on(rows, "2026-11-02") == 20


# --- the report ---------------------------------------------------------------------------------------------------

def test_the_report_says_clips_length_credits_time_why_it_stopped_and_each_join(folder):
    driver = FakeDriver()
    driver.errors[3] = FlowClipFailed("x")
    result = run(folder, driver, chain_of(folder, driver))
    flow.write_report(folder, "Night drift", result, flow.read_log(folder), {2: "yes", 3: "no"})
    text = (folder.path / flow.REPORT).read_text()
    assert "Clips made: 2 of 5" in text and "about 16 seconds" in text and "Credits used this run: 30" in text
    assert "A clip didn't come out" in text and "shot 1 to 2: yes" in text
    assert "shot 2 to 3" not in text  # shot 3 failed, so there is no join
    assert "watermark" in text


def test_the_report_marks_joins_not_checked_without_a_check(folder):
    driver = FakeDriver()
    result = run(folder, driver, chain_of(folder, driver))
    flow.write_report(folder, "Night drift", result, flow.read_log(folder))
    assert (folder.path / flow.REPORT).read_text().count("not checked") == 4
