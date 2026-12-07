import asyncio
import os
import sys
import types

import pytest

from arvex.jobs import JobManager
from arvex.watch import TooManyWatchers, WatchList, spoken_span
from arvex.watch.conditions import (
    download_done,
    find_processes,
    job_done,
    job_done_text,
    list_processes,
    process_done,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Alerts:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    async def __call__(self, text):
        self.sent.append(text)
        if self.fail:
            raise RuntimeError("channel down")


def make(max_watchers=10, timeout=6 * 3600.0, check_timeout=5.0, alerts=None):
    clock, alerts = Clock(), alerts or Alerts()

    async def no_sleep(_):  # the loop task is never driven in these tests; tick() is
        await asyncio.sleep(3600)

    wl = WatchList(alerts, max_watchers, timeout, clock=clock, sleep=no_sleep, check_timeout=check_timeout)
    return wl, clock, alerts


def flag():
    state = {"done": False}

    async def check():
        return state["done"]

    return state, check


async def test_condition_met_notifies_once_and_removes():
    wl, clock, alerts = make()
    state, check = flag()
    wl.add("download", check, "Your download has finished.", interval=10)
    clock.now += 10
    await wl.tick()
    assert alerts.sent == [] and len(wl.list()) == 1
    state["done"] = True
    clock.now += 10
    await wl.tick()
    await wl.tick()
    clock.now += 10
    await wl.tick()
    assert alerts.sent == ["Your download has finished."]
    assert wl.list() == []
    await wl.close()


async def test_checks_wait_for_the_interval():
    wl, clock, alerts = make()
    calls = []

    async def check():
        calls.append(1)
        return False

    wl.add("x", check, "done", interval=10)
    await wl.tick()
    clock.now += 9
    await wl.tick()
    assert calls == []
    clock.now += 1
    await wl.tick()
    assert calls == [1]
    await wl.close()


async def test_timeout_notifies_once_and_removes():
    wl, clock, alerts = make(timeout=6 * 3600)
    _, check = flag()
    wl.add("download", check, "Your download has finished.", interval=10)
    clock.now += 6 * 3600
    await wl.tick()
    await wl.tick()
    assert alerts.sent == ["I stopped watching the download after 6 hours."]
    assert wl.list() == []
    await wl.close()


async def test_timeout_wins_over_a_condition_that_is_now_true():
    wl, clock, alerts = make(timeout=60)
    wl.add("download", flag()[1], "done", interval=10)
    state, check = flag()
    state["done"] = True
    wl.cancel()
    wl.add("job", check, "done", interval=10)
    clock.now += 61
    await wl.tick()
    assert alerts.sent == ["I stopped watching the job after 1 minute."]
    await wl.close()


async def test_a_raising_condition_is_not_yet_and_the_loop_goes_on():
    wl, clock, alerts = make()
    calls = []

    async def bad():
        calls.append(1)
        raise OSError("folder locked")

    state, good = flag()
    wl.add("good", good, "Good is done.", interval=10)
    wl.add("bad", bad, "Bad is done.", interval=10)
    for _ in range(3):
        clock.now += 10
        await wl.tick()
    assert len(calls) == 3 and len(wl.list()) == 2  # counted as not yet, still watched
    state["done"] = True
    clock.now += 10
    await wl.tick()
    assert alerts.sent == ["Good is done."]
    await wl.close()


async def test_a_hanging_condition_times_out_as_not_yet():
    wl, clock, alerts = make(check_timeout=0.01)

    async def hangs():
        await asyncio.sleep(10)
        return True

    wl.add("slow", hangs, "done", interval=10)
    clock.now += 10
    await wl.tick()
    assert alerts.sent == [] and len(wl.list()) == 1
    await wl.close()


async def test_a_failing_notifier_does_not_stop_ticks_or_repeat_the_alert():
    alerts = Alerts(fail=True)
    wl, clock, _ = make(alerts=alerts)
    wl.add("a", flag()[1], "A is done.", interval=10)
    state, check = flag()
    state["done"] = True
    wl.add("b", check, "B is done.", interval=10)
    clock.now += 10
    await wl.tick()
    await wl.tick()
    assert alerts.sent == ["B is done."]
    assert [w.label for w in wl.list()] == ["a"]
    await wl.close()


async def test_cancel_by_label_and_that():
    wl, _, alerts = make()
    for label in ("download", "build", "backup"):
        wl.add(label, flag()[1], "done")
    assert wl.cancel("the build").label == "build"
    assert wl.cancel("").label == "backup"  # "that" is the newest
    assert wl.cancel("nothing like it") is None
    assert [w.label for w in wl.list()] == ["download"]
    assert wl.cancel("download").label == "download"
    assert wl.cancel("") is None
    await wl.close()


async def test_cancelled_watcher_never_alerts():
    wl, clock, alerts = make()
    state, check = flag()
    state["done"] = True
    wl.add("x", check, "done", interval=10)
    wl.cancel("x")
    clock.now += 10
    await wl.tick()
    assert alerts.sent == []
    await wl.close()


async def test_listing_is_newest_first_with_time_watched():
    wl, clock, _ = make()
    assert wl.list() == []
    wl.add("download", flag()[1], "done")
    clock.now += 12 * 60
    wl.add("build", flag()[1], "done")
    clock.now += 3 * 60
    assert [(w.label, spoken_span(wl.age(w))) for w in wl.list()] == [
        ("build", "3 minutes"), ("download", "15 minutes")]
    await wl.close()


async def test_the_cap_refuses_and_frees_up_when_one_ends():
    wl, clock, _ = make(max_watchers=2)
    wl.add("a", flag()[1], "done")
    wl.add("b", flag()[1], "done")
    with pytest.raises(TooManyWatchers):
        wl.add("c", flag()[1], "done")
    wl.cancel("a")
    wl.add("c", flag()[1], "done")  # only live watchers count
    assert len(wl.list()) == 2
    await wl.close()


async def test_the_loop_runs_by_itself_and_stops_when_empty():
    alerts = Alerts()
    state = {"done": False}

    async def check():
        return state["done"]

    # The loop's own sleep moves a fake clock, so no real time passes and Windows' coarse timer can't
    # change the outcome (this test failed there with the event loop's real clock).
    clock = Clock()

    async def quick_sleep(seconds):
        clock.now += seconds
        await asyncio.sleep(0)

    wl = WatchList(alerts, sleep=quick_sleep, clock=clock)
    wl.add("job", check, "The job has finished.", interval=10)
    for _ in range(5):  # a few passes that find it not done yet
        await asyncio.sleep(0)
    assert alerts.sent == [] and not wl._task.done()
    state["done"] = True
    for _ in range(200):
        if alerts.sent and wl._task.done():
            break
        await asyncio.sleep(0)
    assert alerts.sent == ["The job has finished."]
    assert wl._task.done() and wl.list() == []
    await wl.close()


async def test_close_cancels_the_loop():
    wl, _, _ = make()
    wl.add("a", flag()[1], "done")
    task = wl._task
    await wl.close()
    assert task.done() and wl.list() == []


def test_spoken_span():
    assert spoken_span(5) == "less than a minute"
    assert spoken_span(60) == "1 minute"
    assert spoken_span(90 * 60) == "2 hours"
    assert spoken_span(6 * 3600) == "6 hours"


async def test_job_condition_and_text_follow_the_job():
    jobs = JobManager()
    release = asyncio.Event()

    async def work():
        await release.wait()

    job_id = jobs.start_task("build", work)
    check, text = job_done(jobs, job_id), job_done_text(jobs, job_id, "build")
    assert await check() is False
    release.set()
    await asyncio.sleep(0.01)
    assert await check() is True and text() == "The build has finished."

    async def boom():
        raise RuntimeError("x")

    failed = jobs.start_task("backup", boom)
    await asyncio.sleep(0.01)
    assert await job_done(jobs, failed)() is True
    assert job_done_text(jobs, failed, "backup")() == "The backup failed."

    hang = jobs.start_task("scan", work_forever)
    await asyncio.sleep(0)
    await jobs.cancel(hang)
    assert job_done_text(jobs, hang, "scan")() == "The scan was cancelled."
    assert await job_done(jobs, "gone")() is True  # dropped from the list counts as ended
    await jobs.close()


async def work_forever():
    await asyncio.Event().wait()


def touch(path, size, mtime):
    path.write_bytes(b"x" * size)
    os.utime(path, (mtime, mtime))


async def test_download_done_waits_for_partial_files_and_for_the_size_to_settle(tmp_path):
    check = download_done(tmp_path)
    part = tmp_path / "movie.mkv.crdownload"
    touch(part, 10, 100)
    assert await check() is False
    touch(part, 20, 101)
    assert await check() is False
    part.unlink()
    touch(tmp_path / "movie.mkv", 20, 102)
    assert await check() is False  # first look at the finished file
    assert await check() is False
    assert await check() is True
    assert await check() is True


async def test_download_still_growing_is_not_done(tmp_path):
    check = download_done(tmp_path)
    f = tmp_path / "big.iso"
    for i, size in enumerate((10, 20, 30, 40)):
        touch(f, size, 100 + i)
        assert await check() is False


async def test_download_in_an_empty_or_quiet_folder_is_never_done(tmp_path):
    check = download_done(tmp_path)
    for _ in range(5):
        assert await check() is False
    touch(tmp_path / "old.txt", 5, 100)
    check = download_done(tmp_path)
    for _ in range(5):
        assert await check() is False  # already quiet when asked: nothing is downloading


async def test_download_that_starts_after_the_watch_is_reported(tmp_path):
    check = download_done(tmp_path)
    assert await check() is False
    touch(tmp_path / "new.zip", 5, 200)
    assert await check() is False
    assert await check() is False
    assert await check() is True


async def test_download_with_an_older_timestamp_than_existing_files_is_reported(tmp_path):
    touch(tmp_path / "old.txt", 5, 500)
    check = download_done(tmp_path)
    assert await check() is False
    touch(tmp_path / "new.zip", 5, 100)  # the browser kept the server's (older) date
    assert [await check() for _ in range(3)] == [False, False, True]


async def test_two_partial_downloads_alert_only_when_both_are_done(tmp_path):
    check = download_done(tmp_path)
    a, b = tmp_path / "a.crdownload", tmp_path / "b.part"
    touch(a, 10, 100)
    touch(b, 10, 100)
    assert await check() is False
    a.unlink()
    touch(tmp_path / "a.zip", 10, 101)
    assert [await check() for _ in range(5)] == [False] * 5  # b is still partial
    b.unlink()
    touch(tmp_path / "b.bin", 10, 102)
    assert [await check() for _ in range(3)] == [False, False, True]


async def test_download_that_finishes_between_two_checks_is_reported(tmp_path):
    check = download_done(tmp_path)
    assert await check() is False
    touch(tmp_path / "small.zip", 5, 50)  # never seen as a partial file
    assert [await check() for _ in range(3)] == [False, False, True]


async def test_deleting_an_old_file_is_not_a_download(tmp_path):
    old = tmp_path / "old.txt"
    touch(old, 5, 100)
    check = download_done(tmp_path)
    assert await check() is False
    old.unlink()
    for _ in range(5):
        assert await check() is False


async def test_cancel_during_a_slow_check_sends_no_alert():
    wl, clock, alerts = make()
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow():
        started.set()
        await release.wait()
        return True

    wl.add("download", slow, "done", interval=10)
    clock.now += 10
    tick = asyncio.create_task(wl.tick())
    await started.wait()
    assert wl.cancel("download") is not None
    release.set()
    await tick
    assert alerts.sent == []
    await wl.close()


async def test_download_in_a_missing_folder_raises_so_the_watcher_keeps_trying(tmp_path):
    check = download_done(tmp_path / "nope")
    with pytest.raises(OSError):
        await check()
    wl, clock, alerts = make()
    wl.add("download", check, "done", interval=10)
    clock.now += 10
    await wl.tick()
    assert alerts.sent == [] and len(wl.list()) == 1
    await wl.close()


# --- process_done -----------------------------------------------------------
async def _watch_procs(procs, **kw):
    state = {"procs": list(procs)}
    wall = {"now": 5000.0}
    wl, clock, alerts = make(**kw)
    found = await find_processes("BLENDER", lambda: state["procs"])
    check, text = process_done("blender", found, lambda: state["procs"], lambda: wall["now"])
    wl.add("Blender", check, text, interval=10)
    return wl, clock, alerts, state, wall


async def test_find_processes_ignores_case_and_exe():
    procs = [(1, "Blender.EXE", 1.0), (2, "blender", 2.0), (3, "blender-launcher.exe", 3.0)]
    assert [p[0] for p in await find_processes("blender.exe", lambda: procs)] == [1, 2]
    assert await find_processes("", lambda: procs) == []


async def test_exit_gives_exactly_one_alert_with_the_duration():
    wl, clock, alerts, state, wall = await _watch_procs([(1, "blender.exe", 5000.0 - 2 * 3600)])
    clock.now += 10
    await wl.tick()
    assert alerts.sent == []
    state["procs"] = []
    clock.now += 10
    await wl.tick()
    clock.now += 10
    await wl.tick()
    assert alerts.sent == ["Blender has finished, after 2 hours."]
    await wl.close()


async def test_two_processes_alert_only_when_both_are_gone_and_later_ones_are_ignored():
    one, two = (1, "blender.exe", 100.0), (2, "blender.exe", 200.0)
    wl, clock, alerts, state, wall = await _watch_procs([one, two])
    state["procs"] = [two]
    clock.now += 10
    await wl.tick()
    assert alerts.sent == []
    state["procs"] = [(3, "blender.exe", 4000.0)]  # a new one with the same name
    clock.now += 10
    await wl.tick()
    assert len(alerts.sent) == 1 and alerts.sent[0].startswith("Blender has finished, after")
    await wl.close()


async def test_a_reused_pid_with_a_new_start_time_is_not_the_old_process():
    wl, clock, alerts, state, wall = await _watch_procs([(1, "blender.exe", 100.0)])
    state["procs"] = [(1, "blender.exe", 4000.0)]
    clock.now += 10
    await wl.tick()
    assert len(alerts.sent) == 1
    await wl.close()


async def test_an_unreadable_list_counts_as_not_yet():
    def denied():
        raise PermissionError("AccessDenied")

    check, _ = process_done("blender", [(1, "blender.exe", 100.0)], denied)
    wl, clock, alerts = make()
    wl.add("Blender", check, "x", interval=10)
    clock.now += 10
    await wl.tick()
    assert alerts.sent == [] and len(wl.list()) == 1
    await wl.close()


async def test_a_program_that_never_exits_gives_up_at_the_timeout():
    wl, clock, alerts, state, wall = await _watch_procs([(1, "blender.exe", 100.0)], timeout=60)
    clock.now += 61
    await wl.tick()
    assert alerts.sent == ["I stopped watching the Blender after 1 minute."]
    assert wl.list() == []
    await wl.close()


def test_the_default_lister_skips_processes_psutil_will_not_show(monkeypatch):
    class Error(Exception):
        pass

    class Proc:
        def __init__(self, info):
            self._info = info

        @property
        def info(self):
            if self._info is None:
                raise Error("gone")
            return self._info

    fake = types.SimpleNamespace(Error=Error, process_iter=lambda attrs: iter([
        Proc({"pid": 1, "name": "blender.exe", "create_time": 5.0}),
        Proc(None),
        Proc({"pid": 2, "name": None, "create_time": None}),  # AccessDenied left the name empty
        Proc({"pid": 3, "name": "x.exe", "create_time": None}),
    ]))
    monkeypatch.setitem(sys.modules, "psutil", fake)
    assert list_processes() == [(1, "blender.exe", 5.0), (3, "x.exe", None)]
