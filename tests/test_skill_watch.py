import asyncio
from types import SimpleNamespace

import pytest

from arvex.commands import jobs_command
from arvex.jobs import JobManager
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.watch import WatchSkill


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=None):
        self.sent.append(text)


@pytest.fixture
async def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_WATCH_DOWNLOADS", str(tmp_path))
    jobs = JobManager()
    notifier = FakeNotifier()
    ctx = SkillContext(assistant=SimpleNamespace(jobs=jobs), notifier=notifier)
    skill = WatchSkill()
    assert skill.setup(ctx)
    yield skill, ctx, jobs, notifier
    if skill.watchlist is not None:
        await skill.watchlist.close()
    await jobs.close()


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


@pytest.mark.parametrize("text, expected", [
    ("Tell me when the download finishes", ("download", "")),
    ("Hey ARVEX, let me know when my download is done.", ("download", "")),
    ("tell me when that job finishes", ("job", "")),
    ("tell me when the build is done", ("job", "build")),
    ("What are you watching?", ("list", "")),
    ("what are you keeping an eye on", ("list", "")),
    ("Stop watching that", ("cancel", "")),
    ("stop watching the download", ("cancel", "download")),
    ("cancel the watch", ("cancel", "")),
])
def test_match(text, expected):
    assert WatchSkill().match(text) == expected


@pytest.mark.parametrize("text", [
    "cancel that", "cancel the build", "what are the jobs", "tell me a joke", "stop",
    "tell me when the meeting with Sam about the new budget and plans finishes today",
    "remind me when the download finishes",
])
def test_match_leaves_other_requests_alone(text):
    assert WatchSkill().match(text) is None


def test_cancel_that_still_reaches_jobs():
    assert find_skill([WatchSkill()], "cancel that") is None
    assert jobs_command("cancel that") == ("cancel", "")


def test_the_skill_is_found_automatically():
    assert WatchSkill in discover()
    assert any(isinstance(s, WatchSkill) for s in load_skills(SkillContext()))


async def test_set_list_and_cancel_a_download(setup):
    skill, ctx, jobs, notifier = setup
    reply = await say(skill, ctx, "tell me when the download finishes")
    assert reply == "Okay, I'll tell you when the download is done."
    assert await say(skill, ctx, "what are you watching") == "One thing: the download, for less than a minute."
    assert await say(skill, ctx, "stop watching that") == "Stopped watching the download."
    assert await say(skill, ctx, "what are you watching") == "I'm not watching anything."
    assert await say(skill, ctx, "stop watching that") == "I'm not watching anything."


async def test_cancel_something_that_is_not_watched(setup):
    skill, ctx, jobs, notifier = setup
    await say(skill, ctx, "tell me when the download finishes")
    assert await say(skill, ctx, "stop watching the build") == "I'm not watching anything like that."


async def test_watching_a_job_reports_how_it_ended(setup):
    skill, ctx, jobs, notifier = setup
    assert await say(skill, ctx, "tell me when that job finishes") == "There's no job running to watch."
    release = asyncio.Event()

    async def work():
        await release.wait()

    jobs.start_task("build", work)
    skill.lister = lambda: []
    assert await say(skill, ctx, "tell me when the backup finishes") == "I can't see Backup running."
    assert await say(skill, ctx, "tell me when the build finishes") == "Okay, I'll tell you when the build is done."
    assert await say(skill, ctx, "what are you watching") == "One thing: the build, for less than a minute."
    release.set()
    await asyncio.sleep(0.01)
    skill.watchlist._watchers[0].next_check = 0  # due now, after the job has ended
    await skill.watchlist.tick()
    assert notifier.sent == ["The build has finished."]


async def test_the_cap_gets_a_spoken_refusal(setup, monkeypatch):
    skill, ctx, jobs, notifier = setup
    skill.max_watchers = 2
    await say(skill, ctx, "tell me when the download finishes")
    await say(skill, ctx, "tell me when the download finishes")
    assert await say(skill, ctx, "tell me when the download finishes") == (
        "I'm already watching two things. Stop one first.")
    assert (await say(skill, ctx, "what are you watching")).startswith("Two things: the download, for")


async def test_without_a_notifier_it_says_so_instead_of_pretending():
    skill = WatchSkill()
    ctx = SkillContext(assistant=SimpleNamespace(jobs=JobManager()))
    assert "can't" in await say(skill, ctx, "tell me when the download finishes")
    assert skill.watchlist is None


async def test_close_stops_the_watch_list():
    skill = WatchSkill()
    await skill.close()  # nothing started yet: fine
    closed = []

    class FakeList:
        async def close(self):
            closed.append(True)

    skill.watchlist = FakeList()
    await skill.close()
    assert closed == [True]


# --- programs ---------------------------------------------------------------
class Procs:
    """A fake process list and clock."""

    def __init__(self, procs):
        self.procs = list(procs)
        self.now = 10_000.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return list(self.procs)


def _due(skill):
    for w in skill.watchlist._watchers:
        w.next_check = 0


@pytest.mark.parametrize("text, expected", [
    ("tell me when Blender finishes", ("job", "blender")),
    ("tell me when blender closes", ("job", "blender")),
    ("tell me when that program finishes", ("which", "")),
    ("tell me when it is done", ("it", "")),
])
def test_match_programs(text, expected):
    assert WatchSkill().match(text) == expected


async def test_a_program_exits_and_is_reported_once_with_its_duration(setup):
    skill, ctx, jobs, notifier = setup
    procs = skill.lister = Procs([(10, "Blender.exe", 10_000.0 - 42 * 60)])
    skill.clock = lambda: procs.now
    assert await say(skill, ctx, "tell me when blender finishes") == "Okay, I'll tell you when Blender is done."
    assert await say(skill, ctx, "what are you watching") == "One thing: the Blender, for less than a minute."
    _due(skill)
    await skill.watchlist.tick()
    assert notifier.sent == []
    procs.procs = []
    _due(skill)
    await skill.watchlist.tick()
    await skill.watchlist.tick()
    assert notifier.sent == ["Blender has finished, after 42 minutes."]
    assert skill.watchlist.list() == []


async def test_a_program_that_is_not_running_is_refused_and_not_watched(setup):
    skill, ctx, jobs, notifier = setup
    skill.lister = Procs([(1, "chrome.exe", 1.0)])
    assert await say(skill, ctx, "tell me when blender finishes") == "I can't see Blender running."
    assert skill.watchlist.list() == []


async def test_which_program_is_asked_and_nothing_is_watched(setup):
    skill, ctx, jobs, notifier = setup
    skill.lister = Procs([(1, "blender.exe", 1.0)])
    assert await say(skill, ctx, "tell me when that program finishes") == "Which program?"
    assert await say(skill, ctx, "tell me when it finishes") == "Which program?"
    assert skill.watchlist.list() == []


async def test_a_running_job_wins_over_a_program_with_the_same_name(setup):
    skill, ctx, jobs, notifier = setup
    skill.lister = Procs([(1, "build.exe", 1.0)])
    release = asyncio.Event()

    async def work():
        await release.wait()

    jobs.start_task("build", work)
    assert await say(skill, ctx, "tell me when the build finishes") == "Okay, I'll tell you when the build is done."
    assert skill.lister.calls == 0
    release.set()


async def test_a_program_watcher_can_be_listed_and_stopped_by_name(setup):
    skill, ctx, jobs, notifier = setup
    skill.lister = Procs([(1, "blender.exe", 1.0)])
    await say(skill, ctx, "tell me when blender finishes")
    assert await say(skill, ctx, "stop watching blender") == "Stopped watching the Blender."
    assert skill.watchlist.list() == []


async def test_an_unreadable_process_list_is_said_not_raised(setup):
    skill, ctx, jobs, notifier = setup

    def broken():
        raise ImportError("no psutil")

    skill.lister = broken
    assert await say(skill, ctx, "tell me when blender finishes") == "I can't look at the running programs right now."
    assert skill.watchlist.list() == []


async def test_the_download_alert_never_names_the_file(setup, tmp_path):
    skill, ctx, jobs, notifier = setup
    await say(skill, ctx, "tell me when the download finishes")
    watchlist = skill.watchlist

    async def tick():
        for watcher in watchlist.list():
            watcher.next_check = 0.0
        await watchlist.tick()

    await tick()  # the first look takes the baseline
    (tmp_path / "secret-tax-return.pdf").write_bytes(b"x")
    for _ in range(4):
        await tick()
    assert notifier.sent == ["Your download has finished."]
    assert watchlist.list() == []
