"""The Sunday Short by voice and as an autopilot job (#1115). Fake Claude and ffmpeg: no network, no key."""

import asyncio
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from arvex.autopilot import jobs as jobs_module
from arvex.autopilot.jobs import Adapters, JobFailed
from arvex.autopilot.oks import OkQueue
from arvex.autopilot.routine import NotBuiltYet
from arvex.skills import SkillContext, discover
from arvex.skills.nova_cut import NovaCutSkill
from arvex.youtube import slots
from arvex.youtube.cut import already_cut

from .test_youtube_cut import LONG_ID, FakeBrain, FakeRunner, make_long, reply

NOW = dt.datetime(2026, 11, 1, 9, 0)  # Sunday 9 AM


class Notifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, budget=None):
        self.sent.append((text, budget))


class Office:
    def __init__(self, tmp_path, brain=None, runner=None, long=True, notifier=True):
        self.shorts = tmp_path / "youtube" / "shorts"
        self.shorts.mkdir(parents=True)
        if long:
            make_long(self.shorts.parent)
        self.brain = brain or FakeBrain(reply())
        self.runner = runner or FakeRunner()
        self.skill = NovaCutSkill(root=self.shorts, brain=self.brain, runner=self.runner, clock=lambda: NOW)
        self.notifier = Notifier() if notifier else None
        self.ctx = SkillContext(assistant=SimpleNamespace(skills=[self.skill]), notifier=self.notifier)
        self.skill.setup(self.ctx)
        self.jobs = Adapters(lambda: self.ctx)


@pytest.fixture
def queue(tmp_path, monkeypatch):
    q = OkQueue(tmp_path / "oks.json")
    monkeypatch.setattr(jobs_module, "QUEUE", q)
    return q


# ---------------------------------------------------------------- the phrases


@pytest.mark.parametrize("said, want", [
    ("cut a Short from this week's Nova video", "cut"),
    ("Arvex, cut a short from this weeks nova video", "cut"),
    ("make a short from this week's Nova video", "cut"),
    ("cut a YouTube Short from this week's long Nova video", "cut"),
    ("turn the Sunday Short off", "off"), ("turn off the Sunday Short", "off"),
    ("turn the Sunday Short on", "on"), ("please turn the sunday short on", "on"),
    ("is the Sunday Short ready?", "status"), ("is the Sunday short ready", "status"),
])
def test_the_phrases_match(said, want):
    assert NovaCutSkill().match(said) == want


@pytest.mark.parametrize("said", ["cut a Short about cats", "turn the Short off", "is the Short ready",
                                  "cut my hair", "turn the Sunday roast off", "make a Byte Short about passwords",
                                  "what's the Sunday Short"])
def test_other_requests_are_left_alone(said):
    assert NovaCutSkill().match(said) is None


def test_the_skill_is_found_automatically():
    assert any(s.name == "nova_cut" for s in discover())


# ---------------------------------------------------------------- on, off and status


async def test_off_and_on_are_kept_across_a_restart(tmp_path):
    office = Office(tmp_path, long=False)
    assert "No Sunday Short" in await office.skill.run(office.ctx, "off")
    assert await NovaCutSkill(root=office.shorts).enabled() is False  # a fresh skill reads the file
    assert "already off" in await office.skill.run(office.ctx, "off")
    assert slots.load(office.shorts).sunday_cut is False
    assert "every Sunday" in await office.skill.run(office.ctx, "on")
    assert await NovaCutSkill(root=office.shorts).enabled() is True
    assert "already on" in await office.skill.run(office.ctx, "on")


async def test_the_switch_keeps_the_voice_and_slots(tmp_path):
    office = Office(tmp_path, long=False)
    from datetime import time

    settings = slots.load(office.shorts)
    settings.voice, settings.slots = "own", {"nova": time(13, 0)}
    slots.save(office.shorts, settings)
    await office.skill.run(office.ctx, "off")
    again = slots.load(office.shorts)
    assert (again.voice, again.slot("nova"), again.sunday_cut) == ("own", time(13, 0), False)


async def test_a_setting_that_cannot_be_saved_says_so_and_keeps_the_old_one(tmp_path, monkeypatch):
    office = Office(tmp_path, long=False)

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(slots, "save", boom)
    assert "couldn't save" in await office.skill.run(office.ctx, "off")
    assert slots.load(office.shorts).sunday_cut is True


async def test_status_for_each_stage(tmp_path, queue):
    office = Office(tmp_path, long=False)
    status = lambda: office.skill.run(office.ctx, "status")  # noqa: E731
    assert "no long Nova video" in await status()
    make_long(office.shorts.parent, uploaded=False)
    assert "Not yet" in await status()
    await office.skill.cut_and_queue(office.ctx)
    assert "can't be approved yet: upload the long video first" in await status()
    (office.shorts.parent / "nova" / "long" / LONG_ID / "uploaded.json").write_text(
        json.dumps({"video_id": "dQw4w9WgXcQ", "publish_at": "2026-11-07T11:00:00+11:00"}), encoding="utf-8")
    assert "Pick A, B or C" in await status()
    await office.skill.run(office.ctx, "off")
    assert (await status()).endswith("switched off.")


# ---------------------------------------------------------------- cutting now


async def test_cut_now_answers_at_once_then_works_in_the_background(tmp_path, queue):
    office = Office(tmp_path)
    line = await office.skill.run(office.ctx, "cut")
    assert line.startswith("On it") and office.brain.calls == []  # the answer didn't wait for Claude
    await office.skill._job
    assert already_cut(office.shorts, LONG_ID) is not None
    texts = [t for t, _ in office.notifier.sent]
    assert any("Pick A, B or C" in t for t in texts)  # the one push, "nova Short ready: ..."
    assert any("cut from the Nova video" in t for t in texts)  # and the spoken note
    assert [i.summary.startswith("the Sunday Short") for i in queue.items] == [True]
    assert queue.items[0].kind == "upload" and queue.items[0].ref.startswith("short:2026-11-01-nova-cut")


async def test_a_second_cut_while_one_runs_is_refused(tmp_path, queue):
    gate = asyncio.Event()

    class Slow(FakeBrain):
        async def __call__(self, system, prompt):
            await gate.wait()
            return await super().__call__(system, prompt)

    office = Office(tmp_path, brain=Slow(reply()))
    await office.skill.run(office.ctx, "cut")
    assert "already cutting" in await office.skill.run(office.ctx, "cut")
    gate.set()
    await office.skill._job
    await office.skill.close()


async def test_a_voice_cut_and_the_job_at_once_make_one_short(tmp_path, queue):
    gate = asyncio.Event()

    class Slow(FakeBrain):
        async def __call__(self, system, prompt):
            await gate.wait()
            return await super().__call__(system, prompt)

    office = Office(tmp_path, brain=Slow(reply()))
    both = asyncio.gather(office.skill.cut_and_queue(office.ctx), office.skill.cut_and_queue(office.ctx))
    await asyncio.sleep(0.05)
    gate.set()
    first, second = await both
    assert sorted([first.skipped, second.skipped]) == [False, True]
    assert len(queue.items) == 1 and len(office.brain.calls) == 1  # one Short, one OK item, Claude asked once


async def test_cut_now_with_no_long_video_says_so(tmp_path, queue):
    office = Office(tmp_path, long=False)
    assert "no long Nova video" in await office.skill.cut_line(office.ctx)
    assert queue.items == [] and office.brain.calls == []


async def test_cut_now_says_a_video_that_already_has_its_short(tmp_path, queue):
    office = Office(tmp_path)
    await office.skill.cut_line(office.ctx)
    brain_calls = len(office.brain.calls)
    assert "already has its Short" in await office.skill.cut_line(office.ctx)
    assert len(office.brain.calls) == brain_calls and len(queue.items) == 1  # not asked again, not queued twice


async def test_cut_now_failures_are_spoken_and_never_raise(tmp_path, queue):
    assert "clean tip" in await Office(tmp_path / "a", brain=FakeBrain(reply(2, 3), reply(2, 3))).skill.cut_line(
        SkillContext())
    from arvex.youtube.ffmpeg import FfmpegError

    office = Office(tmp_path / "b", runner=FakeRunner(fail_on=0))
    assert "put the Short together" in await office.skill.cut_line(office.ctx)
    broken = Office(tmp_path / "c")
    (broken.shorts.parent / "nova" / "long" / LONG_ID / "words.json").write_text("{", encoding="utf-8")
    assert "word timings" in await broken.skill.cut_line(broken.ctx)
    assert FfmpegError


async def test_a_push_that_fails_does_not_fail_the_cut(tmp_path, queue, caplog):
    office = Office(tmp_path)

    async def boom(text, budget=None):
        raise RuntimeError("ntfy down: secret-token")

    office.notifier.notify = boom
    with caplog.at_level("WARNING"):
        assert "Pick A, B or C" in await office.skill.cut_line(office.ctx)
    assert "secret-token" not in caplog.text and "push failed" in caplog.text
    assert len(queue.items) == 1  # still waiting for his OK


async def test_one_push_per_short(tmp_path, queue):
    office = Office(tmp_path)
    await office.skill.cut_and_queue(office.ctx)
    await office.skill.cut_and_queue(office.ctx)  # skipped: already cut
    assert len([t for t, _ in office.notifier.sent if "Short ready" in t]) == 1
    assert office.notifier.sent[0][1] == "shorts"


# ---------------------------------------------------------------- the autopilot job


async def test_the_job_cuts_queues_and_reports(tmp_path, queue):
    office = Office(tmp_path)
    line = await office.jobs.nova_long_cut()
    assert line.startswith("Short cut, ") and line.endswith("waiting for your review")
    assert len(queue.items) == 1 and queue.items[0].kind == "upload"
    assert "Short ready" in office.notifier.sent[0][0]


async def test_the_job_is_quiet_when_off_or_with_nothing_to_cut(tmp_path, queue):
    office = Office(tmp_path, long=False)
    assert await office.jobs.nova_long_cut() == "no long Nova video this week"
    await office.skill.run(office.ctx, "off")
    make_long(office.shorts.parent)
    assert await office.jobs.nova_long_cut() == "the Sunday Short is off"
    assert office.brain.calls == [] and queue.items == []


async def test_the_job_skips_a_video_it_already_cut(tmp_path, queue):
    office = Office(tmp_path)
    await office.jobs.nova_long_cut()
    assert await office.jobs.nova_long_cut() == "this week's Short was already cut"
    assert len(queue.items) == 1 and len(office.brain.calls) == 1


async def test_no_clean_tip_is_a_result_not_a_failure(tmp_path, queue):
    office = Office(tmp_path, brain=FakeBrain(reply(2, 3), reply(2, 3)))
    assert (await office.jobs.nova_long_cut()).startswith("no Short cut: I couldn't find a clean tip")
    assert queue.items == [] and not list(office.shorts.iterdir())


async def test_an_ffmpeg_failure_fails_the_job_with_only_the_error_type(tmp_path, queue):
    office = Office(tmp_path, runner=FakeRunner(fail_on=0))
    with pytest.raises(JobFailed) as caught:
        await office.jobs.nova_long_cut()
    assert str(caught.value) == "FfmpegError"
    assert queue.items == []  # nothing waits for an OK when there is no video


async def test_the_job_is_not_built_when_the_skill_is_off(tmp_path):
    ctx = SkillContext(assistant=SimpleNamespace(skills=[]))
    with pytest.raises(NotBuiltYet):
        await Adapters(lambda: ctx).nova_long_cut()
