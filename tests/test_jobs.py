import asyncio
import sys

import pytest

from arvex.assistant import Assistant
from arvex.commands import jobs_command
from arvex.jobs import (
    CANCELLED,
    FAILED,
    FINISHED,
    LINE_CHARS,
    RUNNING,
    TAIL_LINES,
    JobManager,
    TooManyJobs,
    spoken_summary,
)

from .fakes import FakeBrain, FakeSynth, RecordingHub


async def wait_until(check, timeout):
    # asyncio.timeout needs Python 3.11; CI also runs 3.10.
    async def poll():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)


async def settle(manager, job_id, timeout=10.0):
    await wait_until(lambda: manager.get(job_id).status != RUNNING, timeout)
    return manager.get(job_id)


def py(code):
    return [sys.executable, "-c", code]


async def sleep_forever():
    await asyncio.sleep(60)


async def nothing():
    await asyncio.sleep(0)


async def test_command_finishes_and_keeps_output_tail():
    manager = JobManager()
    job_id = manager.start_command("count", py("for i in range(30): print(i)"))
    assert manager.get(job_id).status == RUNNING  # returned at once
    job = await settle(manager, job_id)
    assert job.status == FINISHED
    assert job.finished_at is not None and job.finished_at >= job.started_at
    assert len(job.output_tail) == TAIL_LINES
    assert job.output_tail[-1] == "29"


async def test_long_lines_are_cut():
    manager = JobManager()
    job = await settle(manager, manager.start_command("wide", py("print('x' * 5000)")))
    assert len(job.output_tail[0]) == LINE_CHARS


async def test_on_output_gets_the_whole_output_uncut():
    manager = JobManager()
    seen = []
    job = await settle(manager, manager.start_command("wide", py("print('x' * 9000)"), on_output=seen.append))
    assert "".join(seen).strip() == "x" * 9000
    assert len(job.output_tail[0]) == LINE_CHARS


async def test_nonzero_exit_fails_with_error_text():
    manager = JobManager()
    code = "import sys; print('boom', file=sys.stderr); sys.exit(3)"
    job = await settle(manager, manager.start_command("bad", py(code)))
    assert job.status == FAILED
    assert "boom" in job.output_tail
    assert "Exited with code 3" in job.output_tail


async def test_missing_program_fails():
    manager = JobManager()
    job = await settle(manager, manager.start_command("nope", ["arvex-no-such-program"]))
    assert job.status == FAILED
    assert job.output_tail[-1].startswith("Error:")


async def test_callable_finishes_and_fails():
    manager = JobManager()

    async def broken():
        raise RuntimeError("it broke")

    assert (await settle(manager, manager.start_task("fine", nothing))).status == FINISHED
    job = await settle(manager, manager.start_task("broken", broken))
    assert job.status == FAILED
    assert job.output_tail == ["Error: it broke"]


async def test_cancel_callable_and_harmless_cases():
    manager = JobManager()
    job_id = manager.start_task("slow", sleep_forever)
    await asyncio.sleep(0.01)
    assert await manager.cancel(job_id) is True
    assert manager.get(job_id).status == CANCELLED
    assert manager.get(job_id).finished_at is not None
    assert await manager.cancel(job_id) is False  # already done
    assert await manager.cancel("unknown") is False
    done = manager.start_task("quick", nothing)
    await settle(manager, done)
    assert await manager.cancel(done) is False
    assert manager.get(done).status == FINISHED


async def test_cancel_before_first_step():
    manager = JobManager()
    job_id = manager.start_task("never", sleep_forever)
    assert await manager.cancel(job_id) is True
    assert manager.get(job_id).status == CANCELLED


async def test_cancel_command_stops_the_process():
    manager = JobManager()
    job_id = manager.start_command("sleeper", py("import time; print('up', flush=True); time.sleep(60)"))
    await wait_until(lambda: manager.get(job_id).output_tail, 10)
    await manager.cancel(job_id)
    assert manager.get(job_id).status == CANCELLED
    assert manager._tasks[job_id].done()


async def test_same_timestamp_keeps_newest_first(monkeypatch):
    # Windows' clock ticks about every 15 ms, so jobs can share a timestamp.
    monkeypatch.setattr("arvex.jobs.time.time", lambda: 1000.0)
    manager = JobManager()
    first = manager.start_task("a", nothing)
    await settle(manager, first)
    second = manager.start_task("b", nothing)
    await settle(manager, second)
    a = manager.start_task("c", sleep_forever)
    b = manager.start_task("d", sleep_forever)
    assert [j.id for j in manager.list()] == [b, a, second, first]
    await manager.close()


async def test_listing_order_and_cap():
    manager = JobManager(max_jobs=3)
    first = manager.start_task("a", nothing)
    await settle(manager, first)
    second = manager.start_task("b", nothing)
    await settle(manager, second)
    running = manager.start_task("c", sleep_forever)
    assert [j.id for j in manager.list()] == [running, second, first]
    fourth = manager.start_task("d", sleep_forever)  # drops the oldest finished
    assert manager.get(first) is None
    assert {j.id for j in manager.list()} == {running, second, fourth}
    fifth = manager.start_task("e", sleep_forever)  # drops the other finished one
    assert manager.get(second) is None
    with pytest.raises(TooManyJobs):
        manager.start_task("f", sleep_forever)
    await manager.close()
    assert all(j.status == CANCELLED for j in manager.list())
    assert fifth in {j.id for j in manager.list()}


def test_empty_command_is_refused():
    with pytest.raises(ValueError):
        JobManager().start_command("x", [])


async def test_spoken_summary_uses_plain_words():
    manager = JobManager()
    await settle(manager, manager.start_task("download", nothing))
    manager.start_task("build", sleep_forever)
    assert spoken_summary(manager.list()) == "Two things: the build is running, the download finished."
    await manager.close()
    assert spoken_summary([]) == "I'm not working on anything right now."


async def test_spoken_summary_failed_and_more():
    manager = JobManager()

    async def broken():
        raise RuntimeError("secret detail")

    for i in range(7):
        await settle(manager, manager.start_task("t" + str(i), broken))
    text = spoken_summary(manager.list())
    assert "failed" in text and "secret detail" not in text
    assert text.endswith("And 2 more.")


@pytest.mark.parametrize("text, expected", [
    ("What are you working on?", ("status", "")),
    ("ARVEX, what are you working on", ("status", "")),
    ("What's running?", ("status", "")),
    ("Hey ARVEX, any jobs running?", ("status", "")),
    ("How are the jobs going?", ("status", "")),
    ("Cancel that", ("cancel", "")),
    ("ARVEX, cancel that please", ("cancel", "")),
    ("Cancel the build", ("cancel", "build")),
    ("cancel the download job", ("cancel", "download")),
])
def test_job_phrases(text, expected):
    assert jobs_command(text) == expected


@pytest.mark.parametrize("text", [
    "What time is it?",
    "What are you thinking about",
    "Change your face",
    "I want to cancel my subscription to the newspaper that arrives every morning",
    "Can you cancel",
    "",
    "Is the build tool installed",
])
def test_other_phrases_are_not_job_commands(text):
    assert jobs_command(text) is None


async def test_voice_status_and_cancel_through_assistant():
    manager = JobManager()
    manager.start_task("build", sleep_forever)
    synth = FakeSynth()
    brain = FakeBrain("Claude should not be asked.")
    assistant = Assistant(RecordingHub(), brain, synth, follow_up_seconds=0, jobs=manager)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.ask("What are you working on?")
        await wait_until(lambda: synth.texts == ["One thing: the build is running."], 3)
        assistant.ask("Cancel that")
        await wait_until(lambda: "Cancelled the build." in synth.texts, 3)
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
    assert manager.list()[0].status == CANCELLED
    assert brain.prompts == []


async def test_cancel_for_something_else_goes_to_claude():
    manager = JobManager()
    manager.start_task("build", sleep_forever)
    brain = FakeBrain("Done, it is cancelled.")
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), follow_up_seconds=0, jobs=manager)
    run = asyncio.create_task(assistant.run())
    try:
        assistant.ask("Cancel my meeting with Sam")
        await wait_until(lambda: brain.prompts, 3)
        still_running = manager.list()[0].status
    finally:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        await manager.close()
    assert brain.prompts == ["Cancel my meeting with Sam"]
    assert still_running == RUNNING
