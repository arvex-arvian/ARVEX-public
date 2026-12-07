"""The face opening again after a move (#1964): the reply waits for it (bounded), and one face is left."""

import asyncio
import threading

import pytest

from arvex.screens import load_saved_face

from .fakes import RecordingHub
from .test_assistant import wait_for
from .test_skill_face_screen_place import make_desk


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0)


def face_hub(ctx, reconnect_after: float | None):
    """A hub whose face goes on `close_windows` and connects again `reconnect_after` s after `open_windows`."""
    hub = RecordingHub()
    ctx.hub = hub
    order: list[str] = []
    loop = asyncio.get_running_loop()
    close, reopen = ctx.assistant.close_windows, ctx.assistant.open_windows

    def back():
        order.append("face back")
        hub.add_client(object())

    def closing():
        close()
        loop.call_soon_threadsafe(lambda: [hub.remove_client(ws) for ws in list(hub.clients)])

    def opening():
        reopen()
        if reconnect_after is not None:  # runs in a worker thread, so the loop schedules the reconnect
            loop.call_soon_threadsafe(loop.call_later, reconnect_after, back)

    ctx.assistant.close_windows, ctx.assistant.open_windows = closing, opening
    return hub, order


def hang_first_open(ctx) -> threading.Event:
    """The next face opens only once the returned event is set: a browser that hangs."""
    release, real = threading.Event(), ctx.assistant.open_windows

    def hung():
        release.wait(5)
        real()

    ctx.assistant.open_windows = hung
    return release


async def test_the_reply_waits_for_the_face_to_connect_again(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0.1)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    hub, order = face_hub(ctx, reconnect_after=0.2)
    caplog.set_level("INFO", logger="arvex.skills.face_screen")
    said = await asyncio.wait_for(skill.run(ctx, skill.match("go to the laptop")), 5)
    order.append("reply")
    assert said == "Moving to the laptop screen."
    assert order == ["face back", "reply"] and hub.has_clients  # so the reply can be heard
    assert calls == ["close", ("open", 4)]
    assert "Face opening on screen 4" in caplog.text and "after the command" in caplog.text


async def test_a_face_that_never_connects_again_still_gets_a_reply(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("arvex.skills._face_reopen.FACE_BACK_WAIT", 0.2)
    skill, ctx, *_ = make_desk(tmp_path)
    face_hub(ctx, reconnect_after=None)
    caplog.set_level("INFO", logger="arvex.skills.face_screen")
    said = await asyncio.wait_for(skill.run(ctx, skill.match("go to the left screen")), 5)
    assert said == "Moving to the left screen."
    assert "The face didn't connect again in time" in caplog.text


async def test_a_slow_face_still_opens_after_the_reply_stopped_waiting(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills._face_reopen.FACE_BACK_WAIT", 0.2)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    release = hang_first_open(ctx)
    assert await asyncio.wait_for(skill.run(ctx, skill.match("go to the left screen")), 5) == (
        "Moving to the left screen.")
    release.set()
    await asyncio.wait_for(skill._reopen.task, 5)
    assert calls == ["close", ("open", 1)]  # nothing went ahead, so the face is kept


async def test_a_hung_reopen_doesnt_block_the_next_move_and_one_face_is_left(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("arvex.skills._face_reopen.FACE_BACK_WAIT", 0.2)
    skill, ctx, screens, calls, _ = make_desk(tmp_path)
    release = hang_first_open(ctx)
    try:
        await asyncio.wait_for(skill.run(ctx, skill.match("go to the left screen")), 5)
        first = skill._reopen.task
        assert "The face is still opening after" in caplog.text
        said = await asyncio.wait_for(skill.run(ctx, skill.match("go to the top screen")), 5)
        assert said == "Moving to the top screen." and calls == ["close", "close"]
    finally:
        release.set()
    await asyncio.wait_for(asyncio.gather(first, skill._reopen.task), 5)
    # the late face closes itself before the new one opens: never two faces, and the last one is on top
    assert calls == ["close", "close", ("open", 2), "close", ("open", 2)] and screens.plan.face.number == 2
    assert "too late; closing it again" in caplog.text


async def test_a_hung_reopen_closes_its_face_after_close_all_screens(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills._face_reopen.FACE_BACK_WAIT", 0.2)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    release = hang_first_open(ctx)
    await asyncio.wait_for(skill.run(ctx, skill.match("go to the left screen")), 5)
    await asyncio.wait_for(skill.moved(), 5)  # what "close all screens" waits for (sleep_say.py); it gives up
    ctx.assistant.close_windows()
    release.set()
    await asyncio.wait_for(skill._reopen.task, 5)
    assert calls == ["close", "close", ("open", 1), "close"]  # no face left open while ARVEX sleeps


async def test_a_cancelled_reply_doesnt_stop_the_face_from_opening(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0.1)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    face_hub(ctx, reconnect_after=None)
    run = asyncio.create_task(skill.run(ctx, skill.match("go to the left screen")))
    await wait_for(lambda: skill._reopen.task is not None)
    run.cancel()  # "ARVEX, stop" while the face is reopening
    with pytest.raises(asyncio.CancelledError):
        await run
    await asyncio.wait_for(skill.moved(), 5)
    assert calls == ["close", ("open", 1)]


async def test_shutdown_drops_a_face_still_waiting_to_open(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 5)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    run = asyncio.create_task(skill.run(ctx, skill.match("go to the left screen")))
    await wait_for(lambda: skill._reopen.task is not None)
    await skill.close()
    await asyncio.wait_for(asyncio.gather(run, return_exceptions=True), 5)  # the reply doesn't wait 5 s either
    assert skill._reopen.task.cancelled() and calls == ["close"]


async def test_a_face_that_fails_to_open_again_is_logged_and_the_choice_kept(tmp_path, caplog):
    skill, ctx, _, _, _ = make_desk(tmp_path)

    def broken():
        raise OSError("no browser")

    ctx.assistant.open_windows = broken
    assert await skill.run(ctx, skill.match("go to the left screen")) == "Moving to the left screen."
    await skill.moved()
    assert "Couldn't open the face on screen 1 (OSError)" in caplog.text
    assert load_saved_face(tmp_path / "screens.json") == 1


async def test_a_new_move_waits_for_the_last_one_to_open(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills.face_screen.REOPEN_PAUSE", 0.05)
    skill, ctx, _, calls, _ = make_desk(tmp_path)
    await skill.run(ctx, skill.match("go to the left screen"))
    await skill.run(ctx, skill.match("go to the top screen"))
    await skill.moved()
    assert calls == ["close", ("open", 1), "close", ("open", 2)]
