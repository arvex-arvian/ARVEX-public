"""The autopilot voice commands (#973): on, off, is it on, what's it doing; off by default."""

import asyncio
from datetime import datetime
from datetime import time as dtime
from types import SimpleNamespace

import pytest

from arvex import commands
from arvex.autopilot.routine import Daily, Hourly, NotBuiltYet, RoutineJob, Weekly
from arvex.commands import jobs_command
from arvex.jobs import FINISHED, JobManager
from arvex.notify.policy import Urgency
from arvex.pause import ToolPause
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.autopilot import AutopilotSkill, spoken_clock, spoken_when
from arvex.tools import Tier

NOW = datetime(2026, 10, 27, 22, 15)  # a Tuesday

@pytest.fixture(autouse=True)
def no_real_sleep_setting(monkeypatch):
    """Tests never change the real PC's sleep setting; they record what the skill asked for."""
    asked = []
    monkeypatch.setattr("arvex.autopilot.awake._set_state", lambda flags: asked.append(flags) or True)
    return asked


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
        self.sent.append((text, urgency))


class Body:
    def __init__(self, fail=False):
        self.runs = 0
        self.fail = fail
        self.gate: asyncio.Event | None = None

    async def __call__(self):
        self.runs += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("boom")


def make_skill(tmp_path, monkeypatch, jobs=None, env=None):
    monkeypatch.delenv("ARVEX_AUTOPILOT", raising=False)
    if env is not None:
        monkeypatch.setenv("ARVEX_AUTOPILOT", env)
    pause = ToolPause()
    assistant = SimpleNamespace(jobs=JobManager(pause=pause), pause=pause, notes_running=lambda: False)
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db"), assistant=assistant,
                       notifier=FakeNotifier())
    skill = AutopilotSkill()
    skill.clock = lambda: NOW
    assert skill.setup(ctx)
    if jobs is not None:
        on = skill.routine.on
        skill.routine = skill.build_routine(jobs, tmp_path / "autopilot" / "state.json")
        skill.routine.load()
        skill.routine.on = on
    return skill, ctx


async def settle(ctx):
    tasks = list(ctx.assistant.jobs._tasks.values())
    if tasks:
        await asyncio.wait(tasks)


def test_discovered():
    assert AutopilotSkill in discover()


# ---------------------------------------------------------------- on at start


async def test_off_by_default(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.routine.on is False
    assert skill._task is None
    assert skill.routine.state_path == tmp_path / "autopilot" / "state.json"
    assert await skill.routine.tick() is None


async def test_arvex_autopilot_1_turns_it_on_at_start(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch, env="1")
    try:
        assert skill.routine.on is True
        assert skill._task is not None and not skill._task.done()
    finally:
        await skill.close()
    assert skill._task is None and skill.routine.on is False


async def test_the_checker_runs_jobs_in_the_background(tmp_path, monkeypatch):
    body = Body()
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("test_job", Hourly(), body)])
    skill.interval = 0.01
    try:
        assert await skill.run(ctx, "on")
        for _ in range(200):
            if body.runs:
                break
            await asyncio.sleep(0.01)
        assert body.runs == 1
    finally:
        await skill.close()


# ---------------------------------------------------------------- phrases


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, start the autopilot.", "on"),
    ("Turn on the autopilot please", "on"),
    ("switch on auto-pilot", "on"),
    ("enable autopilot", "on"),
    ("resume the auto pilot", "on"),
    ("autopilot on", "on"),
    ("turn the autopilot on", "on"),
    ("Stop the autopilot.", "off"),
    ("pause the autopilot", "off"),
    ("cancel autopilot", "off"),
    ("disable the autopilot now", "off"),
    ("autopilot off", "off"),
    ("Is the autopilot on?", "is_on"),
    ("is autopilot running", "is_on"),
    ("is the autopilot off", "is_on"),
    ("autopilot status", "is_on"),
    ("What's the autopilot doing?", "doing"),
    ("what is the autopilot up to", "doing"),
    ("what's the autopilot working on", "doing"),
    ("what's on the autopilot", "doing"),
    ("What's next on the autopilot?", "doing"),
])
def test_matches(tmp_path, monkeypatch, text, wanted):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == wanted


@pytest.mark.parametrize("text", [
    "what is an autopilot",
    "how does autopilot work on a plane",
    "is Tesla autopilot safe",
    "should I start the autopilot tonight?",
    "why did the autopilot stop?",
    "stop",
    "stop everything",
    "ARVEX, stop",
    "cancel the gig check",
    "what are you working on?",
])
def test_does_not_match(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) is None


def test_stop_the_autopilot_is_taken_before_the_jobs_command(tmp_path, monkeypatch):
    # Skills are asked before jobs_command, which would otherwise cancel "autopilot ..." jobs.
    assert jobs_command("stop the autopilot") is not None
    skill, _ = make_skill(tmp_path, monkeypatch)
    found = find_skill([skill], "stop the autopilot")
    assert found is not None and found[0] is skill


def test_only_turning_it_on_is_held_by_voice_lock(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.tier_for("on") is Tier.CONFIRM
    assert {skill.tier_for(r) for r in ("off", "is_on", "doing", ("run", "email_check"))} == {Tier.SAFE}


# ---------------------------------------------------------------- run a job now (#974)


@pytest.mark.parametrize("text, key", [
    ("ARVEX, run the email check now.", "email_check"),
    ("run the mail check", "email_check"),
    ("Run the sales check now", "sales_check"),
    ("run the Apify check now", "apify_check"),
    ("please do the gig check now", "gig_check"),
    ("run a gig check", "gig_check"),
    ("Make a Short now.", "short"),
    ("make a YouTube short now", "short"),
    ("ARVEX, make one Short", "short"),
    ("ARVEX, run the niche scan.", "niche_scan"),
    ("do a niche scan now", "niche_scan"),
    ("Run the shop check now.", "shop_check"),  # #1077
    ("do the shop check", "shop_check"),
])
def test_run_now_matches(tmp_path, monkeypatch, text, key):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == ("run", key)


@pytest.mark.parametrize("text", [
    "run the email check every morning",
    "how did the email check go",
    "make a Short about cats",
    "make a short list of groceries",
    "write a Short about cats",
    "run the tests",
    "run the niche scan every hour",
    "what did the niche scan cost",
    "what's my niche",
])
def test_run_now_does_not_match(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) is None


@pytest.mark.parametrize("text", ["run the email check now", "run the gig check now", "make a short now",
                                  "run the niche scan", "what did the niche scan find", "run the shop check now",
                                  "how are the new shops doing", "any new shop sales or messages"])
def test_run_now_phrases_are_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


@pytest.mark.parametrize("text", ["ARVEX, what did the niche scan find?", "what did today's niche scan find",
                                  "What's in the niche scan?", "what did the latest niche scan say"])
def test_niche_found_matches(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == ("niche", "latest")
    assert skill.tier_for(("niche", "latest")) == Tier.SAFE and skill.tier_for(("run", "niche_scan")) == Tier.SAFE


async def test_run_the_niche_scan_starts_the_real_job(tmp_path, monkeypatch):
    """The default schedule's niche scan, through run_now: with no work brain it ends quietly as not built."""
    skill, ctx = make_skill(tmp_path, monkeypatch)
    assert await skill.run(ctx, skill.match("run the niche scan")) == (
        "Running the niche scan now. I'll tell you when it's done.")
    await settle(ctx)
    assert dict((j.key, r) for j, r in skill.routine.last_results())["niche_scan"].startswith("not built yet")


async def test_what_did_the_niche_scan_find(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    assert skill.niche_dir == tmp_path / "autopilot" / "niche-scans"
    assert await skill.run(ctx, skill.match("what did the niche scan find?")) == "No niche scan yet."
    skill.niche_dir.mkdir(parents=True)
    (skill.niche_dir / "2026-10-27.md").write_text("Top niche: AI-built app rescue (score 8/10).\n\n# Niche scan\n",
                                                   encoding="utf-8")
    said = await skill.run(ctx, ("niche", "latest"))
    assert said == "The top niche today is AI-built app rescue, scored 8 out of 10."


async def test_an_unreadable_niche_scan_folder_is_said_plainly(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)

    def broken(folder, today):
        raise PermissionError("denied")

    monkeypatch.setattr("arvex.skills.autopilot.niche_latest_line", broken)
    assert await skill.run(ctx, ("niche", "latest")) == "I couldn't read the latest niche scan."


async def test_run_now_starts_the_job_then_notes_its_result(tmp_path, monkeypatch):
    async def drafts():
        return "2 reply drafts"

    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("email_check", Hourly(), drafts)])
    assert await skill.run(ctx, skill.match("run the email check now")) == (
        "Running the email check now. I'll tell you when it's done.")
    await settle(ctx)
    assert ctx.notifier.sent == [("The email check: 2 reply drafts.", Urgency.NORMAL)]
    assert skill.routine.on is False  # running one job never turns the autopilot on


async def test_make_a_short_now(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("short", Hourly(), Body())])
    assert await skill.run(ctx, ("run", "short")) == "Making a Short now. I'll tell you when it's done."
    await settle(ctx)


async def test_run_now_says_why_it_cannot(tmp_path, monkeypatch):
    email = Body()
    email.gate = asyncio.Event()
    jobs = [RoutineJob("email_check", Hourly(), email), RoutineJob("sales_check", Hourly(), Body()),
            RoutineJob("niche_scan", Hourly())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    assert await skill.run(ctx, ("run", "niche_scan")) == "The niche scan isn't built yet."
    ctx.assistant.pause.pause()
    assert await skill.run(ctx, ("run", "email_check")) == "I can't while tools are paused."
    ctx.assistant.pause.resume()
    ctx.assistant.notes_running = lambda: True
    assert await skill.run(ctx, ("run", "email_check")) == "I can't while meeting notes run."
    ctx.assistant.notes_running = lambda: False
    skill.routine.budget_ok = lambda key: False
    assert await skill.run(ctx, ("run", "email_check")) == "The budget says no more autopilot work for now."
    skill.routine.budget_ok = lambda key: True
    assert (await skill.run(ctx, ("run", "email_check"))).startswith("Running the email check now.")
    await asyncio.sleep(0)
    assert await skill.run(ctx, ("run", "email_check")) == "The email check is already running."
    assert await skill.run(ctx, ("run", "sales_check")) == (
        "I can't yet, the email check is running. One autopilot job at a time.")
    assert await skill.run(ctx, "doing") == (
        "The autopilot's off, but the email check is running now.")
    email.gate.set()
    await settle(ctx)
    ctx.assistant.jobs = None
    assert await skill.run(ctx, ("run", "email_check")) == "I can't start jobs right now."


async def test_doing_gives_each_last_result(tmp_path, monkeypatch):
    async def drafts():
        return "2 reply drafts."

    async def gigs():
        raise NotBuiltYet("the gig finder comes later")

    jobs = [RoutineJob("gig_check", Hourly(), gigs), RoutineJob("email_check", Hourly(), drafts),
            RoutineJob("sales_check", Daily(dtime(7, 0)), Body())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.routine.state["sales_check"].last_slot = datetime(2026, 10, 27, 7, 0)
    skill.routine.on = True
    for _ in range(2):
        await skill.routine.tick()
        await settle(ctx)
    assert await skill.run(ctx, "doing") == (
        "Nothing right now. Next, the email check at 11 PM."
        " Last results: the gig check, not built yet; the email check, 2 reply drafts.")
    skill.routine.on = False
    assert await skill.run(ctx, "doing") == (
        "The autopilot's off, so nothing's running."
        " Last results: the gig check, not built yet; the email check, 2 reply drafts.")


def test_the_real_schedule_is_wired_with_the_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_AUTOPILOT_SHORTS_PER_WEEK", "5")
    skill, _ = make_skill(tmp_path, monkeypatch)
    jobs = {j.key: j for j in skill.routine.jobs}
    assert jobs["short"].schedule.times == 5 and jobs["email_check"].run is not None


async def test_the_real_jobs_find_the_skills_through_arvex(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)  # no skills on the fake assistant: each is "not built yet"
    ctx.assistant.skills = []
    assert await skill.run(ctx, ("run", "sales_check")) == "Running the sales check now. I'll tell you when it's done."
    await settle(ctx)
    assert ctx.notifier.sent[-1][0] == "The sales check: not built yet: the shop is off."


# ---------------------------------------------------------------- start


async def test_start_when_off(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("sales_check", Daily(dtime(7, 0)), Body())])
    skill.routine.state["sales_check"].last_slot = datetime(2026, 10, 27, 7, 0)
    try:
        said = await skill.run(ctx, "on")
        assert said == "Autopilot's on until ARVEX restarts. First up, the sales check tomorrow at 7 AM."
        assert skill.routine.on is True
        assert await skill.run(ctx, "on") == "The autopilot's already on."
    finally:
        await skill.close()


async def test_start_after_a_voice_stop_when_the_setting_is_on(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, env="1", jobs=[RoutineJob("gig_check", Hourly(), Body())])
    skill.routine.state["gig_check"].last_slot = datetime(2026, 10, 27, 22, 0)
    try:
        assert await skill.run(ctx, "off") == "Autopilot's off."
        assert await skill.run(ctx, "on") == "Autopilot's on. First up, the gig check at 11 PM."
    finally:
        await skill.close()


async def test_start_with_no_jobs_built(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("niche_scan", Hourly())])
    try:
        assert await skill.run(ctx, "on") == "Autopilot's on, but it has no jobs yet."
    finally:
        await skill.close()


async def test_start_clears_paused_jobs(tmp_path, monkeypatch):
    jobs = [RoutineJob("niche_scan", Hourly(), Body()), RoutineJob("gig_check", Hourly(), Body())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.routine.on = True
    skill.routine.state["niche_scan"].failures = 3
    assert await skill.run(ctx, "on") == "The autopilot's already on. I've un-paused the niche scan."
    assert skill.routine.paused() == []
    assert '"failures": 0' in skill.routine.state_path.read_text(encoding="utf-8")
    for job in jobs:
        skill.routine.state[job.key].failures = 3
    skill.routine.on = False
    try:
        said = await skill.run(ctx, "on")
        assert said.endswith(" I've un-paused 2 jobs.")
    finally:
        await skill.close()


# ---------------------------------------------------------------- stop


async def test_stop_while_a_job_runs_lets_it_finish(tmp_path, monkeypatch):
    first, second = Body(), Body()
    first.gate = asyncio.Event()
    jobs = [RoutineJob("gig_check", Hourly(), first), RoutineJob("email_check", Hourly(), second)]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.routine.on = True
    await skill.routine.tick()
    await asyncio.sleep(0)
    said = await skill.run(ctx, "off")
    assert said == "Autopilot's off. I'll let the gig check finish, then nothing new starts."
    assert [j.label for j in ctx.assistant.jobs.running()] == ["autopilot gig check"]
    first.gate.set()
    await settle(ctx)
    assert ctx.assistant.jobs.list()[0].status == FINISHED
    assert await skill.routine.tick() is None  # nothing new starts
    assert second.runs == 0
    assert await skill.run(ctx, "off") == "The autopilot's already off."


# ---------------------------------------------------------------- is it on


async def test_is_on(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("gig_check", Hourly(), Body())])
    assert await skill.run(ctx, "is_on") == "No, it's off. Say start the autopilot to turn it on."
    skill.routine.on = True
    skill.routine.state["gig_check"].last_slot = datetime(2026, 10, 27, 22, 0)
    assert await skill.run(ctx, "is_on") == "Yes, it's on. Next up, the gig check at 11 PM."
    ctx.assistant.pause.pause()
    assert await skill.run(ctx, "is_on") == "It's on, but waiting while tools are paused."
    ctx.assistant.pause.resume()
    ctx.assistant.notes_running = lambda: True
    assert await skill.run(ctx, "is_on") == "It's on, but waiting while meeting notes run."


# ---------------------------------------------------------------- what's it doing


async def test_doing_when_off(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    assert await skill.run(ctx, "doing") == "The autopilot's off, so nothing's running."


async def test_doing_while_a_job_runs(tmp_path, monkeypatch):
    email = Body()
    email.gate = asyncio.Event()
    jobs = [RoutineJob("email_check", Hourly(), email), RoutineJob("sales_check", Daily(dtime(7, 0)), Body()),
            RoutineJob("later_thing", Hourly())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.routine.on = True
    skill.routine.state["sales_check"].last_slot = datetime(2026, 10, 27, 7, 0)
    await skill.routine.tick()
    await asyncio.sleep(0)
    said = await skill.run(ctx, "doing")
    assert said == "Running the email check now. Next, the sales check tomorrow at 7 AM."
    email.gate.set()
    await settle(ctx)
    said = await skill.run(ctx, "doing")
    assert said == ("Nothing right now. Next, the email check at 11 PM."  # "later thing" isn't built: never said
                    " Last results: the email check, done.")


async def test_doing_while_held_and_with_paused_jobs(tmp_path, monkeypatch):
    jobs = [RoutineJob("gig_check", Hourly(), Body()), RoutineJob("niche_scan", Hourly(), Body()),
            RoutineJob("short", Hourly(), Body()), RoutineJob("email_check", Hourly(), Body())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.routine.on = True
    for job in jobs:
        skill.routine.state[job.key].last_slot = datetime(2026, 10, 27, 22, 0)
    ctx.assistant.pause.pause()
    assert await skill.run(ctx, "doing") == "Nothing right now, tools are paused. Next, the gig check at 11 PM."
    ctx.assistant.pause.resume()
    skill.routine.state["niche_scan"].failures = 3
    said = await skill.run(ctx, "doing")
    assert said == "Nothing right now. Next, the gig check at 11 PM. The niche scan is paused after three failures."
    skill.routine.state["short"].failures = 3
    assert (await skill.run(ctx, "doing")).endswith(" The niche scan and the Short are paused.")
    skill.routine.state["gig_check"].failures = 3
    assert (await skill.run(ctx, "doing")).endswith(" 3 jobs are paused.")


# ---------------------------------------------------------------- the paused note


async def test_the_paused_note_goes_through_the_notifier_once(tmp_path, monkeypatch):
    body = Body(fail=True)
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("gig_check", Hourly(), body)])
    skill.routine.on = True
    clock = {"now": datetime(2026, 10, 28, 0, 0)}
    skill.clock = lambda: clock["now"]
    for hour in range(5):
        clock["now"] = datetime(2026, 10, 28, hour, 0)
        await skill.routine.tick()
        await settle(ctx)
    assert body.runs == 3
    assert ctx.notifier.sent == [("The gig check failed three times in a row, so I've paused it. "
                                  "Say start the autopilot to try again.", Urgency.NORMAL)]


async def test_no_notifier_yet_is_logged_not_raised(tmp_path, monkeypatch, caplog):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    ctx.notifier = None
    await skill._notify("anything")
    assert "autopilot note was not sent" in caplog.text


# ---------------------------------------------------------------- spoken times


@pytest.mark.parametrize("at, said", [
    (datetime(2026, 10, 27, 7, 0), "7 AM"),
    (datetime(2026, 10, 27, 14, 30), "2:30 PM"),
    (datetime(2026, 10, 27, 12, 0), "noon"),
    (datetime(2026, 10, 27, 0, 0), "midnight"),
    (datetime(2026, 10, 27, 0, 30), "12:30 AM"),
    (datetime(2026, 10, 27, 12, 5), "12:05 PM"),
])
def test_spoken_clock(at, said):
    assert spoken_clock(at) == said


def test_spoken_when():
    assert spoken_when(datetime(2026, 10, 27, 23, 0), NOW) == "at 11 PM"
    assert spoken_when(datetime(2026, 10, 28, 7, 0), NOW) == "tomorrow at 7 AM"
    assert spoken_when(datetime(2026, 10, 30, 9, 0), NOW) == "on Friday at 9 AM"
    assert spoken_when(NOW, NOW) == "right away"


# ---------------------------------------------------------------- final OKs (#976)


@pytest.mark.parametrize("text", ["What's waiting for my OK?", "is anything waiting for my okay",
                                  "what needs my OK", "ARVEX, anything waiting for my ok"])
def test_oks_list_matches(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == ("ok", "list")


def offer(skill, item_id):
    """As if the item was read out this turn, and the next turn has started."""
    skill._offered = (item_id, NOW, skill._turn)
    skill.on_turn()


def test_answers_only_count_right_after_an_item_was_read_out(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch)
    skill.oks.ask("send", "2 buyer reply drafts", "mail")
    assert skill.match("yes, send it") is None and skill.match("not now") is None
    item = skill.oks.waiting()[0].id
    offer(skill, item)
    assert skill.match("Yes, send it.") == ("ok", "yes")
    offer(skill, item)
    assert skill.match("not now") == ("ok", "later")
    offer(skill, item)
    assert skill.match("drop it") == ("ok", "drop")


@pytest.mark.parametrize("text", ["yes, go ahead", "yes, do it", "yes, publish it", "yes", "OK", "sure", "go ahead"])
def test_a_loose_or_mismatched_yes_never_approves(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    skill.oks.ask("send", "2 buyer reply drafts", "mail")
    offer(skill, skill.oks.waiting()[0].id)
    assert skill.match(text) == ("ok", "loose")
    assert skill.tier_for(("ok", "loose")) is Tier.SAFE


async def test_a_loose_yes_says_the_exact_words_and_they_still_count(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("send", "2 buyer reply drafts", "mail")
        await skill.run(ctx, ("ok", "list"))
        skill.on_turn()
        assert skill.match("yes please") == ("ok", "loose")
        assert await skill.run(ctx, ("ok", "loose")) == (
            "To be safe I need the exact words: say yes, send it. Or say not now, or drop it.")
        skill.on_turn()
        assert skill.oks.waiting() and skill.match("yes, send it") == ("ok", "yes")
        skill.oks.ask("money", "buy Upwork Connects", "connects")
        offer(skill, skill.oks.waiting()[-1].id)
        assert await skill.run(ctx, ("ok", "loose")) == (
            "To be safe I need the exact words: say yes, do it. Or say not now, or drop it.")
    finally:
        await skill.close()


@pytest.mark.parametrize("text", ["not now", "no, not now", "not right now", "no, not right now", "not yet",
                                  "later", "maybe later", "ask me later"])
def test_every_way_of_saying_not_now(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    skill.oks.ask("send", "2 buyer reply drafts", "mail")
    offer(skill, skill.oks.waiting()[0].id)
    assert skill.match(text) == ("ok", "later")


def test_anything_else_said_ends_the_follow_up(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch)
    skill.oks.ask("send", "2 buyer reply drafts", "mail")
    offer(skill, skill.oks.waiting()[0].id)
    assert skill.match("set a reminder for five") is None
    skill.on_turn()
    assert skill.match("yes, send it") is None  # the next thing said was something else
    assert skill.tier_for(("ok", "yes")) is Tier.CONFIRM and skill.tier_for(("ok", "drop")) is Tier.SAFE


def test_a_turn_another_skill_handled_still_ends_the_follow_up(tmp_path, monkeypatch):
    """G#418: "what time is it?" goes to another command, so this skill's match never runs; a "yes, send it"
    after it must not approve the item read out two turns ago."""
    skill, _ = make_skill(tmp_path, monkeypatch)
    skill.oks.ask("send", "2 buyer reply drafts", "mail")
    offer(skill, skill.oks.waiting()[0].id)  # turn 1: something else, handled elsewhere
    skill.on_turn()  # turn 2
    assert skill.match("yes, send it") is None


async def test_the_assistant_tells_every_skill_a_turn_started(tmp_path, monkeypatch):
    from arvex.assistant import Assistant

    class Counting:
        name = "counting"
        turns = 0

        def on_turn(self):
            self.turns += 1

        def match(self, text):
            return None

    class Broken(Counting):
        name = "broken"

        def on_turn(self):
            raise RuntimeError("boom")

    counting = Counting()
    assistant = Assistant.__new__(Assistant)
    assistant.skills = [Broken(), counting]
    pieces = [p async for p in assistant._reply("anything", line="Hello.")]
    assert pieces == ["Hello."] and counting.turns == 1


async def test_list_then_yes_then_next_then_drop(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        assert await skill.run(ctx, ("ok", "list")) == "Nothing is waiting for your OK."
        skill.oks.ask("send", "2 buyer reply drafts", "mail")
        skill.oks.ask("money", "buy Upwork Connects", "connects")
        assert await skill.run(ctx, ("ok", "list")) == (
            "Two things are waiting for your OK. First, send 2 buyer reply drafts. "
            "Say yes, send it, not now, or drop it.")
        assert await skill.run(ctx, ("ok", "yes")) == (
            "Approved. Sending isn't built yet, so the drafts are waiting in your mail drafts. "
            "Next, buy Upwork Connects, which you do by hand. "
            "Say yes, do it, not now, or drop it.")
        assert [i.status for i in skill.oks.items if i.ref == "mail"] == ["dropped"]  # nothing finishes it later
        assert await skill.run(ctx, ("ok", "yes")) == "That one's yours to do by hand, so I've taken it off the list."
        assert skill.oks.waiting() == [] and (tmp_path / "autopilot" / "oks.json").exists()
        assert await skill.run(ctx, ("ok", "drop")) == "That one isn't waiting any more."
    finally:
        await skill.close()


async def test_not_now_snoozes_and_the_checker_reminds_once(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("upload", "a finished Short", "short")
        await skill.remind()
        assert ctx.notifier.sent[-1][0] == "One thing is waiting for your OK."
        await skill.remind()
        assert len(ctx.notifier.sent) == 1
        await skill.run(ctx, ("ok", "list"))
        assert await skill.run(ctx, ("ok", "later")) == (
            "OK, not now. It stays on the list, and I won't remind you until something new comes in.")
    finally:
        await skill.close()


async def test_jobs_use_the_skills_queue_while_it_runs(tmp_path, monkeypatch):
    from arvex.autopilot import jobs as autopilot_jobs

    skill, _ = make_skill(tmp_path, monkeypatch)
    assert autopilot_jobs.QUEUE is skill.oks
    await skill.close()
    assert autopilot_jobs.QUEUE is None


# ---------------------------------------------------------------- daily plan (#977)


@pytest.mark.parametrize("text, wanted", [
    ("What's today's autopilot plan?", ("plan", "show")),
    ("what's the autopilot's plan for today", ("plan", "show")),
    ("what is the autopilot plan", ("plan", "show")),
    ("which jobs run today?", ("plan", "show")),
    ("Skip the Short today.", ("plan", "skip:short")),
    ("skip the niche scan today", ("plan", "skip:niche_scan")),
    ("skip the Apify check today", ("plan", "skip:apify_check")),
    ("Skip the shop check today.", ("plan", "skip:shop_check")),  # #1077
    ("make two Shorts today", ("plan", "shorts:2")),
    ("make 3 shorts today", ("plan", "shorts:3")),
])
def test_plan_matches(tmp_path, monkeypatch, text, wanted):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == wanted


@pytest.mark.parametrize("text", ["what's the plan", "what's the plan for dinner", "skip this song",
                                  "what's today's plan?", "what's the plan for today", "what's on today",
                                  "what's my plan today", "what's on my calendar today", "today's plan"])
def test_plan_does_not_match(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) is None


async def test_the_plan_is_made_at_seven_and_holds_back_a_skipped_job(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("short", Hourly(), Body()),
                                                         RoutineJob("email_check", Hourly(), Body())])
    try:
        assert await skill.run(ctx, ("plan", "skip:short")) == "OK, no Short today."
        assert not skill.routine.budget_ok("short")  # said before the plan: obeyed at once
        assert skill.routine.budget_ok("email_check")
        await skill.plan_if_due()  # NOW is 10:15 PM, after 7 AM
        assert not skill.routine.budget_ok("short") and skill.routine.budget_ok("email_check")
        assert (tmp_path / "autopilot" / "plans" / "2026-10-27.json").exists()
        said = await skill.run(ctx, ("plan", "show"))
        assert said == "Today: the email check. No Short: you said skip it today."
        assert await skill.run(ctx, ("plan", "shorts:2")) == "Not today: you said skip it today."
    finally:
        await skill.close()


async def test_extra_shorts_start_one_at_a_time(tmp_path, monkeypatch):
    body = Body()
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("short", Daily(dtime(9, 0)), body)])
    try:
        await skill.plan_if_due()
        assert (await skill.run(ctx, ("plan", "shorts:2"))).startswith("OK, 2 extra Shorts today")
        await skill.extra_short()
        await settle(ctx)
        await skill.extra_short()
        await settle(ctx)
        await skill.extra_short()
        await settle(ctx)
        assert body.runs == 2 and skill.plan.shorts == 0
    finally:
        await skill.close()


async def test_many_waiting_oks_mean_no_new_work_today(tmp_path, monkeypatch):
    skill, _ = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("short", Hourly(), Body())])
    try:
        for n in range(6):
            skill.oks.ask("send", f"draft {n}", f"r{n}")
        await skill.plan_if_due()
        assert not skill.routine.budget_ok("short")
    finally:
        await skill.close()


async def test_the_pc_stays_awake_only_while_the_autopilot_is_on(tmp_path, monkeypatch, no_real_sleep_setting):
    from arvex.autopilot.awake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED

    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("gig_check", Hourly(), Body())])
    try:
        assert not skill.awake.held and no_real_sleep_setting == []
        await skill.run(ctx, "on")
        assert skill.awake.held and no_real_sleep_setting == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
        await skill.run(ctx, "off")
        assert not skill.awake.held and no_real_sleep_setting[-1] == ES_CONTINUOUS
    finally:
        await skill.close()
    assert len(no_real_sleep_setting) == 2  # close after off asks for nothing more


async def test_the_setting_keeps_it_awake_from_start_and_close_lets_go(tmp_path, monkeypatch, no_real_sleep_setting):
    skill, ctx = make_skill(tmp_path, monkeypatch, env="1")
    assert skill.awake.held
    await skill.close()
    assert not skill.awake.held


# ---------------------------------------------------------------- day summary (#980)


@pytest.mark.parametrize("text", ["What did the autopilot do today?", "what has the autopilot done today",
                                  "autopilot summary", "ARVEX, autopilot day summary", "today's autopilot summary"])
def test_day_summary_matches(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) == "day"


@pytest.mark.parametrize("text", ["what did the autopilot do yesterday", "summary of the news",
                                  "what did you do today"])
def test_day_summary_does_not_match(tmp_path, monkeypatch, text):
    skill, _ = make_skill(tmp_path, monkeypatch)
    assert skill.match(text) is None


@pytest.mark.parametrize("text", ["what did the autopilot do today", "autopilot summary"])
def test_day_summary_phrases_are_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


async def test_day_summary_reads_todays_runs(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("email_check", Hourly(), Body())])
    assert await skill.run(ctx, "day") == "Today the autopilot hasn't run any jobs."
    skill.routine.log_path.parent.mkdir(parents=True, exist_ok=True)
    skill.routine.log_path.write_text(
        '{"time": "2026-10-27T08:00:00", "job": "email_check", "result": "1 reply draft"}\n'
        '{"time": "2026-10-27T09:00:00", "job": "email_check", "result": "2 reply drafts"}\n'
        '{"time": "2026-10-26T09:00:00", "job": "sales_check", "result": "no new sales"}\n', encoding="utf-8")
    assert await skill.run(ctx, "day") == (
        "Today the autopilot ran 2 jobs: the email check twice, 2 reply drafts.")


async def test_no_nudges_in_quiet_hours_and_an_answer_stops_them(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("upload", "a finished Short", "short")
        ctx.notifier.quiet_now = lambda: True
        await skill.remind()
        assert ctx.notifier.sent == []
        ctx.notifier.quiet_now = lambda: False
        await skill.remind()
        assert len(ctx.notifier.sent) == 1
        await skill.run(ctx, ("ok", "list"))  # he heard it
        skill.oks.last_reminder = None
        await skill.remind()
        assert len(ctx.notifier.sent) == 1
    finally:
        await skill.close()


@pytest.mark.parametrize("busy", ["meeting", "paused"])
async def test_no_nudges_in_a_meeting_or_a_pause_and_again_afterwards(tmp_path, monkeypatch, busy):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("upload", "a finished Short", "short")
        if busy == "meeting":
            ctx.assistant.notes_running = lambda: True
        else:
            ctx.assistant.pause.pause()
        await skill.remind()
        assert ctx.notifier.sent == []
        ctx.assistant.notes_running = lambda: False
        ctx.assistant.pause.resume()
        await skill.remind()  # not saved up, but the next tick nudges as normal
        assert len(ctx.notifier.sent) == 1
    finally:
        await skill.close()


async def test_items_still_expire_during_a_meeting(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("upload", "a finished Short", "short")
        skill.oks.clock = lambda: datetime(2026, 11, 4, 22, 15)  # 8 days later
        ctx.assistant.notes_running = lambda: True
        await skill.remind()
        assert ctx.notifier.sent == []
        assert [i.status for i in skill.oks.items] == ["expired"]
    finally:
        await skill.close()


async def test_an_approved_buyer_draft_leaves_the_queue_and_never_expires(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    try:
        skill.oks.ask("send", "2 buyer reply drafts", "buyer-drafts:1")
        await skill.run(ctx, ("ok", "list"))
        assert (await skill.run(ctx, ("ok", "yes"))).startswith("Approved. Sending isn't built yet")
        assert [i.status for i in skill.oks.items] == ["dropped"]
        skill.oks.clock = lambda: datetime(2026, 11, 4, 22, 15)
        assert skill.oks.expire() == []
        assert await skill.run(ctx, ("ok", "list")) == "Nothing is waiting for your OK."
    finally:
        await skill.close()


async def test_the_plan_names_only_jobs_that_run_today(tmp_path, monkeypatch):
    jobs = [RoutineJob("email_check", Hourly(), Body()),
            RoutineJob("short", Weekly((0, 2, 4), dtime(9, 0)), Body())]  # Mon, Wed, Fri
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)  # NOW is a Tuesday
    try:
        await skill.plan_if_due()
        assert await skill.run(ctx, ("plan", "show")) == "Today: the email check."
    finally:
        await skill.close()


async def test_extra_shorts_are_refused_once_oks_pile_up_after_the_plan(tmp_path, monkeypatch):
    body = Body()
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=[RoutineJob("short", Daily(dtime(9, 0)), body)])
    try:
        await skill.plan_if_due()  # made with nothing waiting
        for n in range(6):
            skill.oks.ask("send", f"draft {n}", f"r{n}")
        assert await skill.run(ctx, ("plan", "shorts:2")) == "Not today: 6 things wait for your OK."
        skill.plan.shorts = 2  # even if asked earlier, none start while 6 wait
        await skill.extra_short()
        await settle(ctx)
        assert body.runs == 0
    finally:
        await skill.close()


async def test_a_hung_note_is_given_up_and_the_loop_goes_on(tmp_path, monkeypatch, caplog):
    """G#410: a stuck push or voice call never blocks the checker loop."""
    from arvex.skills import autopilot as autopilot_skill

    class Hung(FakeNotifier):
        async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
            await asyncio.sleep(60)

    monkeypatch.setattr(autopilot_skill, "NOTIFY_TIMEOUT", 0.05)
    skill, ctx = make_skill(tmp_path, monkeypatch)
    ctx.notifier = Hung()
    try:
        skill.oks.ask("upload", "a finished Short", "short")
        await asyncio.wait_for(skill.remind(), 2.0)
        assert "given up" in caplog.text
        assert skill.oks.last_reminder is not None  # counted as sent, so the next nudge waits 5 minutes
    finally:
        await skill.close()


async def test_a_skip_said_before_the_plan_survives_a_restart(tmp_path, monkeypatch):
    """G#413: "skip the Short today" at 6 AM, then ARVEX restarts: the Short still doesn't run, and the 7 AM plan
    still holds it back."""
    early = datetime(2026, 10, 27, 6, 0)
    jobs = [RoutineJob("short", Hourly(), Body()), RoutineJob("email_check", Hourly(), Body())]
    skill, ctx = make_skill(tmp_path, monkeypatch, jobs=jobs)
    skill.clock = lambda: early
    try:
        await skill.run(ctx, ("plan", "skip:email_check"))
        await skill.run(ctx, ("plan", "shorts:1"))
    finally:
        await skill.close()
    assert (tmp_path / "autopilot" / "plans" / "2026-10-27.asked.json").exists()

    again, _ = make_skill(tmp_path, monkeypatch, jobs=jobs)  # setup reads today's (27 Oct) file
    again.clock = lambda: early
    try:
        assert not again.routine.budget_ok("email_check")
        assert again.routine.budget_ok("short")
        again.clock = lambda: datetime(2026, 10, 27, 7, 5)
        await again.plan_if_due()
        assert not again.plan.allows("email_check") and again.plan.skip["email_check"] == "you said skip it today"
        assert again.plan.shorts == 1
    finally:
        await again.close()


def test_a_broken_or_old_asked_file_reads_as_nothing_said(tmp_path):
    from datetime import date

    from arvex.autopilot.planner import asked_path, load_asked, save_asked

    day = date(2026, 10, 27)
    save_asked(tmp_path, day, {"short": "you said skip it today"}, 1)
    assert load_asked(tmp_path, day) == ({"short": "you said skip it today"}, 1)
    assert load_asked(tmp_path, date(2026, 10, 28)) == ({}, 0)
    asked_path(tmp_path, day).write_text("{not json", encoding="utf-8")
    assert load_asked(tmp_path, day) == ({}, 0)


async def test_turning_the_autopilot_off_and_on_by_voice_is_recorded_for_the_starter(tmp_path, monkeypatch):
    from arvex import lifeline

    marks = []
    monkeypatch.setattr(lifeline, "mark_autopilot_off", marks.append)
    skill, _ = make_skill(tmp_path, monkeypatch)
    try:
        await skill.start()
        skill.stop()
        assert marks == [False, True]
    finally:
        await skill.close()
