"""'ARVEX, edit these' (#2083): the phrases, the quick answers and the line when the edit ends. Fake ffmpeg and
Whisper: no model, no ffmpeg, nothing uploaded."""

import asyncio
import threading

import pytest

from arvex.autopilot import jobs as jobs_module
from arvex.autopilot.oks import OkQueue
from arvex.skills import SkillContext, discover
from arvex.skills import raw_edit as raw_edit_module
from arvex.skills import youtube_visuals_words as visuals_words
from arvex.skills.raw_edit import RawEditSkill
from arvex.skills.raw_edit_words import SAID_BUSY, SAID_NO_WHISPER, SAID_ON_IT, SAID_RENDER
from arvex.youtube import rawedit_files as raw_files
from arvex.youtube.rawedit import SAID_NO_CLIPS
from arvex.youtube.rawedit_files import inbox_root

from .rawedit_helpers import FakeRunner, FakeTimer, put_clips, said, sentence


class Assistant:
    def __init__(self, timer, speaks=True):
        self.transcriber = timer
        self.speaks = speaks
        self.said = []

    async def say(self, line):
        self.said.append(line)
        return self.speaks


class Notifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, budget=None):
        self.sent.append(text)


@pytest.fixture
def queue(tmp_path, monkeypatch):
    q = OkQueue(tmp_path / "oks.json")
    monkeypatch.setattr(jobs_module, "QUEUE", q)
    return q


def setup(tmp_path, clips=("a.mp4",), timer=None, runner=None, speaks=True):
    shorts = tmp_path / "youtube" / "shorts"
    if clips:
        put_clips(inbox_root(shorts), clips)
    skill = RawEditSkill(root=shorts, runner=runner or FakeRunner({c: 5.0 for c in clips}))
    assistant = Assistant(timer if timer is not None else FakeTimer(said(*sentence(1))), speaks)
    ctx = SkillContext(assistant=assistant, notifier=Notifier())
    skill.setup(ctx)
    return skill, ctx


async def run_job(skill, ctx):
    line = await skill.run(ctx, "edit")
    if skill._job is not None:
        await asyncio.wait_for(skill._job, 10)
    return line


@pytest.mark.parametrize("phrase", ["ARVEX, edit these", "edit these", "edit my clips", "Edit the clips.",
                                    "edit these clips", "edit my footage", "please edit my raw clips"])
def test_the_phrases_match(phrase):
    assert RawEditSkill().match(phrase) == "edit"


@pytest.mark.parametrize("phrase", ["edit my short", "edit the short", "edit these photos", "can you edit these "
                                    "clips of the dog for my mum tomorrow", "what clips do I have"])
def test_other_requests_are_left_alone(phrase):
    assert RawEditSkill().match(phrase) is None


def test_the_shorts_edit_step_does_not_take_edit_these():
    for phrase in ("edit these", "edit my clips", "edit my footage"):
        assert visuals_words._EDIT.fullmatch(visuals_words._plain(phrase)) is None
    assert visuals_words._EDIT.fullmatch(visuals_words._plain("edit my short"))


def test_the_skill_is_found_automatically():
    assert any(s.name == "raw_edit" for s in discover())


def test_an_empty_inbox_answers_at_once(tmp_path):
    skill, ctx = setup(tmp_path, clips=())
    assert asyncio.run(skill.run(ctx, "edit")) == SAID_NO_CLIPS and skill._job is None


def test_without_whisper_it_says_so(tmp_path):
    skill, ctx = setup(tmp_path)
    ctx.assistant.transcriber = object()
    assert asyncio.run(skill.run(ctx, "edit")) == SAID_NO_WHISPER


def test_the_edit_is_spoken_when_ready_and_waits_for_the_ok(tmp_path, queue):
    skill, ctx = setup(tmp_path)
    assert asyncio.run(run_job(skill, ctx)) == SAID_ON_IT
    (line,) = ctx.assistant.said
    assert "ready on the preview page" in line and "without your OK" in line
    assert [i.kind for i in queue.items] == ["upload"] and ctx.notifier.sent == []


def test_a_failure_is_spoken_in_plain_words(tmp_path, queue):
    runner = FakeRunner({"a.mp4": 5.0}, fail_render=True)
    skill, ctx = setup(tmp_path, runner=runner)
    asyncio.run(run_job(skill, ctx))
    assert ctx.assistant.said == [SAID_RENDER] and queue.items == []


def test_when_it_cannot_speak_it_sends_a_push(tmp_path, queue):
    skill, ctx = setup(tmp_path, speaks=False)
    asyncio.run(run_job(skill, ctx))
    assert len(ctx.notifier.sent) == 1 and "ready on the preview page" in ctx.notifier.sent[0]


def test_a_second_request_while_editing_is_busy(tmp_path):
    gate = asyncio.Event()

    class SlowTimer(FakeTimer):
        async def word_times(self, audio):
            await gate.wait()
            return await super().word_times(audio)

    skill, ctx = setup(tmp_path, timer=SlowTimer(said(*sentence(1))))

    async def go():
        assert await skill.run(ctx, "edit") == SAID_ON_IT
        assert await skill.run(ctx, "edit") == SAID_BUSY
        await skill.close()
        assert skill._job.cancelled()

    asyncio.run(go())


def test_a_second_request_while_looking_in_the_inbox_is_busy(tmp_path, monkeypatch):
    looking, release = threading.Event(), threading.Event()

    def slow_find(inbox, now):
        looking.set()
        release.wait(5)
        return raw_files.find_clips(inbox, now)

    monkeypatch.setattr(raw_edit_module, "find_clips", slow_find)
    skill, ctx = setup(tmp_path)

    async def go():
        first = asyncio.ensure_future(skill.run(ctx, "edit"))
        await asyncio.to_thread(looking.wait, 5)
        assert await skill.run(ctx, "edit") == SAID_BUSY
        release.set()
        assert await first == SAID_ON_IT
        await skill.close()

    asyncio.run(go())
