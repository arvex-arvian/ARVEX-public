"""The Flow clip voice commands (#1109): a fake Flow driver, fake ffmpeg, the real job manager and tool policy. No
browser, Flow, credits, microphone or API key."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from arvex.jobs import JobManager
from arvex.pause import ToolPause
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills import shorts_clips as sc
from arvex.skills.shorts_clips import ClipsSkill
from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy
from arvex.youtube import flow, storyboard

from .test_youtube_flow import FakeDriver, FakeFfmpeg
from .test_youtube_storyboard import approve_now, saved_short

NOW = datetime(2026, 11, 2, 10, 0, 0)


class Confirm:
    def __init__(self, answer=True):
        self.answer, self.asked = answer, []

    async def __call__(self, tool, args, tier):
        self.asked.append((tool.describe(args), tier))
        return self.answer


class Notifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, *args, **kwargs):
        self.sent.append(text)


class Setup:
    def __init__(self, tmp_path, answer=True, driver=None, lines=6, approved=True):
        self.driver = driver or FakeDriver()
        self.opened = 0
        self.confirm = Confirm(answer)
        self.notifier = Notifier()
        self.jobs = JobManager()
        self.ffmpeg = FakeFfmpeg()
        brain = SimpleNamespace(policy=ToolPolicy(), confirm=self.confirm, pause=ToolPause())
        self.brain = brain
        self.ctx = SkillContext(assistant=SimpleNamespace(jobs=self.jobs, brain=brain), notifier=self.notifier)
        self.skill = ClipsSkill(root=tmp_path, factory=self._factory, now=lambda: NOW, runner=self.ffmpeg)
        assert self.skill.setup(self.ctx)
        self.folder = saved_short(tmp_path / "shorts", lines=lines)
        if approved:
            assert approve_now(self.folder)

    def _factory(self):
        self.opened += 1
        return self.driver

    async def say(self, text):
        request = self.skill.match(text)
        assert request is not None, text
        return [p async for p in run_skill(self.skill, self.ctx, request)]

    async def finish(self):
        for _ in range(500):
            if not self.jobs.running():
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.02)


@pytest.fixture
def env(tmp_path):
    return Setup(tmp_path)


def test_found_automatically():
    assert any(c.__name__ == "ClipsSkill" for c in discover())


@pytest.mark.parametrize("text,kind", [
    ("Make the clips for the storyboard", "make"), ("make the clips", "make"), ("ARVEX, make the Revo clips", "make"),
    ("Make the Flow clips", "make"), ("start the clips", "make"), ("make the clips for the Revo story board", "make"),
    ("How many Flow credits are left?", "credits"), ("how many credits have I got", "credits"),
    ("how many flo credits are left today", "credits"), ("what does a clip cost", "credits"),
    ("Stop the clips", "stop"), ("stop making the clips", "stop"), ("cancel the clips", "stop"),
    ("How are the clips going?", "progress"), ("are the clips done", "progress"),
])
def test_phrases(tmp_path, text, kind):
    assert Setup(tmp_path).skill.match(text)[0] == kind


@pytest.mark.parametrize("text", [
    "make the visuals", "make a storyboard", "put the Short together", "how do the clips work", "what are Flow credits",
    "how much have I spent on Claude", "stop", "stop recording", "stop the browser", "make a clip about cats",
    "how many credits does Claude use", "storyboard a Revo Short about drifting",
])
def test_phrases_that_are_not_ours(tmp_path, text):
    assert Setup(tmp_path).skill.match(text) is None


def test_making_and_checking_credits_need_dilshans_voice_but_stop_and_progress_do_not(tmp_path):
    skill = Setup(tmp_path).skill
    assert skill.tier_for(("make",)) is Tier.CONFIRM and skill.tier_for(("credits",)) is Tier.CONFIRM
    assert skill.tier_for(("stop",)) is Tier.SAFE and skill.tier_for(("progress",)) is Tier.SAFE


def test_off_with_arvex_flow_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_FLOW", "0")
    assert ClipsSkill(root=tmp_path, factory=lambda: FakeDriver()).setup(SkillContext()) is False


def test_the_daily_setting_is_clamped_to_50(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_FLOW_DAILY_CREDITS", "500")
    assert Setup(tmp_path).skill.cap == 50


# --- the gate before anything opens ----------------------------------------------------------------------------

async def test_an_unapproved_storyboard_never_opens_flow(tmp_path):
    env = Setup(tmp_path, approved=False)
    assert await env.say("make the clips") == [sc.CL_NOT_APPROVED]
    assert env.opened == 0 and env.confirm.asked == []


async def test_a_storyboard_changed_since_the_ok_never_opens_flow(tmp_path):
    env = Setup(tmp_path)
    (env.folder.path / "script.json").write_text("{}", encoding="utf-8")
    assert await env.say("make the clips") == [sc.CL_STALE]
    assert env.opened == 0


async def test_no_storyboard_at_all(tmp_path):
    env = Setup(tmp_path)
    for p in env.folder.path.iterdir():
        p.unlink()
    env.folder.path.rmdir()
    assert await env.say("make the clips") == [sc.SB_NONE] and env.opened == 0


# --- the plan and the spoken go ----------------------------------------------------------------------------------

async def test_the_plan_is_said_and_without_a_go_nothing_is_spent(tmp_path):
    env = Setup(tmp_path, answer=False, lines=5)
    said = await env.say("make the clips for the storyboard")
    assert said[0] == sc.CL_ACK and said[-1] == sc.CL_NOTHING_SPENT
    line, tier = env.confirm.asked[0]
    assert tier is Tier.CONFIRM
    assert "5 clips, about 40 seconds" in line and "10 credits each, 50 in all" in line
    assert "Flow shows 50 now, so about 0 left after" in line and "why cats knock things over" in line
    assert env.driver.calls == [] and flow.read_log(env.folder) == [] and env.jobs.running() == []
    assert not (env.folder.path / "clips").exists() or not list((env.folder.path / "clips").iterdir())


async def test_a_partial_plan_says_how_many_fit(tmp_path):
    env = Setup(tmp_path, answer=False, driver=FakeDriver(balance=30))
    await env.say("make the clips")
    line = env.confirm.asked[0][0]
    assert "only 3 of 6 clips fit today" in line and "Flow shows 30 now, so about 0 left after" in line


async def test_a_go_starts_the_chain_in_the_background_and_one_push_goes_out(tmp_path):
    env = Setup(tmp_path)
    said = await env.say("make the clips")
    assert said == [sc.CL_ACK, sc.CL_STARTED]
    await env.finish()
    assert len(env.driver.calls) == 5 and [r["state"] for r in flow.read_log(env.folder)] == ["ok"] * 5
    assert (env.folder.path / flow.REPORT).is_file()
    assert env.skill.final == sc.CL_DONE.format(n=5, real=50, diff_said="as estimated", after_real=0)
    assert env.skill.active is None and len(env.notifier.sent) == 2  # the plan, then the one report
    assert "clips ready" in env.notifier.sent[1].lower()
    assert "shot-" not in env.notifier.sent[1] and "prompt" not in env.notifier.sent[1].lower()
    assert await env.say("how are the clips going") == [env.skill.final]


async def test_paused_tools_mean_no_credits_spent(tmp_path):
    env = Setup(tmp_path)
    env.brain.pause.paused = True
    said = await env.say("make the clips")
    assert "paused" in said[-1] and env.confirm.asked == [] and env.driver.calls == []


async def test_a_yes_that_arrives_after_the_storyboard_changed_spends_nothing(tmp_path):
    env = Setup(tmp_path)

    async def edit_then_yes(tool, args, tier):
        (env.folder.path / "script.json").write_text("{}", encoding="utf-8")
        return True

    env.brain.confirm = edit_then_yes
    said = await env.say("make the clips")
    assert said[-1].startswith(sc.CL_STALE) and env.driver.calls == [] and env.jobs.running() == []


# --- stops before the first clip ---------------------------------------------------------------------------------

async def test_signed_out_says_so_and_nothing_is_spent(tmp_path):
    env = Setup(tmp_path)

    async def open_signed_out():
        raise flow.FlowSignedOut("sign-in page")

    env.driver.open = open_signed_out
    said = await env.say("make the clips")
    assert said[-1] == sc.CL_SIGNED_OUT + " " + sc.CL_NOTHING_SPENT and env.confirm.asked == []


async def test_a_cost_it_cant_read_stops_before_asking(tmp_path):
    env = Setup(tmp_path)

    async def unread(model):
        raise flow.FlowCostUnread("no cost")

    env.driver.clip_cost = unread
    said = await env.say("make the clips")
    assert said[-1] == sc.CL_COST_UNREAD + " " + sc.CL_NOTHING_SPENT and env.confirm.asked == []


async def test_a_cost_above_the_setting_stops_before_asking(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(cost=20))
    said = await env.say("make the clips")
    assert "costs 20 credits now, not 10" in said[-1] and env.confirm.asked == [] and env.driver.calls == []


async def test_too_few_credits_for_one_clip_makes_nothing(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=7))
    said = await env.say("make the clips")
    assert "7 credits left today and a clip costs 10" in said[-1] and said[-1].endswith(sc.CL_NOTHING_SPENT)
    assert env.confirm.asked == []


async def test_a_browser_that_breaks_is_a_spoken_line_not_a_crash(tmp_path):
    env = Setup(tmp_path)

    async def boom():
        raise RuntimeError("playwright exploded")

    env.driver.open = boom
    said = await env.say("make the clips")
    assert said[-1] == sc.CL_UNREACHABLE + " " + sc.CL_NOTHING_SPENT


async def test_an_unreadable_ledger_makes_nothing_and_opens_nothing(tmp_path):
    env = Setup(tmp_path)
    (env.folder.path / flow.LOG).write_text("garbage", encoding="utf-8")
    assert await env.say("make the clips") == [sc.CL_LOG_UNREADABLE] and env.opened == 0


async def test_a_second_run_with_every_shot_already_in_the_ledger_makes_nothing(tmp_path):
    env = Setup(tmp_path, lines=3)
    await env.say("make the clips")
    await env.finish()
    env.driver.calls.clear()
    assert await env.say("make the clips") == [sc.CL_ALL_DONE] and env.driver.calls == []


async def test_after_a_failed_clip_the_chain_is_not_restarted_on_its_own(tmp_path):
    env = Setup(tmp_path)
    env.driver.errors[2] = flow.FlowClipFailed("x")
    await env.say("make the clips")
    await env.finish()
    assert "Clip 2 didn't come out" in env.skill.final and "1 of 5 clips kept, 20 credits spent" in env.skill.final
    assert await env.say("make the clips") == [sc.CL_CHAIN_BROKEN]
    assert len(env.driver.calls) == 2


# --- stop, progress, credits, kill switch -------------------------------------------------------------------------

async def test_stop_ends_the_chain_after_the_clip_being_made(tmp_path):
    env = Setup(tmp_path)
    gate, entered = asyncio.Event(), asyncio.Event()
    real = env.driver.make_clip

    async def slow(prompt, seconds, start_image, out, timeout):
        entered.set()
        await gate.wait()
        await real(prompt, seconds, start_image, out, timeout)

    env.driver.make_clip = slow
    await env.say("make the clips")
    await entered.wait()
    assert await env.say("stop the clips") == [sc.CL_STOPPING]
    assert await env.say("how are the clips going") == [sc.CL_PROGRESS.format(n=1, total=5, spent=10)]
    gate.set()
    await env.finish()
    assert len(env.driver.calls) == 1 and flow.read_log(env.folder)[0]["state"] == "ok"
    assert env.skill.final.startswith(sc.CL_STOPPED) and "1 of 5 clips kept" in env.skill.final
    assert "Stopped by voice" in (env.folder.path / flow.REPORT).read_text()


async def test_stop_and_progress_with_nothing_running(tmp_path):
    env = Setup(tmp_path)
    assert await env.say("stop the clips") == [sc.CL_NOT_RUNNING]
    assert await env.say("how are the clips going") == [sc.CL_NOT_RUNNING]


async def test_a_second_make_while_running_is_refused(tmp_path):
    env = Setup(tmp_path)
    gate = asyncio.Event()
    real = env.driver.make_clip

    async def slow(*args):
        await gate.wait()
        await real(*args)

    env.driver.make_clip = slow
    await env.say("make the clips")
    assert await env.say("make the clips") == [sc.CL_BUSY.format(n=1, total=5)]
    assert env.opened == 1
    gate.set()
    await env.finish()


async def test_credits_when_idle_opens_flow_and_reads_them(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=30))
    assert await env.say("how many Flow credits are left") == [sc.CL_ACK, sc.CL_CREDITS.format(left=30, cost=10,
                                                                                                clips=3)]
    assert env.driver.calls == []


async def test_credits_while_running_come_from_the_ledger_and_never_touch_the_page(tmp_path):
    env = Setup(tmp_path)
    gate, entered = asyncio.Event(), asyncio.Event()
    real = env.driver.make_clip
    count = {"n": 0}

    async def slow(prompt, seconds, start_image, out, timeout):
        count["n"] += 1
        if count["n"] == 2:
            entered.set()
            await gate.wait()
        await real(prompt, seconds, start_image, out, timeout)

    env.driver.make_clip = slow
    await env.say("make the clips")
    await entered.wait()
    reads = {"n": 0}
    real_read = env.driver.credits_left

    async def counted():
        reads["n"] += 1
        return await real_read()

    env.driver.credits_left = counted
    assert await env.say("how many credits are left") == [sc.CL_CREDITS_RUNNING.format(left=40, n=1)]
    assert reads["n"] == 0
    gate.set()
    await env.finish()


async def test_credits_unreadable_is_said(tmp_path):
    env = Setup(tmp_path)
    env.driver.read_error = flow.FlowPageChanged("x")
    said = await env.say("how many credits are left")
    assert said[-1] == sc.CL_PAGE_CHANGED


async def test_the_kill_switch_cancels_the_job_and_the_started_row_counts_as_spent(tmp_path):
    env = Setup(tmp_path)
    entered = asyncio.Event()

    async def hang(*args):
        entered.set()
        await asyncio.sleep(60)

    env.driver.make_clip = hang
    await env.say("make the clips")
    await entered.wait()
    assert await env.jobs.cancel_all() == 1
    await env.finish()
    rows = flow.read_log(env.folder)
    assert [r["state"] for r in rows] == ["started"] and flow.spent_on(rows, NOW.date().isoformat()) == 10
    assert env.skill.active is None and env.skill.final.startswith(sc.CL_KILLED)
    assert "Stopped at once" in (env.folder.path / flow.REPORT).read_text()
    assert len(env.notifier.sent) == 2  # no clip kept, but credits spent: the report still goes out
    assert "clips stopped" in env.notifier.sent[1] and "Shot 1: failed, 10 (estimate)." in env.notifier.sent[1]


async def test_a_run_that_spent_credits_but_kept_no_clip_still_sends_the_report(tmp_path):
    env = Setup(tmp_path)
    env.driver.errors[1] = flow.FlowPaidDialog("x")
    await env.say("make the clips")
    await env.finish()
    assert env.skill.final.startswith(sc.CL_PAID_DIALOG) and "0 of 5 clips kept, 10 credits spent" in env.skill.final
    assert len(env.notifier.sent) == 2 and "Balance after: unknown." in env.notifier.sent[1]


async def test_close_asks_a_running_chain_to_stop(tmp_path):
    env = Setup(tmp_path)
    gate, entered = asyncio.Event(), asyncio.Event()
    real = env.driver.make_clip

    async def slow(*args):
        entered.set()
        await gate.wait()
        await real(*args)

    env.driver.make_clip = slow
    await env.say("make the clips")
    await entered.wait()
    await env.skill.close()
    gate.set()
    await env.finish()
    assert len(env.driver.calls) == 1 and env.skill.final.startswith(sc.CL_STOPPED)


def test_the_gate_tool_is_never_offered_to_claude(tmp_path):
    assert Setup(tmp_path).skill.tools() == []


# --- two quick requests, a cancel, the voice lock ----------------------------------------------------------------

async def test_two_quick_makes_start_one_chain_and_ask_once(tmp_path):
    env = Setup(tmp_path)
    gate = asyncio.Event()

    async def slow(tool, args, tier):
        await gate.wait()
        return await env.confirm(tool, args, tier)

    env.brain.confirm = slow
    first = asyncio.create_task(env.say("make the clips"))
    await asyncio.sleep(0.05)  # the first is waiting for his answer
    assert await env.say("make the clips") == [sc.CL_SETTING_UP]
    gate.set()
    said = await first
    assert said[-1] == sc.CL_STARTED
    await env.finish()
    assert len(env.confirm.asked) == 1 and env.opened == 1
    assert sorted(r["shot"] for r in flow.read_log(env.folder)) == [1, 2, 3, 4, 5]  # each shot once


async def test_a_cancel_while_waiting_for_the_answer_leaves_nothing_active_or_spent(tmp_path):
    env = Setup(tmp_path)

    async def never(tool, args, tier):
        await asyncio.Event().wait()

    env.brain.confirm = never
    task = asyncio.create_task(env.say("make the clips"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert env.skill.active is None and env.jobs.running() == [] and flow.read_log(env.folder) == []
    env.brain.confirm = env.confirm
    assert (await env.say("make the clips"))[-1] == sc.CL_STARTED  # the guard was released
    await env.finish()


def _locked(tmp_path, speaker):
    env = Setup(tmp_path)
    env.brain.policy = ToolPolicy(voice_lock="actions")
    env.ctx = SkillContext(assistant=env.ctx.assistant, notifier=env.notifier, speaker=speaker)
    return env


async def test_voice_lock_with_an_unknown_voice_spends_nothing(tmp_path):
    from arvex.voiceid import SpeakerResult
    env = _locked(tmp_path, SpeakerResult("unknown", "wake", None, "no_voiceprint"))
    said = await env.say("make the clips")
    assert said[-1] != sc.CL_STARTED and env.jobs.running() == [] and flow.read_log(env.folder) == []


async def test_voice_lock_with_dilshans_voice_starts_the_chain(tmp_path):
    from arvex.voiceid import SpeakerResult
    env = _locked(tmp_path, SpeakerResult("match", "wake", 0.9, "ok"))
    assert (await env.say("make the clips"))[-1] == sc.CL_STARTED
    await env.finish()


# --- credits before and after (#1493), the designer's dialogues ---------------------------------------------------

def _order(env):
    """Records the plan push and the question in the order they happen."""
    events = []
    real_notify, real_confirm = env.notifier.notify, env.brain.confirm

    async def notify(text, *args, **kwargs):
        events.append("push")
        await real_notify(text)

    async def confirm(tool, args, tier):
        events.append("ask")
        return await real_confirm(tool, args, tier)

    env.notifier.notify, env.brain.confirm = notify, confirm
    return events


async def test_dialogue_1_the_plan_is_pushed_then_asked_and_the_end_matches_the_estimate(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=50, cost=8))
    events = _order(env)
    assert await env.say("make the clips") == [sc.CL_ACK, sc.CL_STARTED]
    assert events == ["push", "ask"]
    line = env.confirm.asked[0][0]
    assert line == ("For why cats knock things over: 6 clips, about 48 seconds, at 8 credits each, 48 in all. "
                    "Flow shows 50 now, so about 2 left after")
    assert not any(c in line for c in "×=~()")  # said aloud: words and digits only
    assert env.notifier.sent[0] == ("Byte plan: Why cats knock things over. Balance 50. 6 clips × 8 = 48. "
                                    "After: 2 (estimate). Nothing spent yet; waiting for your go-ahead.")
    await env.finish()
    assert env.skill.final == "All 6 clips are done, sir: 48 credits, as estimated. Flow shows 2 left."
    report = env.notifier.sent[1]
    assert report.startswith("Byte clips ready: Why cats knock things over.")
    assert "Shot 1: 8. Shot 2: 8." in report and "Shot 6: 8." in report and "(estimate)" not in report
    assert "Retries: 0." in report and "Real 48 for 6 of 6 clips; estimate 48. Same as estimated." in report
    assert "Balance after: 2." in report and len(env.notifier.sent) == 2


async def test_dialogue_2_a_no_sends_the_plan_but_spends_nothing_and_sends_no_report(tmp_path):
    env = Setup(tmp_path, answer=False, driver=FakeDriver(balance=50, cost=8))
    said = await env.say("make the clips")
    await env.finish()
    assert said[-1] == sc.CL_NOTHING_SPENT and env.driver.calls == [] and flow.read_log(env.folder) == []
    assert len(env.notifier.sent) == 1 and env.notifier.sent[0].startswith("Byte plan:")


async def test_dialogue_3_a_partial_plan_says_balance_now_and_after(tmp_path):
    env = Setup(tmp_path, answer=False, driver=FakeDriver(balance=20, cost=8))
    await env.say("make the clips")
    assert env.confirm.asked[0][0] == ("For why cats knock things over: only 2 of 6 clips fit today, at 8 credits "
                                       "each, 16 in all. Flow shows 20 now, so about 4 left after")
    assert "2 clips × 8 = 16. After: 4 (estimate)." in env.notifier.sent[0]


async def test_the_plan_shows_flows_real_balance_not_the_daily_cap(tmp_path):
    env = Setup(tmp_path, answer=False, driver=FakeDriver(balance=90, cost=10))
    await env.say("make the clips")
    assert "Flow shows 90 now, so about 40 left after" in env.confirm.asked[0][0]
    assert "Balance 90. 5 clips × 10 = 50. After: 40 (estimate)." in env.notifier.sent[0]


async def test_dialogue_4_a_failed_clip_is_an_estimate_and_the_balance_after_is_unknown(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=50, cost=8))
    env.driver.errors[3] = flow.FlowClipFailed("x")
    await env.say("make the clips")
    await env.finish()
    assert env.skill.final == ("Clip 3 didn't come out, sir, so I've stopped there. I won't retry it. 2 of 6 clips "
                               "kept, 24 credits spent, as estimated. The breakdown's on your phone.")
    report = env.notifier.sent[1]
    assert report.startswith("Byte clips stopped:")
    assert "Shot 1: 8. Shot 2: 8. Shot 3: failed, 8 (estimate)." in report
    assert "Real 24 (part estimate) for 3 of 6 clips; estimate 24. Same as estimated." in report
    assert "Balance after: unknown." in report  # never the balance read before clip 3
    text = (env.folder.path / flow.REPORT).read_text(encoding="utf-8")
    assert "- Estimated: 24 for 3 clips (8 each)" in text and "- Real: 24 (part estimate)" in text
    assert "- Difference: Same as estimated." in text and "- Balance before: 50; after: unknown" in text
    assert "Credits left in Flow at the end: unknown" in text


async def test_dialogue_5_an_unreadable_end_balance_is_said_and_pushed_as_unknown(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=50, cost=8))

    def break_reads(n):
        if n == 6:
            env.driver.read_error = flow.FlowPageChanged("x")

    env.driver.after_clip = break_reads
    await env.say("make the clips")
    await env.finish()
    assert env.skill.final == ("All 6 clips are done, sir: 48 credits, as estimated. "
                               "I couldn't read the balance at the end.")
    report = env.notifier.sent[1]
    assert "Shot 6: 8 (estimate)." in report and "Real 48 (part estimate)" in report
    assert "Balance after: unknown." in report


async def test_dialogue_6_a_clip_that_really_cost_more_shows_the_difference(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=100, cost=8))

    def costs_more(n):
        if n == 1:
            env.driver.balance -= 10  # Flow took 18 for this clip, not 8

    env.driver.after_clip = costs_more
    await env.say("make the clips")
    await env.finish()
    assert env.skill.final == "All 6 clips are done, sir: 58 credits, 10 more than estimated. Flow shows 42 left."
    assert "Shot 1: 18." in env.notifier.sent[1]
    assert "Real 58 for 6 of 6 clips; estimate 48. 10 more than estimated." in env.notifier.sent[1]
    assert "- Difference: 10 more than estimated." in (env.folder.path / flow.REPORT).read_text(encoding="utf-8")


async def test_dialogue_7_the_last_video_answers_from_the_ledger_without_opening_flow(tmp_path):
    env = Setup(tmp_path, driver=FakeDriver(balance=50, cost=8))
    await env.say("make the clips")
    await env.finish()
    opened = env.opened
    assert await env.say("how many credits did the last video use") == [
        "The last video used 48 credits for 6 clips, sir, as estimated."]
    assert env.opened == opened


async def test_the_last_video_with_fewer_credits_than_estimated(tmp_path):
    env = Setup(tmp_path)
    rows = [{"shot": 1, "state": "ok", "cost": 10, "credits_before": 50, "credits_after": 42, "at": "x"}]
    (env.folder.path / flow.LOG).write_text(json.dumps(rows), encoding="utf-8")
    assert await env.say("what did the clips cost") == [
        "The last video used 8 credits for 1 clip, sir, 2 fewer than estimated."]


async def test_the_last_video_with_no_ledger_or_a_broken_one(tmp_path):
    env = Setup(tmp_path)
    assert await env.say("what did the last video cost") == [sc.CL_LAST_NONE]
    (env.folder.path / flow.LOG).write_text("garbage", encoding="utf-8")
    assert await env.say("how many credits did that video take") == [sc.CL_LAST_UNREAD]
    assert env.opened == 0


@pytest.mark.parametrize("text", [
    "how many credits did the last video use", "How many credits did the last clips use?",
    "what did the last video cost", "what did the clips cost", "how many credits did that video take",
])
def test_last_video_phrases(tmp_path, text):
    env = Setup(tmp_path)
    assert env.skill.match(text) == ("last",) and env.skill.tier_for(("last",)) is Tier.SAFE


@pytest.mark.parametrize("text,expected", [
    ("how many credits are left", ("credits",)), ("what does a clip cost", ("credits",)),
    ("what did the last video cost on youtube", None), ("how many views did the last video get", None),
    ("make the clips", ("make",)),
])
def test_phrases_that_are_not_the_last_video(tmp_path, text, expected):
    assert Setup(tmp_path).skill.match(text) == expected


async def test_a_failing_plan_push_still_asks_the_question(tmp_path):
    env = Setup(tmp_path, answer=False)

    async def broken(text, *args, **kwargs):
        raise RuntimeError("no phone")

    env.notifier.notify = broken
    said = await env.say("make the clips")
    assert len(env.confirm.asked) == 1 and said[-1] == sc.CL_NOTHING_SPENT


async def test_a_hanging_plan_push_still_asks_the_question(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "PUSH_TIMEOUT", 0.05)
    env = Setup(tmp_path, answer=False)

    async def hang(text, *args, **kwargs):
        await asyncio.Event().wait()

    env.notifier.notify = hang
    await env.say("make the clips")
    assert len(env.confirm.asked) == 1


async def test_paused_tools_send_no_plan_push(tmp_path):
    env = Setup(tmp_path)
    env.brain.pause.paused = True
    await env.say("make the clips")
    assert env.notifier.sent == []


async def test_pushes_carry_no_prompts_or_paths(tmp_path):
    env = Setup(tmp_path)
    await env.say("make the clips")
    await env.finish()
    board = json.loads((env.folder.path / "storyboard.json").read_text(encoding="utf-8"))
    prompts = [storyboard.prompt_text(s["veo"]) for s in storyboard.shots_of(board)]
    for text in env.notifier.sent:
        assert str(tmp_path) not in text and "flow_log" not in text and "shot-" not in text
        assert not any(p and p in text for p in prompts)


def test_credit_tally_ignores_odd_numbers_and_a_balance_that_went_up():
    rows = [{"shot": 2, "state": "ok", "cost": 10, "credits_before": 30, "credits_after": 50},
            {"shot": 1, "state": "ok", "cost": 10, "credits_before": True, "credits_after": 40}]
    tally = flow.credit_tally(rows)
    assert [(s.shot, s.credits, s.estimate) for s in tally.shots] == [(1, 10, True), (2, 10, True)]
    assert tally.real == tally.estimated == 20 and tally.after == 50
    assert flow.credit_tally([]).after is None and flow.credit_tally([]).real == 0
