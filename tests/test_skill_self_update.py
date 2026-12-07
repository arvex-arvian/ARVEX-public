"""Self-update skill and updater (#1304): fake git answers, fake clock, fake process hand-over. No sleeping."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from arvex import lifeline, update, updater
from arvex.skills import SkillContext
from arvex.skills.self_update import (
    SAID_CANT_START,
    SAID_CONFIRMED,
    SAID_NOT_NOW,
    SAID_UNKNOWN,
    SAID_UP_TO_DATE,
    SelfUpdateSkill,
)
from arvex.update import IdleGate, Refusal, UpdateStatus

NOW = datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.t = 10_000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class Hub:
    def __init__(self):
        self.state, self.notes_active, self.states = "idle", False, []

    async def set_state(self, state, detail=""):
        self.state = state
        self.states.append(state)


class Assistant:
    def __init__(self):
        self.confirmer = type("C", (), {"pending": False})()
        self.running = []
        self.jobs = type("J", (), {"running": lambda s: list(self.running)})()
        self.skills = []
        self.said = []

    async def say(self, line):
        self.said.append(line)
        return True


def status(behind=3, head="aaaaaaaaaaaa", target="bbbbbbbbbbbb", fetched=True):
    return UpdateStatus(head, target, behind, NOW, NOW, fetched)


class World:
    def __init__(self, tmp_path, monkeypatch):
        (tmp_path / ".git").mkdir()
        self.clock = Clock()
        self.hub, self.assistant = Hub(), Assistant()
        self.spawned, self.exits, self.marked = [], [], []
        self.answer = status()
        self.refusal = None
        self.fetches = []
        self.spawn_error = None
        monkeypatch.setattr(lifeline, "mark_update", lambda *a, **k: self.marked.append(True))
        self.cleared = []
        monkeypatch.setattr(lifeline, "clear_update", lambda: self.cleared.append(True))
        monkeypatch.setattr(update, "status", self.fake_status)
        monkeypatch.setattr(update, "precheck", lambda root, target=update.REMOTE_REF: self.refusal)
        monkeypatch.setattr(update, "in_the_way", lambda root, target=update.REMOTE_REF: ["prototypes"])
        self.skill = SelfUpdateSkill(tmp_path, tmp_path / "data", spawn=self.spawn, exit_=lambda: self.exits.append(1),
                                     sleep=self.sleep, gate=IdleGate(self.clock), clock=self.clock)
        self.ctx = SkillContext(settings=None, hub=self.hub, assistant=self.assistant)
        assert self.skill.setup(self.ctx)

    def fake_status(self, root, *, fetch_first, timeout=0, now=None):
        self.fetches.append((fetch_first, timeout))
        return self.answer

    def spawn(self, pid, trigger):
        if self.spawn_error:
            raise self.spawn_error
        self.spawned.append((pid, trigger))

    async def sleep(self, seconds):
        self.clock.advance(seconds)

    async def idle_for(self, seconds, step=30.0):
        """Tick every `step` seconds for `seconds`; returns the last tick's result."""
        done, result = 0.0, ""
        while done < seconds:
            result = await self.skill.tick()
            self.clock.advance(step)
            done += step
        return result


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_AUTO_UPDATE", "1")
    return World(tmp_path, monkeypatch)


# -- the questions

@pytest.mark.parametrize("text", ["Are you up to date?", "ARVEX, are you up to date", "are you up to date yet",
                                  "Arvex how far behind are you?", "is it up to date"])
def test_the_status_question_matches(world, text):
    assert world.skill.match(text) == "status"


@pytest.mark.parametrize("text", ["ARVEX, update yourself", "update yourself please", "Update yourself now"])
def test_the_update_command_matches(world, text):
    assert world.skill.match(text) == "update"


@pytest.mark.parametrize("text", ["update the report", "is the report up to date", "update", "are you up",
                                  "tell me how to update yourself properly", "what is up to date"])
def test_other_requests_go_on_to_claude(world, text):
    assert world.skill.match(text) is None


async def test_up_to_date_and_behind_answers(world):
    world.answer = status(behind=0)
    assert await world.skill.run(world.ctx, "status") == SAID_UP_TO_DATE
    world.answer = status(behind=7)
    assert await world.skill.run(world.ctx, "status") == "7 updates behind."
    world.answer = status(behind=1)
    assert await world.skill.run(world.ctx, "status") == "1 update behind."


async def test_the_spoken_fetch_is_capped_at_three_seconds(world):
    await world.skill.run(world.ctx, "status")
    assert world.fetches[-1] == (True, 3.0)


async def test_when_it_cannot_count_it_says_so_never_up_to_date(world):
    world.answer = status(behind=None, fetched=False)
    assert await world.skill.run(world.ctx, "status") == SAID_UNKNOWN
    world.answer = status(behind=0, fetched=False)  # refs from an old fetch: not a fresh "up to date"
    assert await world.skill.run(world.ctx, "status") == SAID_UNKNOWN


async def test_a_failed_fetch_falls_back_to_a_recent_good_count_but_not_a_stale_one(world):
    world.answer = status(behind=4)
    assert await world.skill.run(world.ctx, "status") == "4 updates behind."
    world.answer = status(behind=0, fetched=False)
    world.clock.advance(600)
    assert await world.skill.run(world.ctx, "status") == "4 updates behind."
    world.clock.advance(3 * 3600)
    assert await world.skill.run(world.ctx, "status") == SAID_UNKNOWN


async def test_a_hung_git_is_cut_off(world, monkeypatch):
    import asyncio

    async def timed_out(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError  # what a stuck fetch looks like to the skill

    monkeypatch.setattr("arvex.skills.self_update.asyncio.wait_for", timed_out)
    assert await world.skill.run(world.ctx, "status") == SAID_UNKNOWN


# -- "update yourself": a spoken confirm, then the same safe path

async def test_update_yourself_asks_first_and_changes_nothing_until_yes(world):
    line = await world.skill.run(world.ctx, "update")
    assert "3 updates behind" in line and line.endswith("Update now?")
    question = world.skill.take_question()
    assert question is not None and world.skill.take_question() is None
    assert world.spawned == [] and world.exits == []
    assert await question.answer(False) == SAID_NOT_NOW
    assert world.spawned == [] and world.exits == []


async def test_a_yes_gives_up_if_arvex_never_goes_quiet(world):
    await world.skill.run(world.ctx, "update")
    question = world.skill.take_question()
    world.hub.state = "speaking"
    assert await question.answer(True) == SAID_CONFIRMED
    await world.skill._handoff_task  # the fake sleep moves the clock, so the minute passes at once
    assert world.spawned == [] and world.exits == []


async def test_a_yes_waits_for_the_reply_to_end_then_hands_over(world):
    await world.skill.run(world.ctx, "update")
    question = world.skill.take_question()
    world.hub.state = "speaking"
    seen = []

    async def sleep(seconds):
        seen.append(seconds)
        if len(seen) == 3:
            world.hub.state = "idle"  # the spoken reply ended

    world.skill.sleep = sleep
    await question.answer(True)
    await world.skill._handoff_task
    assert len(seen) == 3 and len(world.spawned) == 1 and world.exits == [1]


async def test_a_yes_in_a_quiet_moment_spawns_the_updater_marks_the_ending_and_closes(world):
    await world.skill.run(world.ctx, "update")
    question = world.skill.take_question()
    assert await question.answer(True) == SAID_CONFIRMED
    await world.skill._handoff_task
    assert len(world.spawned) == 1 and world.spawned[0][1] == "voice"
    assert world.hub.states == ["sleeping"] and world.marked == [True] and world.exits == [1]


async def test_a_yes_rechecks_the_tree_because_time_has_passed(world):
    await world.skill.run(world.ctx, "update")
    question = world.skill.take_question()
    world.refusal = Refusal.TRACKED_EDITS  # he edited a file while the question was open
    line = await question.answer(True)
    assert line.startswith("I can't update: ") and world.spawned == [] and world.exits == []


@pytest.mark.parametrize("why", list(Refusal))
async def test_every_refusal_is_said_in_plain_words_without_git_text(world, why):
    world.refusal = why
    line = await world.skill.run(world.ctx, "update")
    assert line.startswith("I can't update: ") and line.endswith(".")
    assert "http" not in line and "@" not in line and world.skill.take_question() is None
    assert world.spawned == []


async def test_the_folder_in_the_way_is_named(world):
    world.refusal = Refusal.UNTRACKED_IN_THE_WAY
    assert "(prototypes)" in await world.skill.run(world.ctx, "update")


async def test_update_yourself_is_refused_while_a_job_runs(world):
    world.assistant.running = ["a job"]
    line = await world.skill.run(world.ctx, "update")
    assert line == "I can't update: I'm in the middle of something." and world.skill.take_question() is None


async def test_update_yourself_when_up_to_date_does_not_restart(world):
    world.answer = status(behind=0)
    assert await world.skill.run(world.ctx, "update") == "I'm already up to date."
    assert world.skill.take_question() is None


async def test_a_failed_spawn_says_nothing_changed_and_does_not_close(world):
    world.spawn_error = OSError("no")
    await world.skill.run(world.ctx, "update")
    await world.skill.take_question().answer(True)
    await world.skill._handoff_task
    assert world.exits == [] and world.marked == [] and world.assistant.said == [SAID_CANT_START]


async def test_if_closing_fails_it_can_try_again(world):
    def boom():
        raise RuntimeError("x")

    world.skill.exit = boom
    assert await world.skill._hand_over("auto") is False
    assert world.cleared == [True]  # the quit flag must not stay set for a run that goes on
    world.skill.exit = lambda: world.exits.append(1)
    assert await world.skill._hand_over("auto") is True


def test_tiers_status_is_safe_update_needs_confirm_tier(world):
    from arvex.tools import Tier

    assert world.skill.tier_for("status") is Tier.SAFE and world.skill.tier_for("update") is Tier.CONFIRM


# -- the automatic update

async def test_a_wake_word_during_the_precheck_stops_the_hand_over(world, monkeypatch):
    await world.idle_for(9 * 60)

    def precheck(root, target=update.REMOTE_REF):
        world.hub.state = "listening"  # he spoke while git was being read
        return None

    monkeypatch.setattr(update, "precheck", precheck)
    assert await world.idle_for(2 * 60) == "waiting"
    assert world.spawned == [] and world.exits == []

async def test_it_waits_ten_minutes_of_idle_then_hands_over_once(world):
    result = await world.idle_for(9 * 60)
    assert result == "waiting" and world.spawned == []
    await world.idle_for(2 * 60)
    assert world.spawned == [(world.spawned[0][0], "auto")] and world.exits == [1] and world.marked == [True]
    assert world.hub.states == ["sleeping"]
    await world.idle_for(120)  # already handing over: nothing more
    assert len(world.spawned) == 1


@pytest.mark.parametrize("state", ["listening", "thinking", "speaking", "notes"])
async def test_it_never_updates_while_arvex_is_busy(world, state):
    world.hub.state = state
    await world.idle_for(30 * 60)
    assert world.spawned == [] and world.exits == []


async def test_a_confirm_prompt_a_job_or_notes_hold_it_back(world):
    world.assistant.confirmer.pending = True
    await world.idle_for(15 * 60)
    world.assistant.confirmer.pending = False
    world.assistant.running = ["job"]
    await world.idle_for(15 * 60)
    world.assistant.running = []
    world.hub.notes_active = True
    await world.idle_for(15 * 60)
    assert world.spawned == []


async def test_a_busy_moment_restarts_the_ten_minutes(world):
    await world.idle_for(9 * 60)
    world.hub.state = "listening"
    await world.skill.tick()
    world.hub.state = "idle"
    await world.idle_for(9 * 60)
    assert world.spawned == []
    await world.idle_for(2 * 60)
    assert len(world.spawned) == 1


async def test_a_refusal_changes_nothing_and_is_logged_once(world, caplog):
    world.refusal = Refusal.TRACKED_EDITS
    with caplog.at_level("INFO", logger="arvex.skills.self_update"):
        await world.idle_for(20 * 60)
    assert world.spawned == [] and world.exits == []
    assert len([r for r in caplog.records if "not done" in r.getMessage()]) == 1
    assert all("tracked_edits" in r.getMessage() for r in caplog.records if "not done" in r.getMessage())


async def test_up_to_date_does_nothing(world):
    world.answer = status(behind=0)
    await world.idle_for(20 * 60)
    assert world.spawned == []


async def test_a_failed_attempt_for_the_same_commits_is_not_repeated(world):
    update.write_record(world.skill.data_dir, last={"from": "aaaaaaaaaaaa", "to": "bbbbbbbbbbbb",
                                                    "result": "deps_failed"})
    await world.idle_for(20 * 60)
    assert world.spawned == []
    world.answer = status(target="cccccccccccc")  # main moved on: worth another try
    world.skill._last_fetch = None
    await world.idle_for(12 * 60)
    assert len(world.spawned) == 1


async def test_auto_update_off_still_answers_by_voice(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_AUTO_UPDATE", "0")
    w = World(tmp_path, monkeypatch)
    await w.idle_for(30 * 60)
    assert w.spawned == [] and w.skill._timer is None
    assert await w.skill.run(w.ctx, "status") == "3 updates behind."


async def test_a_failing_updater_start_is_not_retried_every_half_minute(world):
    world.spawn_error = OSError("no")
    await world.idle_for(12 * 60)
    attempts = world.spawned
    world.spawn_error = None
    await world.idle_for(30 * 60)
    assert attempts == [] and world.spawned == []  # held back for an hour
    await world.idle_for(40 * 60)
    assert len(world.spawned) == 1


def test_not_a_git_copy_turns_the_skill_off(tmp_path, monkeypatch):
    skill = SelfUpdateSkill(tmp_path, tmp_path / "data")
    assert skill.setup(SkillContext()) is False


async def test_the_timer_survives_a_failed_look(world, monkeypatch):
    calls = []

    async def tick():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        raise KeyboardInterrupt  # ends the loop for the test

    monkeypatch.setattr(world.skill, "tick", tick)
    with pytest.raises(KeyboardInterrupt):
        await world.skill._loop()
    assert len(calls) == 2


# -- the updater process

def make_run(tmp_path, alive_for=2, apply_result=None, launch_error=None, apply_error=None):
    log = {"alive": alive_for, "events": []}

    def alive(pid):
        log["alive"] -= 1
        return log["alive"] >= 0

    def apply(root, python):
        log["events"].append("apply")
        if apply_error:
            raise apply_error
        return apply_result or update.UpdateResult("updated", "aaaaaaaaaaaa", "bbbbbbbbbbbb")

    def launch(root):
        log["events"].append("launch")
        if launch_error:
            raise launch_error

    ticks = {"t": 0.0}

    def clock():
        return ticks["t"]

    def sleep(s):
        ticks["t"] += s
        log["events"].append(f"sleep{s}")

    def run(trigger="auto"):
        return updater.run(tmp_path, tmp_path / "data", 4242, trigger, alive=alive, sleep=sleep, clock=clock,
                           launch=launch, fetch=lambda r: log["events"].append("fetch") or True, apply=apply)

    return run, log


def test_the_updater_waits_for_the_old_arvex_then_updates_then_restarts(tmp_path):
    run, log = make_run(tmp_path)
    assert run() == 0
    events = log["events"]
    assert events.index("fetch") > events.index(f"sleep{updater.SETTLE}") > events.index(f"sleep{updater.POLL}")
    assert events[-2:] == ["apply", "launch"]


def test_if_the_old_arvex_never_closes_nothing_is_touched(tmp_path):
    run, log = make_run(tmp_path, alive_for=10**9)
    assert run() == 1
    assert "apply" not in log["events"] and "launch" not in log["events"]
    assert not (tmp_path / "data" / update.STATUS_FILE).exists()


def test_a_refused_update_still_starts_arvex_and_is_recorded(tmp_path):
    refused = update.UpdateResult("refused:untracked_in_the_way", "aaaaaaaaaaaa", "bbbbbbbbbbbb")
    run, log = make_run(tmp_path, apply_result=refused)
    assert run("voice") == 0 and log["events"][-1] == "launch"
    last = update.last_attempt(tmp_path / "data")
    assert last["result"] == "refused:untracked_in_the_way" and last["trigger"] == "voice"
    assert update.already_failed(tmp_path / "data", UpdateStatus("aaaaaaaaaaaa", "bbbbbbbbbbbb", 3, None, NOW, True))


def test_a_crash_inside_the_update_still_brings_arvex_back(tmp_path):
    run, log = make_run(tmp_path, apply_error=RuntimeError("secret https://u:tok@host"))
    assert run() == 0 and log["events"][-1] == "launch"
    assert update.last_attempt(tmp_path / "data")["result"] == "merge_failed"


def test_if_arvex_cannot_be_started_it_says_so_in_the_exit_code(tmp_path):
    run, _ = make_run(tmp_path, launch_error=OSError("no"))
    assert run() == 1


def test_every_attempt_goes_in_the_action_log_with_short_shas_and_no_secrets(tmp_path):
    run, _ = make_run(tmp_path)
    run("voice")
    lines = [json.loads(line) for line in (tmp_path / "data" / "actions.jsonl").read_text().splitlines()]
    assert len(lines) == 1
    entry = lines[0]
    assert entry["tool"] == "self_update" and entry["inputs"] == {"trigger": "voice"}
    assert entry["ok"] is True and entry["confirmed"] is True and entry["how"] == "voice"
    assert "aaaaaaaaaaaa" in entry["result"] and "bbbbbbbbbbbb" in entry["result"] and "updated" in entry["result"]


def test_a_refused_attempt_is_logged_as_not_ok(tmp_path):
    run, _ = make_run(tmp_path, apply_result=update.UpdateResult("deps_failed", "aaaaaaaaaaaa", "bbbbbbbbbbbb"))
    run("auto")
    entry = json.loads((tmp_path / "data" / "actions.jsonl").read_text().splitlines()[0])
    assert entry["ok"] is False and entry["confirmed"] is None and "deps_failed" in entry["result"]


def test_wait_for_exit_is_bounded(tmp_path):
    t = {"t": 0.0}
    waited = updater.wait_for_exit(1, alive=lambda p: True, sleep=lambda s: t.__setitem__("t", t["t"] + s),
                                   clock=lambda: t["t"], limit=5)
    assert waited is False and 5 <= t["t"] < 6


def test_the_updater_command_is_fixed_words_and_a_number(tmp_path, monkeypatch):
    import subprocess

    from arvex.skills import self_update

    seen = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, kw=kw))
    self_update.spawn_updater(123, "voice", tmp_path)
    assert seen["cmd"][1:] == ["-m", "arvex.updater", "--wait-pid", "123", "--trigger", "voice"]
    assert seen["kw"]["cwd"] == tmp_path


def test_the_restarted_arvex_reads_the_current_env_file_not_the_old_runs(tmp_path, monkeypatch):
    import os
    import subprocess

    from arvex import config
    from arvex.skills import self_update

    monkeypatch.setattr(config, "_env_before_file", None)
    monkeypatch.delenv("ARVEX_WHISPER_MODEL", raising=False)
    monkeypatch.setenv("ARVEX_CITY", "Colombo")  # set in Windows: still passed on
    env_file = tmp_path / ".env"
    env_file.write_text("ARVEX_WHISPER_MODEL=base.en\n")
    config.load_env_file(env_file)  # what Settings.from_env does when ARVEX starts
    assert os.environ["ARVEX_WHISPER_MODEL"] == "base.en"
    env_file.write_text("ARVEX_WHISPER_MODEL=small.en\n")  # edited while ARVEX runs
    seen = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: seen.update(kw))
    self_update.spawn_updater(123, "auto", tmp_path)
    child = seen["env"]
    assert "ARVEX_WHISPER_MODEL" not in child and child["ARVEX_CITY"] == "Colombo"
    monkeypatch.setattr(os, "environ", child)  # the updater's launch passes this on; ARVEX then reads .env
    config.load_env_file(env_file)
    assert child["ARVEX_WHISPER_MODEL"] == "small.en"


def test_without_an_env_file_read_the_updater_gets_the_live_environment(tmp_path, monkeypatch):
    import subprocess

    from arvex import config
    from arvex.skills import self_update

    monkeypatch.setattr(config, "_env_before_file", None)
    monkeypatch.setenv("ARVEX_CITY", "Kandy")
    seen = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: seen.update(kw))
    self_update.spawn_updater(123, "auto", tmp_path)
    assert seen["env"]["ARVEX_CITY"] == "Kandy"


# -- the new ending

def test_an_update_ending_is_never_a_crash_and_survives_a_later_quit(tmp_path, monkeypatch):
    from arvex.lifeguard import WAIT, Lifeguard

    monkeypatch.setattr(lifeline, "_updating", [])
    monkeypatch.setattr(lifeline, "_exit_file", [tmp_path / "lifeline.json"])
    lifeline.mark_exit(lifeline.RUNNING)
    lifeline.mark_update()
    lifeline.mark_exit(lifeline.QUIT)  # main() ends with QUIT after Ctrl+C
    assert lifeline.last_exit(tmp_path / "lifeline.json", booted=0.0) == lifeline.UPDATE
    guard = Lifeguard()
    assert guard.decide(False, lifeline.UPDATE) == WAIT


def test_a_normal_quit_is_still_a_quit(tmp_path, monkeypatch):
    monkeypatch.setattr(lifeline, "_updating", [])
    monkeypatch.setattr(lifeline, "_exit_file", [tmp_path / "lifeline.json"])
    lifeline.mark_exit(lifeline.QUIT)
    assert lifeline.last_exit(tmp_path / "lifeline.json", booted=0.0) == lifeline.QUIT


def test_the_root_default_is_this_repository():
    assert (Path(__file__).resolve().parents[1] / "arvex" / "updater.py").exists()
