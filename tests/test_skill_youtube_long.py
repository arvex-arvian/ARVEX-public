"""Nova's weekly long video (#1114): the phrases, the background job with fakes, resume, idle gating, the status
answers, the push and the guided review. No Claude, no Edge voice, no browser, no ffmpeg, no microphone."""

import asyncio
import json
import types
from datetime import date

import pytest

from arvex.config import PROJECT_ROOT
from arvex.jobs import FAILED, FINISHED, RUNNING, JobManager
from arvex.pause import ToolPause
from arvex.skills import Heard, SkillContext
from arvex.skills.youtube_long import (
    DRAFT_CAP,
    LONG_ROOT,
    SAID_CANT,
    SAID_FULL,
    SAID_LONG_APPROVED,
    SAID_NO_LONG,
    SAID_NONE_RUNNING,
    SAID_ON_IT,
    SAID_PAUSED,
    LongReviewSession,
    Parts,
    YoutubeLongSkill,
    chapters_line,
    draft_count,
    last_hint,
    latest_long,
    long_root,
    reject,
    resumable,
)
from arvex.tools import Tier
from arvex.youtube import longedit, longvoice
from arvex.youtube.longvoice import LongVideoRejected
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import LONG, Review

from .long_helpers import FakeEdge, FakeRenderer, FakeRunner, make_script, reply_of
from .test_youtube_review_long import make_long

TOPIC = "10 free AI tools"


class Hub:
    def __init__(self, state="idle"):
        self.state, self.sets = state, []

    async def set_state(self, state, detail=""):
        self.sets.append(state)


class Scripted:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.replies:
            raise AssertionError("the model was asked again")
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def short_voice_limits(monkeypatch):
    """Fakes speak 2 seconds a chapter: shrink the 5:00 to 8:00 rule so the happy path can run in a test."""
    for module in (longvoice, longedit):
        monkeypatch.setattr(module, "MIN_SECONDS", 1.0)
    monkeypatch.setattr(longvoice, "MIN_CHAPTER_SECONDS", 1.0)


def fake_overlay(voice, image, folder, seconds):
    """Stands in for the Pillow drawing, which tests/test_youtube_longscenes.py covers when Pillow is installed."""
    (folder / "host").mkdir(exist_ok=True)
    listing = folder / "host" / "host.txt"
    listing.write_text("file 'level-0.png'\n", encoding="utf-8")
    return listing


class Office:
    def __init__(self, tmp_path, draft=None, edge=None, renderer=None, runner=None, hub=None, prerequisites=None,
                 notify=None, sleep=None):
        self.root = tmp_path / "long"
        self.hub = hub or Hub()
        self.jobs = JobManager()
        self.draft = draft or Scripted(reply_of(make_script()))
        self.edge = edge or FakeEdge(10.5)  # chapters of 10 seconds or more, as YouTube needs
        self.renderer = renderer or FakeRenderer()
        self.runner = runner or FakeRunner()
        self.pushes: list[str] = []

        async def default_notify(text):
            self.pushes.append(text)

        parts = Parts(self.draft, self.edge, self.renderer, self.runner, notify or default_notify, fake_overlay)
        self.skill = YoutubeLongSkill(self.root, parts, host_image=tmp_path / "no-host.png",
                                      today=lambda: date(2026, 11, 2), sleep=sleep or asyncio.sleep,
                                      check_prerequisites=prerequisites or (lambda: None))
        self.skill.phone_host = "arvex.tail1234.ts.net"
        self.ctx = SkillContext(hub=self.hub, assistant=types.SimpleNamespace(jobs=self.jobs, brain=None))

    async def say(self, text):
        request = self.skill.match(text)
        assert request is not None, text
        return await self.skill.run(self.ctx, request)

    async def make(self, topic=TOPIC):
        return await self.say(f"make Nova's long video about {topic}")

    async def finish(self):
        job = self.jobs.list()[0]
        await asyncio.wait_for(self.jobs._tasks[job.id], 30)
        return job

    def folders(self):
        return sorted(p for p in self.root.iterdir() if p.is_dir()) if self.root.exists() else []


@pytest.fixture
def office(tmp_path):
    return Office(tmp_path)


# --- phrases ---

@pytest.mark.parametrize("text, expected", [
    ("make Nova's long video about 10 free AI tools", ("make", "10 free AI tools")),
    ("ARVEX, make Nova's long video about 10 free AI tools.", ("make", "10 free AI tools")),
    ("Hey ARVEX make a long video on Windows shortcuts", ("make", "Windows shortcuts")),
    ("create the weekly long video about browser tips", ("make", "browser tips")),
    ("how's the long video going?", ("status", "")),
    ("How is Nova's long video going", ("status", "")),
    ("is the long video ready", ("status", "")),
    ("read me the chapters", ("chapters", "")),
    ("Read me the chapters.", ("chapters", "")),
])
def test_the_phrases_match_locally(office, text, expected):
    assert office.skill.match(text) == expected


@pytest.mark.parametrize("text", [
    "make a nova short about cats", "make Nova's long video", "make Nova's long video about",
    "make Nova's long video about " + "word " * 13, "how's the weather", "how's the short going",
    "review the Short", "read me the credits", "write a video about cats", "what is a long video",
])
def test_other_requests_are_not_taken(office, text):
    assert office.skill.match(text) is None
    assert office.skill.session(office.ctx, text) is None


def test_the_review_phrase_starts_a_confirm_session(office):
    for text in ("review the long video", "Approve the long video", "check my long video", "review Nova's long video"):
        session = office.skill.session(office.ctx, text)
        assert isinstance(session, LongReviewSession) and session.tier is Tier.CONFIRM
    assert office.skill.match("review the long video") is None


def test_off_with_the_setting(monkeypatch, office):
    monkeypatch.setenv("ARVEX_YOUTUBE_LONG", "0")
    assert office.skill.setup(office.ctx) is False
    monkeypatch.setenv("ARVEX_YOUTUBE_LONG", "1")
    assert office.skill.setup(office.ctx) is True
    assert office.skill.root == office.root  # a root given to the skill (the tests) is kept


def test_the_drafts_folder_follows_arvex_youtube_dir_for_the_skill_and_the_phone(monkeypatch):
    monkeypatch.delenv("ARVEX_YOUTUBE_DIR", raising=False)
    monkeypatch.delenv("ARVEX_YOUTUBE_LONG", raising=False)
    assert long_root() == LONG_ROOT
    monkeypatch.setenv("ARVEX_YOUTUBE_DIR", "elsewhere/videos")
    assert long_root() == PROJECT_ROOT / "elsewhere/videos" / "nova" / "long"
    skill = YoutubeLongSkill()
    assert skill.setup(SkillContext(hub=Hub())) is True
    assert skill.root == long_root()  # the phone server asks long_root() too, so both look in the same place


# --- the job ---

async def test_make_starts_a_job_and_the_whole_pipeline_runs_with_fakes(office):
    said = await office.make()
    assert said == SAID_ON_IT.format(topic=TOPIC) and "half an hour" in said
    job = await office.finish()
    assert job.status == FINISHED
    (folder,) = office.folders()
    assert folder.name == "2026-11-02-10-free-ai-tools"
    for name in ("script.json", "voice.wav", "words.json", "timeline.json", "long.mp4", "captions.srt",
                 "description.txt"):
        assert (folder / name).is_file(), name
    assert len(list(folder.glob("scene-*.mp4"))) == 12 and len(office.renderer.calls) == 12
    assert [c["kind"] for c in office.renderer.calls] == ["title", *["tool"] * 10, "outro"]
    assert job.output_tail[-1] == "ready" and "rendering 12/12" in job.output_tail


async def test_the_face_stays_idle_for_the_whole_job(office):
    await office.make()
    await office.finish()
    assert office.hub.sets == []  # no new state, no message: the job never touches the face


async def test_one_push_with_the_topic_and_the_link_only(office):
    await office.make()
    await office.finish()
    assert office.pushes == ["Nova long video ready: 10 free AI tools. Have a look. "
                             "https://arvex.tail1234.ts.net/#long=2026-11-02-10-free-ai-tools"]


async def test_a_failing_push_never_fails_the_job(tmp_path):
    async def broken(text):
        raise RuntimeError("ntfy is down, token sk-secret")

    office = Office(tmp_path, notify=broken)
    await office.make()
    assert (await office.finish()).status == FINISHED


async def test_the_push_is_sent_once_even_if_asked_twice(office):
    await office.make()
    await office.finish()
    folder = office.folders()[0]

    async def again(text):
        office.pushes.append(text)

    await office.skill._push(Parts(None, None, None, None, again), folder, make_script())
    assert len(office.pushes) == 1  # the claim in pushed.json held the second one back


async def test_a_sleeping_arvex_is_free_so_go_to_sleep_never_stalls_the_render(tmp_path):
    async def never(seconds):
        raise AssertionError("the job waited while ARVEX was only asleep")

    office = Office(tmp_path, hub=Hub("sleeping"), sleep=never)
    await office.make()
    assert (await office.finish()).status == FINISHED and office.hub.sets == []


async def test_a_job_waits_while_arvex_is_busy_and_never_renders_over_a_conversation(tmp_path):
    hub = Hub("speaking")
    naps = []
    states = iter(["speaking", "thinking", "idle"])

    async def sleep(seconds):
        naps.append(seconds)
        hub.state = next(states)

    office = Office(tmp_path, hub=hub, sleep=sleep)
    await office.make()
    await office.finish()
    assert naps and hub.state == "idle" and len(office.renderer.calls) == 12


async def test_the_script_is_written_once_and_a_rerun_after_a_scene_failure_picks_up_there(tmp_path):
    office = Office(tmp_path, renderer=FakeRenderer(fail_on=3))
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "the browser couldn't draw a scene" in job.output_tail[-1]
    (folder,) = office.folders()
    assert len(list(folder.glob("scene-*.mp4"))) == 3 and not (folder / "long.mp4").exists()
    spoken = len(office.edge.texts)
    office.renderer.fail_on = None
    assert "On it" in await office.make()
    assert (await office.finish()).status == FINISHED
    assert office.folders() == [folder]  # the same folder, no second draft
    assert len(office.edge.texts) == spoken  # the voice was not recorded again
    assert len(office.draft.prompts) == 1  # and Claude was not asked again
    assert [c["data"]["position"]["chapter"] for c in office.renderer.calls[4:]] == list(range(4, 13))
    assert (folder / "long.mp4").is_file()


async def test_a_finished_video_is_not_resumed_a_new_draft_is_made(tmp_path):
    office = Office(tmp_path)
    await office.make()
    await office.finish()
    office.draft.replies.append(reply_of(make_script()))
    await office.make()
    await office.finish()
    assert [p.name for p in office.folders()] == ["2026-11-02-10-free-ai-tools", "2026-11-02-10-free-ai-tools-2"]


async def test_a_voice_that_runs_too_long_fails_before_any_scene_is_drawn(tmp_path, monkeypatch):
    monkeypatch.setattr(longvoice, "MAX_SECONDS", 10.0)
    office = Office(tmp_path)
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and office.renderer.calls == []
    assert "over the 8-minute limit" in job.output_tail[-1] and "Nothing was rendered" in job.output_tail[-1]
    said = await office.say("how's the long video going")
    assert said.startswith("Nova's long video didn't pass, sir: The voice came out at")
    assert "Ask again and I'll write it shorter" in said and said.endswith("Asking again starts a fresh script.")
    assert "picks up from there" not in said  # nothing is picked up: the next request drafts afresh


async def test_a_rejected_length_is_not_resumed_the_next_request_writes_a_fresh_shorter_script(tmp_path, monkeypatch):
    monkeypatch.setattr(longvoice, "MAX_SECONDS", 10.0)
    office = Office(tmp_path)
    await office.make()
    assert (await office.finish()).status == FAILED
    (first,) = office.folders()
    assert (first / "script.rejected.json").is_file() and not (first / "script.json").is_file()
    assert (first / "voice.wav").is_file() and (first / "timeline.json").is_file()  # nothing deleted
    assert resumable(office.root, "10-free-ai-tools") is None and latest_long(office.root) is None
    assert draft_count(office.root) == 1  # a rejected draft keeps its files, so it keeps its place in the cap
    monkeypatch.setattr(longvoice, "MAX_SECONDS", 480.0)
    office.draft.replies.append(reply_of(make_script()))
    assert "On it" in await office.make()
    assert (await office.finish()).status == FINISHED
    assert len(office.draft.prompts) == 2  # Claude was asked for a new script, with the measured length
    assert "over the 8-minute limit" in office.draft.prompts[1] and "shorter" in office.draft.prompts[1]
    assert [p.name for p in office.folders()] == ["2026-11-02-10-free-ai-tools", "2026-11-02-10-free-ai-tools-2"]
    assert (office.folders()[1] / "long.mp4").is_file()
    assert not (first / "script.json").exists()  # the rejected one stays rejected


async def test_a_final_video_outside_the_limits_is_rejected_the_same_way(tmp_path):
    office = Office(tmp_path, runner=FakeRunner(mp4_seconds=1000.0))
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "outside the 5:00 to 8:00" in job.output_tail[-1]
    (first,) = office.folders()
    assert (first / "script.rejected.json").is_file() and (first / "scene-00.mp4").is_file()
    assert "didn't pass" in await office.say("how's the long video going")
    office.runner.mp4_seconds = None
    office.draft.replies.append(reply_of(make_script()))
    await office.make()
    assert (await office.finish()).status == FINISHED and len(office.draft.prompts) == 2
    assert len(office.folders()) == 2


def test_the_hint_comes_from_the_newest_draft_of_the_topic_only_when_it_was_rejected(tmp_path):
    rejected = make_long(tmp_path, "2026-10-01-cats", video=False)
    reject(rejected.path, LongVideoRejected("The voice came out long.", "write this one shorter"))
    assert json.loads((rejected.path / "rejected.json").read_text())["reason"] == "The voice came out long."
    assert last_hint(tmp_path, "cats") == "write this one shorter"
    assert last_hint(tmp_path, "dogs") == "" and last_hint(tmp_path / "missing", "cats") == ""
    make_long(tmp_path, "2026-10-02-cats")  # a finished one after it: no hint for the next
    assert last_hint(tmp_path, "cats") == ""
    (rejected.path / "rejected.json").write_text("not json")
    assert last_hint(tmp_path, "cats-2") == ""
    broken = make_long(tmp_path, "2026-10-03-cats", video=False)
    reject(broken.path, LongVideoRejected("x", "y"))
    (broken.path / "rejected.json").write_text("not json")
    assert last_hint(tmp_path, "cats") == ""  # an unreadable note is no note


async def test_rejected_drafts_still_hold_a_place_in_the_cap(tmp_path):
    office = Office(tmp_path)
    for n in range(DRAFT_CAP):
        folder = make_long(office.root, f"2026-10-{n + 1:02d}-old-{n}", video=False)
        reject(folder.path, LongVideoRejected("too long", ""))
    assert draft_count(office.root) == DRAFT_CAP
    assert await office.make() == SAID_FULL.format(n=DRAFT_CAP) and office.jobs.list() == []


async def test_a_chapter_under_10_seconds_fails_before_the_render(tmp_path, monkeypatch):
    monkeypatch.setattr(longvoice, "MIN_CHAPTER_SECONDS", 10.0)
    office = Office(tmp_path, edge=FakeEdge(5.0))
    await office.make()
    assert (await office.finish()).status == FAILED and office.renderer.calls == []
    assert (office.folders()[0] / "script.rejected.json").is_file()


async def test_a_broken_timeline_is_voiced_again_instead_of_failing_every_rerun(tmp_path):
    office = Office(tmp_path, renderer=FakeRenderer(fail_on=0))
    await office.make()
    assert (await office.finish()).status == FAILED
    (folder,) = office.folders()
    (folder / "timeline.json").write_text("{not json")
    spoken = len(office.edge.texts)
    office.renderer.fail_on = None
    await office.make()
    assert (await office.finish()).status == FINISHED
    assert len(office.edge.texts) == 2 * spoken and len(office.draft.prompts) == 1 and office.folders() == [folder]


async def test_a_script_that_still_breaks_the_rules_after_one_fix_saves_nothing(tmp_path):
    bad = make_script(words_per_tool=10)
    office = Office(tmp_path, draft=Scripted(reply_of(bad), reply_of(bad)))
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "nothing saved" in job.output_tail[-1]
    assert len(office.draft.prompts) == 2  # one draft and one fix pass, no third try
    assert office.folders() == []  # not even an empty folder, so the next try is not "-2"
    assert office.renderer.calls == [] and office.edge.texts == []


async def test_claude_being_unreachable_fails_the_job_with_a_plain_note(tmp_path):
    class Down:
        async def __call__(self, prompt):
            raise ConnectionError("no internet, key sk-abc")

    office = Office(tmp_path, draft=Down())
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "couldn't reach Claude" in job.output_tail[-1]
    assert "sk-abc" not in " ".join(job.output_tail)


async def test_a_failing_voice_or_ffmpeg_fails_the_job_and_keeps_the_folder(tmp_path):
    office = Office(tmp_path, edge=FakeEdge(2.0, fail_on=2))
    await office.make()
    assert (await office.finish()).status == FAILED
    assert (office.folders()[0] / "script.json").is_file()
    office = Office(tmp_path / "b", runner=FakeRunner(fail_on="-filter_complex"))
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "putting the video together failed" in job.output_tail[-1]


async def test_a_disk_error_is_a_plain_note_without_the_path(tmp_path, monkeypatch):
    office = Office(tmp_path)

    def broken(*args, **kwargs):
        raise PermissionError(13, "denied", "C:\\Users\\dilshan\\secret")

    monkeypatch.setattr("arvex.skills.youtube_long._write_json", broken)
    await office.make()
    job = await office.finish()
    assert job.status == FAILED and "C:" not in " ".join(job.output_tail)
    assert "couldn't be written" in job.output_tail[-1]


async def test_the_kill_switch_gives_the_paused_line_and_starts_nothing(office):
    office.jobs.pause = ToolPause()
    office.jobs.pause.paused = True
    assert await office.make() == SAID_PAUSED
    assert office.jobs.list() == [] and office.folders() == []
    assert office.skill.match("make Nova's long video about cats") is not None  # the skill stays on


async def test_two_requests_in_the_same_moment_start_one_job(office):
    first, second = await asyncio.gather(office.make(), office.make("another topic"))
    assert first == SAID_ON_IT.format(topic=TOPIC)
    assert second.startswith("Nova's long video is already in the works, sir.")
    assert len(office.jobs.list()) == 1
    await office.finish()


async def test_a_second_request_while_one_runs_says_where_it_is(tmp_path):
    gate = asyncio.Event()

    class Slow(FakeRenderer):
        async def render(self, *args):
            await gate.wait()
            await super().render(*args)

    office = Office(tmp_path, renderer=Slow())
    await office.make()
    for _ in range(200):
        await asyncio.sleep(0.01)
        if "rendering 1/12" in office.jobs.list()[0].output_tail:
            break
    said = await office.make("another topic")
    assert "already in the works" in said and "Rendering scene 1 of 12" in said
    assert await office.say("how's the long video going") == "Rendering scene 1 of 12, sir."
    assert len(office.jobs.list()) == 1
    gate.set()
    await office.finish()


async def test_the_draft_cap_blocks_a_new_video_and_deletes_nothing(tmp_path):
    office = Office(tmp_path)
    for n in range(DRAFT_CAP):
        make_long(office.root, f"2026-10-{n + 1:02d}-old-{n}")
    said = await office.make()
    assert said == SAID_FULL.format(n=DRAFT_CAP) and office.jobs.list() == []
    assert len(office.folders()) == DRAFT_CAP


# --- missing tools ---

async def test_a_missing_tool_gives_one_line_and_turns_the_skill_off(tmp_path):
    office = Office(tmp_path, prerequisites=lambda: "ffmpeg isn't installed")
    said = await office.make()
    assert said == SAID_CANT.format(reason="ffmpeg isn't installed")
    assert "I've switched long videos off" in said
    assert office.jobs.list() == [] and office.folders() == []
    for text in ("make Nova's long video about cats", "how's the long video going", "read me the chapters"):
        assert office.skill.match(text) is None
    assert office.skill.session(office.ctx, "review the long video") is None


async def test_without_a_job_manager_there_is_a_plain_line(tmp_path):
    office = Office(tmp_path)
    office.ctx.assistant = types.SimpleNamespace(jobs=None)
    assert "can't run background jobs" in await office.make()


# --- progress ---

async def test_the_progress_answers_follow_the_last_line(office):
    assert await office.say("how's the long video going") == SAID_NONE_RUNNING
    await office.make()
    await office.finish()
    assert await office.say("how's the long video going") == "It's ready, sir. I sent the link to your phone."
    job = office.jobs.list()[0]
    for line, said in (("scripting", "Writing the script, sir."), ("voicing 3/12", "Recording the voice, sir."),
                       ("rendering 7/12", "Rendering scene 7 of 12, sir."), ("assembling", "Putting it together, sir."),
                       ("checking", "Checking it, sir.")):
        job.status = RUNNING
        job.add_line(line)
        assert await office.say("is the long video ready") == said


async def test_a_failed_scene_is_named(tmp_path):
    office = Office(tmp_path, renderer=FakeRenderer(fail_on=6))
    await office.make()
    await office.finish()
    said = await office.say("how's the long video going")
    assert said.startswith("Nova's long video stopped at scene 7, sir: the browser couldn't draw a scene.")


async def test_the_status_answer_reads_memory_only(office, monkeypatch):
    await office.make()
    await office.finish()

    def no_disk(*args, **kwargs):
        raise AssertionError("the status answer touched the disk")

    monkeypatch.setattr("pathlib.Path.read_text", no_disk)
    monkeypatch.setattr("pathlib.Path.iterdir", no_disk)
    assert "ready" in office.skill.status_line(office.ctx)


# --- the chapters ---

async def test_the_chapters_are_read_from_the_timeline(office):
    assert await office.say("read me the chapters") == SAID_NO_LONG
    await office.make()
    await office.finish()
    said = await office.say("read me the chapters")
    assert said.startswith("12 chapters. Zero, 10 free AI tools.") and "Alpha." in said
    assert said.endswith("That's all 12.")


def test_the_chapters_line_is_plain_when_the_timeline_is_unreadable(tmp_path):
    folder = make_long(tmp_path)
    assert chapters_line(folder) == SAID_NO_LONG


# --- the guided review ---

class IO:
    def __init__(self, *answers):
        self.answers, self.said = list(answers), []

    async def say(self, line):
        self.said.append(line)
        return True

    async def listen(self, timeout):
        return Heard(text=self.answers.pop(0) if self.answers else "")

    async def show(self, card):
        pass


class CardHub:
    def __init__(self):
        self.cards = []

    async def send_list(self, name, items):
        self.cards.append((name, items))


async def made_video(tmp_path):
    office = Office(tmp_path)
    await office.make()
    await office.finish()
    return office, ShortFolder(office.folders()[0])


async def test_review_asks_the_four_questions_then_approve_and_approves_on_yes(tmp_path):
    office, folder = await made_video(tmp_path)
    hub = CardHub()
    io = IO("yes", "yes", "yes", "yes", "yes, go ahead")
    reply = await LongReviewSession(office.root, hub).run(io)
    assert reply == SAID_LONG_APPROVED
    assert io.said[1] == "Did you test every tool in this video yourself?"
    assert io.said[-1] == "Approve it? Nothing uploads yet."
    assert "10 free AI tools" in io.said[0] and "4 questions" in io.said[0]
    assert hub.cards[0][0] == "Long video review"
    assert Review(folder, LONG).approved() is True


async def test_a_no_to_tools_tested_keeps_it_a_draft(tmp_path):
    office, folder = await made_video(tmp_path)
    io = IO("no")
    assert await LongReviewSession(office.root, CardHub()).run(io) == "Kept as a draft."
    assert Review(folder, LONG).approved() is False and len(io.said) == 2


@pytest.mark.parametrize("answers", [[], ["yes"], ["yes", "yes", "yes", "yes", "maybe"], ["yes", "yes", "yes", "yes"]])
async def test_silence_or_an_unclear_answer_never_approves(tmp_path, answers):
    office, folder = await made_video(tmp_path)
    await LongReviewSession(office.root, CardHub()).run(IO(*answers))
    assert Review(folder, LONG).approved() is False


async def test_a_failed_auto_check_is_said_and_no_question_is_asked(tmp_path):
    office, folder = await made_video(tmp_path)
    script = json.loads((folder.path / "script.json").read_text())
    script["chapters"][1]["facts"][0]["url"] = "nope"
    (folder.path / "script.json").write_text(json.dumps(script))
    io = IO("yes")
    reply = await LongReviewSession(office.root, CardHub()).run(io)
    assert "without a source" in reply and "stays a draft" in reply and io.said == []


async def test_a_change_after_approval_makes_it_stale(tmp_path):
    office, folder = await made_video(tmp_path)
    await LongReviewSession(office.root, CardHub()).run(IO("yes", "yes", "yes", "yes", "yes"))
    assert Review(folder, LONG).approved()
    (folder.path / "description.txt").write_text("changed")
    assert Review(folder, LONG).approved() is False


async def test_review_without_a_video_says_so(tmp_path):
    assert await LongReviewSession(tmp_path / "none", CardHub()).run(IO()) == SAID_NO_LONG


async def test_a_card_failure_does_not_stop_the_review(tmp_path):
    office, folder = await made_video(tmp_path)

    class BrokenHub:
        async def send_list(self, name, items):
            raise RuntimeError("face is gone")

    reply = await LongReviewSession(office.root, BrokenHub()).run(IO("yes", "yes", "yes", "yes", "yes"))
    assert reply == SAID_LONG_APPROVED


# --- low priority ---

async def test_ffmpeg_starts_below_normal_priority_on_windows_only_when_asked(monkeypatch):
    from arvex.youtube import ffmpeg

    seen = []

    class Proc:
        returncode = 0

        async def wait(self):
            return 0

    async def fake_exec(*args, **kwargs):
        seen.append(kwargs)
        return Proc()

    monkeypatch.setattr(ffmpeg, "ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(ffmpeg, "os", types.SimpleNamespace(name="nt"))
    await ffmpeg.run_ffmpeg(["-i", "a"], 5, low_priority=True)
    await ffmpeg.run_ffmpeg(["-i", "a"], 5)
    monkeypatch.setattr(ffmpeg, "os", types.SimpleNamespace(name="posix"))
    await ffmpeg.run_ffmpeg(["-i", "a"], 5, low_priority=True)
    assert seen[0]["creationflags"] == 0x4000 and "creationflags" not in seen[1] and "creationflags" not in seen[2]
