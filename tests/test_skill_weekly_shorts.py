"""The weekly free Shorts batch (#1113): the plan, template choice, the checks on each script, partial failures,
the Saturday guard, slots and the two voice commands.

A fake Claude, a fake voiceover, a fake editor, a fake clock and tmp_path. No network, ffmpeg, mic or API key."""

import asyncio
import json
import re
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.jobs import BYTE_HAS_TWO, Adapters
from arvex.autopilot.oks import OkQueue
from arvex.autopilot.routine import ALREADY_RUNNING, STARTED
from arvex.skills import SkillContext, discover
from arvex.skills import weekly_shorts as ws
from arvex.skills.character_channel import CharacterChannelSkill
from arvex.skills.shorts import ShortsSkill
from arvex.skills.weekly_shorts import WeeklyShortsSkill
from arvex.skills.youtube_upload import YoutubeUploadSkill
from arvex.youtube import channels, styles, week
from arvex.youtube.edit import EditError
from arvex.youtube.upload import LEAD_TIME, UPLOADED, upload_for
from tests.test_skill_shorts import options_for, words
from tests.test_youtube_upload_slots import channel_short

MEL = ZoneInfo("Australia/Melbourne")
MONDAY = datetime(2026, 11, 2, 7, 5)  # the week of 2 Nov, just after the 7 AM slot
JOKE = "Why was the router calm? It never lost its connection."


def library(tmp_path, *blocks):
    path = tmp_path / "style-library.md"
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def template_block(n, channels_line=None):
    extra = f"- **Channels:** {channels_line}\n" if channels_line else ""
    return f"## T{n}. Template {n}\n\n- **Hook:** a hook\n- **Edit:** shots of about 2s\n{extra}\n"


def script_reply(source, joke=JOKE, hook="One setting stops most hacks", line=JOKE):
    """A good reply: the joke is a line of point. `joke` is the key the model reports, `line` the line itself."""
    point = [words(28, "t") + ".", line, words(28, "u") + "."]
    return json.dumps({"hook": hook, "point": point, "end_line": words(20, "e") + ".",
                       "shots": ["shot"] * 5, "facts": [{"claim": "The tip", "url": source}],
                       "joke": joke, "options": options_for(hook), "question": "Which setting did you turn on?"})


class Planner:
    """The planning call: six topics, two for each channel, unless it is told to fail."""

    def __init__(self, error=None, entries=None):
        self.error, self.calls = error, []
        self.entries = entries if entries is not None else [
            {"channel": c, "topic": f"{c} topic {k}", "tip": f"Do the {c} thing {k}",
             "source": f"https://example.com/{c}-{k}"} for c in ("nova", "byte", "revo") for k in (1, 2)]

    async def __call__(self, system, prompt):
        self.calls.append((system, prompt))
        if self.error:
            raise self.error
        return json.dumps({"shorts": self.entries})


class ScriptDraft:
    """The script call. A topic in `no_joke` always comes back without a joke line."""

    def __init__(self, no_joke=(), unreachable=()):
        self.no_joke, self.unreachable, self.prompts = set(no_joke), set(unreachable), []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        topic = re.search(r"Topic: (.+)", prompt).group(1)
        if topic in self.unreachable:
            raise ConnectionError("down")
        source = re.search(r"Source: (\S+?)\.\n", prompt).group(1)
        return script_reply(source, joke="" if topic in self.no_joke else JOKE)


class Shorts(ShortsSkill):
    """The real script writer with a fake voiceover."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.voiced = []

    async def voice_latest(self, ctx, folder=None):
        self.voiced.append(folder)
        (folder / "voice.wav").write_bytes(b"wav")


class Visuals:
    name = "youtube_visuals"

    def __init__(self, fail=(), clock=None, took=0):
        self.fail, self.built, self.clock, self.took = set(fail), [], clock, took

    async def build_short(self, folder):
        script = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
        if script["topic"] in self.fail:
            raise EditError("no")
        (folder.path / "short.mp4").write_bytes(b"mp4")
        self.built.append(script["topic"])
        if self.clock:
            self.clock.now += self.took


class Notifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=None, budget=None):
        self.sent.append((text, budget))


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Office:
    def __init__(self, tmp_path, monkeypatch, planner=None, drafts=None, visuals=None, lib=None, on="1",
                 clock=None):
        monkeypatch.setenv("ARVEX_WEEKLY_SHORTS", on)
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.root = tmp_path / "yt"
        self.queue = OkQueue(tmp_path / "oks.json")
        monkeypatch.setattr(autopilot_jobs, "QUEUE", self.queue)
        self.time = clock or Clock()
        self.now = {"at": MONDAY}
        self.planner = planner or Planner()
        self.drafts = drafts or ScriptDraft()
        self.shorts = Shorts(root=self.root, draft=self.drafts, clock=lambda: self.now["at"],
                             library=lib or library(tmp_path, template_block(1), template_block(2), template_block(3)))
        self.visuals = visuals or Visuals()
        self.notifier = Notifier()
        self.runs = []
        self.running = None
        self.autopilot = SimpleNamespace(name="autopilot", routine=SimpleNamespace(
            run_now=self._run_now, running=lambda: self.running), outcome_line=lambda key, o: f"outcome {o}")
        self.outcome = STARTED
        self.skill = WeeklyShortsSkill(root=self.root, draft=self.planner, clock=lambda: self.now["at"],
                                       monotonic=self.time, library=self.shorts.library)
        self.ctx = SkillContext(notifier=self.notifier)
        self.ctx.assistant = SimpleNamespace(skills=[self.shorts, self.visuals, self.autopilot, self.skill])
        self.skill.setup(self.ctx)
        self.shorts.setup(self.ctx)

    async def _run_now(self, key):
        self.runs.append(key)
        return self.outcome

    def batch(self):
        return asyncio.run(self.skill.make_batch(self.ctx))

    def say(self, text):
        request = self.skill.match(text)
        assert request is not None, text
        return asyncio.run(self.skill.run(self.ctx, request))

    @property
    def plan(self):
        return week.load(self.skill.shorts_root, date(2026, 11, 2))

    def folders(self):
        root = self.skill.shorts_root
        return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


@pytest.fixture
def office(tmp_path, monkeypatch):
    return Office(tmp_path, monkeypatch)


# ---------------------------------------------------------------- the week's plan

def test_a_full_batch_makes_two_shorts_for_each_channel(office):
    result = office.batch()
    assert result.line() == "6 of 6 Shorts made, each waiting for your OK."
    plan = office.plan
    assert [(i.channel, i.status) for i in plan.items] == [(c, "made") for c in
                                                           ("nova", "byte", "revo", "nova", "byte", "revo")]
    assert len(office.folders()) == 6
    assert len(office.queue.items) == 6 and {i.kind for i in office.queue.items} == {"upload"}
    for item in plan.items:
        folder = office.skill.shorts_root / item.folder
        script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        assert script["channel"] == item.channel and script["joke"] == JOKE
        assert manifest["joke"] == JOKE and manifest["tip"]["sources"] == [item.source]
        assert manifest["post"] == {"date": item.post_date, "slot": item.slot}
        assert (folder / "short.mp4").is_file() and (folder / "voice.wav").is_file()


def test_posting_days_are_tuesday_and_friday_and_revo_is_a_then_b(office):
    office.batch()
    by_channel = {}
    for i in office.plan.items:
        by_channel.setdefault(i.channel, []).append((i.post_date, i.slot))
    assert by_channel["nova"] == [("2026-11-03", None), ("2026-11-06", None)]
    assert by_channel["byte"] == by_channel["nova"]
    assert by_channel["revo"] == [("2026-11-03", "A"), ("2026-11-06", "B")]
    assert date(2026, 11, 3).weekday() == week.TUESDAY and date(2026, 11, 6).weekday() == week.FRIDAY


def test_running_it_again_makes_nothing_new_and_says_so(office):
    office.batch()
    calls = (len(office.planner.calls), len(office.drafts.prompts))
    again = office.batch()
    assert again.line() == "This week's 6 Shorts are already made."
    assert (len(office.planner.calls), len(office.drafts.prompts)) == calls
    assert len(office.folders()) == 6 and len(office.queue.items) == 6


def test_one_summary_push_with_every_preview_link(office, monkeypatch):
    monkeypatch.setenv("ARVEX_PHONE_HOST", "arvex.example.ts.net")
    office.batch()
    assert len(office.notifier.sent) == 1
    text, budget = office.notifier.sent[0]
    assert text.startswith("6 Shorts ready. Nova 2, Byte 2, Revo 2.") and budget == "shorts"
    assert text.count("https://arvex.example.ts.net/#short=") == 6
    from arvex.youtube import preview
    assert all(preview.claim_push(office.skill.shorts_root, f.name) is False for f in office.folders())


def test_claude_is_asked_once_to_plan_and_once_per_short(office):
    office.batch()
    assert len(office.planner.calls) == 1 and len(office.drafts.prompts) == 6
    system, prompt = office.planner.calls[0]
    assert "Never promise money" in system and "1. nova" in prompt and "6. revo" in prompt


# ---------------------------------------------------------------- templates

def test_templates_named_for_a_channel_rotate_by_week():
    nova = channels.by_id("nova")
    lib = styles.parse(template_block(4, "nova, byte") + template_block(5, "nova") + template_block(6, "byte"))
    week1, week2 = date(2026, 11, 2), date(2026, 11, 9)
    first, second = week.pick_templates(nova, lib, week1), week.pick_templates(nova, lib, week2)
    assert sorted(first) == ["T4", "T5"] and sorted(second) == ["T4", "T5"] and first != second
    assert week.pick_templates(channels.by_id("byte"), lib, week1) != ("T4", "T4")


def test_a_channel_no_template_names_keeps_its_default():
    lib = styles.parse(template_block(1) + template_block(2))
    assert [week.pick_templates(c, lib, date(2026, 11, 2)) for c in channels.CHANNELS] == [
        ("T2", "T2"), ("T3", "T3"), ("T1", "T1")]
    assert week.pick_templates(channels.by_id("nova"), [], date(2026, 11, 2)) == ("T2", "T2")


def test_a_missing_template_or_library_never_fails_the_batch(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, lib=tmp_path / "nothing.md")
    assert office.batch().line() == "6 of 6 Shorts made, each waiting for your OK."
    # a template the library names for the channel but doesn't have: the Short is written without one
    lib = library(tmp_path, template_block(7, "nova"))
    other = Office(tmp_path / "other", monkeypatch, lib=lib)
    plan = week.new_plan(date(2026, 11, 2), styles.parse(template_block(7, "nova")))
    assert {i.template for i in plan.items if i.channel == "nova"} == {"T7"}
    assert other.batch().made == 6
    assert "Style guide T7" in " ".join(other.drafts.prompts)


# ---------------------------------------------------------------- the checks and the failures

def test_a_script_with_no_joke_gets_one_retry_then_is_skipped_and_named(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, drafts=ScriptDraft(no_joke={"nova topic 1"}))
    result = office.batch()
    assert result.line() == "5 of 6 Shorts made, Nova's first failed at the rules check."
    first = office.plan.items[0]
    assert (first.status, first.reason) == ("skipped", "rules")
    assert sum("nova topic 1" in p for p in office.drafts.prompts) == 2  # one try and one retry
    assert len(office.folders()) == 5 and len(office.queue.items) == 5  # the bad draft is not left to review


def test_the_tips_source_must_be_in_the_scripts_facts(tmp_path, monkeypatch):
    class WrongLink(ScriptDraft):
        async def __call__(self, prompt):
            return script_reply("https://example.com/other")

    office = Office(tmp_path, monkeypatch, drafts=WrongLink())
    result = office.batch()
    assert result.made == 0 and len(result.failed) == 6 and office.folders() == []


def test_a_money_promise_fails_the_rules_check(tmp_path, monkeypatch):
    class Promise(ScriptDraft):
        async def __call__(self, prompt):
            source = re.search(r"Source: (\S+?)\.\n", prompt).group(1)
            return script_reply(source, hook="Make $500 a week with this").replace(JOKE, JOKE)

    office = Office(tmp_path, monkeypatch, drafts=Promise())
    assert office.batch().made == 0 and office.folders() == []


def test_a_joke_that_is_not_a_script_line_fails(tmp_path, monkeypatch):
    class Invented(ScriptDraft):
        async def __call__(self, prompt):
            source = re.search(r"Source: (\S+?)\.\n", prompt).group(1)
            return script_reply(source).replace('"joke": "' + JOKE, '"joke": "A different joke entirely')

    assert Office(tmp_path, monkeypatch, drafts=Invented()).batch().made == 0


def test_an_edit_failure_keeps_the_others_and_says_what_is_missing(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, visuals=Visuals(fail={"byte topic 2"}))
    result = office.batch()
    assert result.line() == "5 of 6 Shorts made, Byte's second failed at the edit."
    assert len(office.folders()) == 5
    # asking again finishes only that one
    office.visuals.fail.clear()
    again = office.batch()
    assert again.line() == "6 of 6 Shorts made, each waiting for your OK."
    assert len(office.folders()) == 6 and len(office.queue.items) == 6
    assert len(office.drafts.prompts) == 7 and len(office.planner.calls) == 1  # only the missing one was redone


def test_several_failures_are_all_named(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, drafts=ScriptDraft(unreachable={"nova topic 1"}),
                    visuals=Visuals(fail={"byte topic 2"}))
    assert office.batch().line() == ("4 of 6 Shorts made. Nova's first failed at the script, "
                                     "Byte's second at the edit.")


def test_a_voiceover_failure_is_named_and_kept_small(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch)
    real = office.shorts.voice_latest

    async def broken(ctx, folder=None):
        if "revo-topic-1" in folder.name:
            from arvex.youtube.voiceover import VoiceoverFailed
            raise VoiceoverFailed("no voice")
        return await real(ctx, folder)

    office.shorts.voice_latest = broken
    assert office.batch().line() == "5 of 6 Shorts made, Revo's first failed at the voice."


def test_a_missing_video_tool_is_said_plainly(tmp_path, monkeypatch):
    from arvex.youtube.ffmpeg import FfmpegError

    class NoFfmpeg(Visuals):
        async def build_short(self, folder):
            raise FfmpegError("ffmpeg isn't installed (pip install imageio-ffmpeg)")

    office = Office(tmp_path, monkeypatch, visuals=NoFfmpeg())
    assert office.batch().line() == "The video tool is missing on this PC, so 0 of 6 were made."


def test_no_network_for_the_plan_makes_nothing_and_says_so(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, planner=Planner(error=ConnectionError("down")))
    assert office.batch().line() == "I couldn't reach my writing service, so no Shorts were made this week."
    assert office.folders() == [] and office.queue.items == []


def test_out_of_time_keeps_what_was_made_and_the_rerun_finishes(tmp_path, monkeypatch):
    clock = Clock()
    office = Office(tmp_path, monkeypatch, clock=clock, visuals=Visuals(clock=clock, took=200))
    assert office.batch().line() == "3 of 6 made so far. I'll finish the rest tomorrow morning."
    assert len(office.folders()) == 3
    office.visuals.took = 0
    office.now["at"] = MONDAY + timedelta(days=1)  # Tuesday, same week
    assert office.batch().line() == "6 of 6 Shorts made, each waiting for your OK."


class SlowVisuals(Visuals):
    async def build_short(self, folder):
        await asyncio.sleep(5)


def test_a_short_cut_off_at_the_edit_is_removed_and_the_rerun_makes_it(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HARD_STOP", 1.0)
    office = Office(tmp_path, monkeypatch, visuals=SlowVisuals())
    result = office.batch()
    assert result.out_of_time and result.made == 0 and office.folders() == [] and office.queue.items == []
    assert office.plan.items[0].status == "failed" and office.plan.items[0].reason == "time"
    assert office.plan.items[0].tries == 0  # being cut off isn't a failed try
    assert office.notifier.sent == []


def test_a_draft_cut_off_while_it_is_being_saved_leaves_no_folder(tmp_path, monkeypatch):
    class SlowSave(Shorts):
        def _save_new(self, script, notes):
            time.sleep(0.3)
            return super()._save_new(script, notes)

    monkeypatch.setattr(ws, "HARD_STOP", 0.1)
    office = Office(tmp_path, monkeypatch)
    office.shorts = SlowSave(root=office.root, draft=office.drafts, clock=lambda: office.now["at"],
                             library=office.shorts.library)
    office.ctx.assistant.skills[0] = office.shorts
    office.shorts.setup(office.ctx)
    result = office.batch()
    assert result.out_of_time and office.folders() == []
    assert office.plan.items[0].reason == "time"


def test_a_short_cut_off_while_its_ok_is_queued_stays_made(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch)
    real = autopilot_jobs.ask_ok

    async def slow_ok(*args, **kwargs):
        await real(*args, **kwargs)
        await asyncio.sleep(5)

    monkeypatch.setattr(autopilot_jobs, "ask_ok", slow_ok)
    monkeypatch.setattr(ws, "HARD_STOP", 2.0)
    result = office.batch()
    first = office.plan.items[0]
    assert result.out_of_time and first.status == "made" and (office.skill.shorts_root / first.folder).is_dir()
    assert len(office.queue.items) == 1 and office.queue.items[0].ref.endswith(first.folder)
    assert len(office.notifier.sent) == 1 and "1 Shorts ready" in office.notifier.sent[0][0]


def test_shorts_made_by_a_run_that_could_not_push_are_announced_by_the_next(office):
    office.ctx.notifier = None
    assert office.batch().made == 6 and office.notifier.sent == []
    assert [i.pushed for i in office.plan.items] == [False] * 6
    office.ctx.notifier = office.notifier
    assert office.batch().already is True
    assert len(office.notifier.sent) == 1 and office.notifier.sent[0][0].startswith("6 Shorts ready.")
    assert office.batch().already is True and len(office.notifier.sent) == 1  # and only once


def test_a_failed_push_is_tried_again_by_the_next_run(office):
    class Down(Notifier):
        async def notify(self, text, urgency=None, budget=None):
            raise ConnectionError("down")

    office.ctx.notifier = Down()
    assert office.batch().made == 6
    office.ctx.notifier = office.notifier
    office.batch()
    assert len(office.notifier.sent) == 1


def test_a_short_that_keeps_failing_is_given_up_after_two_runs(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, drafts=ScriptDraft(no_joke=["nova topic 1"]))

    def asked():
        return sum("nova topic 1" in p for p in office.drafts.prompts)

    office.batch()
    assert asked() == 2 and office.plan.items[0].tries == 1
    office.batch()
    assert asked() == 4 and office.plan.items[0].tries == 2
    result = office.batch()
    assert asked() == 4  # no third run for it
    assert [i.topic for i in result.failed] == ["nova topic 1"] and result.made == 5


def test_a_plan_file_with_a_folder_of_dot_never_removes_the_shorts_folder(office):
    office.batch()
    root = office.skill.shorts_root
    kept = sorted(p.name for p in root.iterdir())
    for name in (".", "..", "../yt", "no-such-folder", office.plan.items[0].folder + "/.."):
        item = week.Item("nova", 1, "2026-11-03", None, "T1", folder=name)
        asyncio.run(office.skill._discard(item))
        assert item.folder == "" and sorted(p.name for p in root.iterdir()) == kept


def test_a_broken_plan_file_starts_the_week_again(office):
    path = week.plan_path(office.skill.shorts_root, date(2026, 11, 2))
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert week.load(office.skill.shorts_root, date(2026, 11, 2)).items == []
    assert office.batch().made == 6


def test_the_batch_never_uses_the_storyboard_or_a_paid_video_call(office, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the weekly Shorts opened a network connection")

    monkeypatch.setattr("aiohttp.ClientSession", no_network)

    class Storyboard:
        name = "shorts_storyboard"

        def __getattr__(self, attr):
            raise AssertionError(f"the weekly Shorts called the storyboard ({attr})")

    office.ctx.assistant.skills.append(Storyboard())
    office.batch()
    from arvex.youtube import storyboard
    assert not any((f / storyboard.BOARD).exists() for f in office.folders())
    code = open(ws.__file__, encoding="utf-8").read().split('"""', 2)[2]  # after the docstring
    assert "storyboard" not in code.lower() and "veo" not in code.lower().replace("every", "")


# ---------------------------------------------------------------- off, and the Saturday guard

def test_off_by_default_makes_nothing(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, on="0")
    assert office.skill.on is False
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[office.skill]))
    assert asyncio.run(Adapters(lambda: ctx).weekly_shorts()) == "weekly Shorts are off"
    assert office.say("make this week's shorts") == ws.SAID_OFF
    assert office.planner.calls == [] and office.folders() == []


def test_the_job_runs_the_batch_and_returns_its_line(office):
    ctx = SimpleNamespace(assistant=office.ctx.assistant, notifier=office.notifier)
    assert asyncio.run(Adapters(lambda: ctx).weekly_shorts()) == "6 of 6 Shorts made, each waiting for your OK."


class Character:
    name = "character_channel"
    on = True

    def __init__(self):
        self.made = 0

    async def make_batch(self, ctx):
        self.made += 1
        return SimpleNamespace(line=lambda name: "made")

    profile = SimpleNamespace(name="Byte")


def test_saturday_character_batch_makes_nothing_once_byte_has_its_two(office):
    office.batch()
    character = Character()
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[office.skill, character]))
    saturday = datetime(2026, 11, 7, 9, 5)
    office.now["at"] = saturday
    assert asyncio.run(Adapters(lambda: ctx)._character_short()) == BYTE_HAS_TWO
    assert character.made == 0


def test_saturday_character_batch_runs_when_byte_is_short_or_the_job_is_off(tmp_path, monkeypatch):
    partial = Office(tmp_path / "a", monkeypatch, visuals=Visuals(fail={"byte topic 2"}))
    partial.batch()
    character = Character()
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[partial.skill, character]))
    assert asyncio.run(Adapters(lambda: ctx)._character_short()) == "made"
    off = Office(tmp_path / "b", monkeypatch, on="0")
    off.batch()  # plan files are ignored while it is off
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[off.skill, character]))
    assert asyncio.run(Adapters(lambda: ctx)._character_short()) == "made"


# ---------------------------------------------------------------- voice commands

@pytest.mark.parametrize("text", ["make this week's Shorts", "ARVEX, make the weekly Shorts",
                                  "do this week's Shorts", "start this week's shorts"])
def test_make_commands_match(office, text):
    assert office.skill.match(text) == ("make", "")


@pytest.mark.parametrize("text", ["what Shorts are ready?", "how are this week's Shorts?",
                                  "where are this week's shorts", "did you make this week's Shorts?",
                                  "this week's Shorts status"])
def test_status_commands_match(office, text):
    assert office.skill.match(text) == ("status", "")


@pytest.mark.parametrize("text", [
    "make this week's Byte Shorts", "make this week's character videos", "make a Short about cats",
    "make a Nova Short on free AI tools", "which Shorts are ready?", "how many Shorts are approved?",
    "what's ready to upload?", "how do you make Shorts?", "should I make Shorts this week?",
    "don't make this week's Shorts", "make this week's Shorts later"])
def test_other_requests_are_left_alone(office, text):
    assert office.skill.match(text) is None


def test_no_other_skill_takes_these_commands_and_these_do_not_take_theirs(office):
    others = [ShortsSkill(root=office.root), CharacterChannelSkill(), YoutubeUploadSkill()]
    for text in ("make this week's Shorts", "what Shorts are ready?", "how are this week's Shorts?"):
        assert all(s.match(text) is None for s in others), text
    for text in ("which Shorts are ready?", "make this week's Byte Shorts", "make a Nova Short on tea"):
        assert office.skill.match(text) is None, text
    assert any(c.__name__ == "WeeklyShortsSkill" for c in discover())


def test_make_starts_the_job_and_answers_for_each_state(office):
    assert office.say("make this week's Shorts") == ws.SAID_MAKING and office.runs == ["weekly_shorts"]
    office.outcome = ALREADY_RUNNING
    assert office.say("make this week's Shorts") == ws.SAID_RUNNING
    office.outcome = "budget"
    assert office.say("make this week's Shorts") == "outcome budget"
    office.ctx.assistant.skills.remove(office.autopilot)
    assert office.say("make this week's Shorts") == ws.SAID_CANT_START


def test_make_says_where_a_partial_and_a_full_week_stand_without_claude(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, visuals=Visuals(fail={"byte topic 2"}))
    office.batch()
    assert office.say("make this week's Shorts") == "Five of six are made, sir. Making the other one now."
    office.visuals.fail.clear()
    office.batch()
    claude = len(office.planner.calls) + len(office.drafts.prompts)
    assert office.say("make this week's Shorts") == ws.SAID_FULL
    assert office.say("what Shorts are ready?")
    assert len(office.planner.calls) + len(office.drafts.prompts) == claude  # the commands call nobody


def test_status_before_during_and_after_the_batch(office):
    assert office.say("what Shorts are ready?") == ws.SAID_NONE_YET
    office.batch()
    assert office.say("what Shorts are ready?") == "All six are waiting for your OK, sir."
    office.running = SimpleNamespace(key="weekly_shorts")
    assert office.say("what Shorts are ready?") == "Still making them, sir. six of six done."
    office.running = None
    first_nova = office.skill.shorts_root / office.plan.items[0].folder
    (first_nova / UPLOADED).write_text(json.dumps({"publish_at": "2026-11-03T11:00+11:00"}), encoding="utf-8")
    assert office.say("how are this week's Shorts?") == (
        "Nova: one scheduled for Tuesday at eleven in the morning, one waiting for your OK. "
        "Byte: both waiting for your OK. Revo: both waiting for your OK.")


def test_status_names_a_failed_one_and_how_to_retry(tmp_path, monkeypatch):
    office = Office(tmp_path, monkeypatch, visuals=Visuals(fail={"byte topic 2"}))
    office.batch()
    said = office.say("what Shorts are ready?")
    assert said.endswith("Byte's second failed at the edit. Say make this week's Shorts to try it again.")
    assert "Byte: one waiting for your OK." in said


def test_the_commands_are_listed_for_dilshan():
    text = open("docs/VOICE_COMMANDS.md", encoding="utf-8").read()
    assert "make this week's Shorts" in text and "what Shorts are ready?" in text
    assert "ARVEX_WEEKLY_SHORTS" in open(".env.example", encoding="utf-8").read()


# ---------------------------------------------------------------- the publish day (upload.py)

def planned(root, name, channel, day, letter=None, n=0):
    folder = channel_short(root, name, channel, n)
    week.write_manifest(folder.path, {"post": {"date": day, "slot": letter}})
    return folder


@pytest.fixture
def shorts_root(tmp_path):
    root = tmp_path / "shorts"
    root.mkdir()
    return root


NOW = datetime(2026, 11, 2, 9, 30, tzinfo=MEL)  # Monday, AEDT


def test_revo_takes_slot_a_on_tuesday_and_b_on_friday(shorts_root):
    tuesday = upload_for(planned(shorts_root, "2026-11-02-a", "revo", "2026-11-03", "A", 0), shorts_root, NOW)
    friday = upload_for(planned(shorts_root, "2026-11-02-b", "revo", "2026-11-06", "B", 1), shorts_root, NOW)
    assert (tuesday.publish_at, tuesday.slot) == (datetime(2026, 11, 3, 11, 0, tzinfo=MEL), "A")
    assert (friday.publish_at, friday.slot) == (datetime(2026, 11, 6, 18, 0, tzinfo=MEL), "B")


def test_nova_and_byte_use_their_saved_slot_on_the_planned_day(shorts_root):
    nova = upload_for(planned(shorts_root, "2026-11-02-a", "nova", "2026-11-06", n=0), shorts_root, NOW)
    byte = upload_for(planned(shorts_root, "2026-11-02-b", "byte", "2026-11-03", n=1), shorts_root, NOW)
    assert nova.publish_at == datetime(2026, 11, 6, 11, 0, tzinfo=MEL)
    assert byte.publish_at == datetime(2026, 11, 3, 12, 0, tzinfo=MEL)


def test_a_day_taken_on_the_channel_moves_to_the_next_free_tuesday_or_friday(shorts_root):
    (shorts_root / "uploaded.jsonl").write_text(json.dumps(
        {"channel": "nova", "publish_at": "2026-11-03T11:00+11:00", "slot": None}) + "\n", encoding="utf-8")
    moved = upload_for(planned(shorts_root, "2026-11-02-a", "nova", "2026-11-03"), shorts_root, NOW)
    assert moved.publish_at == datetime(2026, 11, 6, 11, 0, tzinfo=MEL)
    other = upload_for(planned(shorts_root, "2026-11-02-b", "byte", "2026-11-03", n=1), shorts_root, NOW)
    assert other.publish_at.date() == date(2026, 11, 3)  # another channel's Tuesday is free


def test_approved_too_late_moves_to_the_next_free_tuesday_or_friday(shorts_root):
    late = datetime(2026, 11, 3, 10, 30, tzinfo=MEL)  # under the lead time before Tuesday's 11:00 slot
    assert LEAD_TIME > timedelta(minutes=30)
    moved = upload_for(planned(shorts_root, "2026-11-02-a", "nova", "2026-11-03"), shorts_root, late)
    assert moved.publish_at == datetime(2026, 11, 6, 11, 0, tzinfo=MEL)
    after_friday = datetime(2026, 11, 6, 12, 0, tzinfo=MEL)
    again = upload_for(planned(shorts_root, "2026-11-02-b", "nova", "2026-11-03", n=1), shorts_root, after_friday)
    assert again.publish_at == datetime(2026, 11, 10, 11, 0, tzinfo=MEL)  # the next Tuesday


def test_a_short_with_no_plan_keeps_the_old_slot_rules(shorts_root):
    plain = upload_for(channel_short(shorts_root, "2026-11-02-a", "nova", 0), shorts_root, NOW)
    assert plain.publish_at == datetime(2026, 11, 2, 11, 0, tzinfo=MEL)


def test_a_manifest_with_a_bad_day_is_ignored(shorts_root):
    folder = channel_short(shorts_root, "2026-11-02-a", "nova", 0)
    week.write_manifest(folder.path, {"post": {"date": "2026-11-04"}})  # a Wednesday
    assert week.post_of(folder.path) is None
    (folder.path / "manifest.json").write_text("{nope", encoding="utf-8")
    assert week.post_of(folder.path) is None
    assert week.post_of(shorts_root / "missing") is None

