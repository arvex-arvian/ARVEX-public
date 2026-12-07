"""Daily Shorts (#1850): the two daily jobs. Exactly 2 a day across reruns, "skip the Short today" and the busy-OKs
rule hold both, a failed video never counts, and with the setting off the schedule is as before.

The real Shorts and ideas skills with a fake Claude, voiceover and editor. No network, ffmpeg, mic or API key."""

import asyncio
import json
from datetime import date, datetime, time
from types import SimpleNamespace

import pytest

from arvex.autopilot import daily_state, default_jobs
from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.jobs import Adapters
from arvex.autopilot.oks import OkQueue
from arvex.autopilot.planner import make_plan
from arvex.autopilot.routine import Daily, NotBuiltYet
from arvex.skills import SkillContext
from arvex.skills import _daily_shorts_words as w
from arvex.skills.daily_shorts import DailyShortsSkill
from arvex.skills.youtube_ideas import YoutubeIdeasSkill
from arvex.youtube.edit import EditError
from tests.test_autopilot_jobs import script_reply
from tests.test_skill_weekly_shorts import Shorts

NOW = datetime(2026, 12, 4, 7, 30)


class Visuals:
    name = "youtube_visuals"

    def __init__(self, fail=False):
        self.fail, self.built = fail, []

    async def build_short(self, folder):
        if self.fail:
            raise EditError("no clips")
        (folder.path / "short.mp4").write_bytes(b"mp4")
        self.built.append(folder.path.name)


class Office:
    def __init__(self, tmp_path, monkeypatch, channel="nova", visuals=None, allows=True, on="1"):
        monkeypatch.setenv("ARVEX_DAILY_SHORTS", on)
        self.now = {"at": NOW}
        self.queue = OkQueue(tmp_path / "oks.json")
        monkeypatch.setattr(autopilot_jobs, "QUEUE", self.queue)
        calls = iter(range(1, 100))

        async def ideas(system, user):
            n = next(calls)
            return json.dumps([{"title": f"Tip number {n} for you", "hook": "Try it.", "source": "brain"}])

        async def draft(prompt):
            return script_reply()

        self.ideas = YoutubeIdeasSkill(sources=[], generate=ideas, path=tmp_path / "ideas.json")
        self.shorts = Shorts(root=tmp_path / "youtube", draft=draft, clock=lambda: self.now["at"])
        self.visuals = visuals or Visuals()
        self.autopilot = SimpleNamespace(name="autopilot", _plan_allows=lambda key: allows)
        self.skill = DailyShortsSkill(path=tmp_path / "autopilot" / "daily-shorts.json", clock=lambda: self.now["at"])
        self.ctx = SkillContext(assistant=SimpleNamespace(
            skills=[self.ideas, self.shorts, self.visuals, self.autopilot, self.skill]))
        for s in (self.ideas, self.shorts, self.skill):
            s.setup(self.ctx)
        if channel:
            daily_state.save(self.skill.path, channel)
        self.jobs = Adapters(lambda: self.ctx)

    def run(self):
        return asyncio.run(self.jobs.daily_short())

    def made(self):
        return daily_state.made_today(self.shorts.shorts_root, "nova", NOW.date())


def test_two_a_day_and_never_a_third(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch)
    assert office.run() == w.LINE_MADE.format(name="Nova", n=1)
    assert office.run() == w.LINE_MADE.format(name="Nova", n=2)
    assert office.run() == w.LINE_DONE  # a rerun or a run by hand makes no third
    assert office.made() == 2 and len(office.visuals.built) == 2
    waiting = office.queue.waiting()
    assert [i.kind for i in waiting] == ["upload", "upload"]
    assert {i.ref for i in waiting} == {"short:" + n for n in office.visuals.built}
    assert all("Nova Short" in i.summary for i in waiting)
    for name in office.visuals.built:  # written for the channel, through the free path
        script = json.loads((office.shorts.shorts_root / name / "script.json").read_text(encoding="utf-8"))
        assert script["channel"] == "nova"
    office.now["at"] = datetime(2026, 12, 5, 7, 30)  # the next day makes two more
    assert office.run() == w.LINE_MADE.format(name="Nova", n=1)


def test_off_makes_nothing(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, channel=None)
    assert office.run() == w.LINE_OFF
    office = Office(tmp_path / "b", monkeypatch, on="0")  # a channel saved, but the setting is off
    assert office.run() == w.LINE_OFF
    assert office.visuals.built == [] and office.queue.waiting() == []


def test_skip_the_short_today_skips_both(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, allows=False)
    assert office.run() == w.LINE_SKIPPED
    assert office.run() == w.LINE_SKIPPED
    assert office.made() == 0 and office.visuals.built == []


def test_more_than_five_oks_waiting_holds_it_back(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch)
    for n in range(6):
        office.queue.ask("send", f"draft {n}", f"x:{n}")
    assert office.run() == w.LINE_BUSY.format(n=6)
    assert office.visuals.built == []
    plan = make_plan(NOW.date(), 6)  # the planner's rule holds both slots too
    assert not plan.allows("daily_short_1") and not plan.allows("daily_short_2")
    assert make_plan(NOW.date(), 5).allows("daily_short_1")


def test_a_failed_video_never_counts(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, visuals=Visuals(fail=True))
    assert office.run() == w.LINE_NO_VIDEO
    assert office.made() == 0 and office.queue.waiting() == []
    office.visuals.fail = False
    assert office.run() == w.LINE_MADE.format(name="Nova", n=1)


def test_a_missing_skill_is_not_built_yet(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch)
    office.ctx.assistant.skills.remove(office.visuals)
    with pytest.raises(NotBuiltYet):
        office.run()
    office.ctx.assistant.skills.remove(office.skill)
    with pytest.raises(NotBuiltYet):
        office.run()


def test_the_jobs_are_added_only_with_the_setting():
    plain = [j.key for j in default_jobs()]
    assert "daily_short_1" not in plain and "daily_short_2" not in plain
    jobs = {j.key: j for j in default_jobs(daily=True)}
    assert list(jobs)[:len(plain)] == plain  # the existing jobs keep their order: they go first
    assert jobs["daily_short_1"].schedule == Daily(time(7, 30))
    assert jobs["daily_short_2"].schedule == Daily(time(8, 30))
    assert jobs["daily_short_1"].label == "autopilot first daily Short"


@pytest.mark.parametrize("on, want", [("1", True), ("", False), ("0", False)])
async def test_the_autopilot_adds_the_jobs_only_with_the_setting(tmp_path, monkeypatch, on, want):
    from arvex.skills.autopilot import AutopilotSkill

    monkeypatch.setenv("ARVEX_DAILY_SHORTS", on)
    monkeypatch.delenv("ARVEX_AUTOPILOT", raising=False)
    pilot = AutopilotSkill()
    pilot.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    try:
        keys = [j.key for j in pilot.routine.jobs]
        assert ("daily_short_1" in keys and "daily_short_2" in keys) is want
    finally:
        await pilot.close()


def test_the_day_marker_is_per_day(tmp_path):
    folder = tmp_path / "s" / "x"
    folder.mkdir(parents=True)
    daily_state.mark(folder, "nova", date(2026, 12, 3))
    assert daily_state.made_today(tmp_path / "s", "nova", date(2026, 12, 4)) == 0
    assert daily_state.made_today(tmp_path / "s", "nova", date(2026, 12, 3)) == 1
    assert daily_state.made_today(tmp_path / "s", "byte", date(2026, 12, 3)) == 0
