"""The AI character channel (#933): voice commands, the weekly batch, the off switch, missing poses and the final OK.

Fake Claude, fake Edge voice, fake ffmpeg and a fake card drawer: no network, ffmpeg, Pillow, mic or API key.
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import commands
from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.jobs import Adapters, character_per_week
from arvex.autopilot.oks import WAITING
from arvex.autopilot.routine import RoutineJob
from arvex.jobs import JobManager
from arvex.skills import SkillContext, discover
from arvex.skills import character_channel as cc
from arvex.skills.autopilot import AutopilotSkill
from arvex.skills.character_channel import CharacterChannelSkill
from arvex.skills.youtube_stats import YouTubeStatsSkill
from arvex.skills.youtube_visuals import ROOT as SHORTS_ROOT
from arvex.tools import Tier
from arvex.youtube import character as ch
from tests.test_youtube_voiceover import FakeEdge, FakeFfmpeg

NOW = datetime(2026, 11, 7, 9, 5)  # a Saturday, just after the batch slot
GOV = "https://www.cyber.gov.au/protect-yourself/x"


def reply(k: int, **over) -> str:
    point = [" ".join(f"p{k}x{i}w{j}" for j in range(19)) + " today." for i in range(4)]
    data = {"topic": f"Habit {k}", "hook": f"Tip {k} keeps zebra{k} quokka{k} safe?", "point": point,
            "poses": ["shocked", "wave", "point", "think", "thumbs up"],
            "headlines": [f"headline {i}" for i in range(5)],
            "facts": [{"claim": "A claim", "url": GOV}], "title": f"Habit {k} in a minute 🦉",
            "caption": "One habit that keeps you safer.", "question": f"Which habit {k} will you try first?"}
    data.update(over)
    return json.dumps(data)


class Claude:
    """Answers each call with the next reply: text, an exception, or None for a fresh good script."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, system, prompt):
        self.calls.append((system, prompt))
        r = self.replies.pop(0) if self.replies else None
        if isinstance(r, Exception):
            raise r
        return r if r is not None else reply(len(self.calls))


class Runner(FakeFfmpeg):
    """Audio as FakeFfmpeg does it; any video call writes a small file where the output goes."""

    def __init__(self, video_error=None):
        super().__init__()
        self.video_error = video_error

    async def __call__(self, args, timeout):
        if "-loop" in args or "-filter_complex" in args:
            self.calls.append(args)
            if self.video_error:
                raise self.video_error
            with open(args[-1], "wb") as f:
                f.write(b"mp4")
            return
        await super().__call__(args, timeout)


class Edges:
    def __init__(self):
        self.made: list[str] = []
        self.voice = FakeEdge()

    def __call__(self, voice_id):
        self.made.append(voice_id)
        return self.voice


@pytest.fixture(autouse=True)
def fake_cards(monkeypatch):
    drawn = []

    def draw(out, headline, pose_png, counter, chapter, chapters, label):
        drawn.append((pose_png.name, counter, chapter, chapters))
        out.write_bytes(b"png")

    monkeypatch.setattr(ch, "draw_line_card", draw)
    return drawn


@pytest.fixture(autouse=True)
def queue(tmp_path, monkeypatch):
    from arvex.autopilot.oks import OkQueue

    q = OkQueue(tmp_path / "oks.json", clock=lambda: NOW)
    monkeypatch.setattr(autopilot_jobs, "QUEUE", q)
    return q


def poses(folder, names=("wave", "point", "think", "shocked", "thumbs up", "shield up")):
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / ch.pose_file(name)).write_bytes(b"png")
    return folder


def make(tmp_path, monkeypatch, on="1", claude=None, with_poses=True, settings=None, per_week=None, **kw):
    for key in ("ARVEX_CHARACTER_CHANNEL", "ARVEX_CHARACTER_VIDEOS_PER_WEEK", "ARVEX_CHARACTER_POSES",
                "ARVEX_YOUTUBE_VOICE"):
        monkeypatch.delenv(key, raising=False)
    if on is not None:
        monkeypatch.setenv("ARVEX_CHARACTER_CHANNEL", on)
    if per_week is not None:
        monkeypatch.setenv("ARVEX_CHARACTER_VIDEOS_PER_WEEK", per_week)
    folder = poses(tmp_path / "poses") if with_poses else tmp_path / "no-poses"
    edges = Edges()
    skill = CharacterChannelSkill(root=tmp_path / "data" / "earning" / "character", poses=folder,
                                  draft=claude or Claude(), edge=edges, runner=Runner(), clock=lambda: NOW, **kw)
    skill.edges = edges
    ctx = SkillContext(settings=settings or SimpleNamespace(user_name="Dilshan", voice="en-GB-RyanNeural",
                                                            db_path=tmp_path / "arvex.db"),
                       assistant=SimpleNamespace(skills=[skill], jobs=JobManager()))
    assert skill.setup(ctx)
    return skill, ctx


def test_discovered():
    assert CharacterChannelSkill in discover()


# ---------------------------------------------------------------- phrases


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, make this week's character videos.", ("make", "")),
    ("make Byte's videos", ("make", "")),
    ("make the character videos now", ("make", "")),
    ("Change the character's voice.", ("voice_next", "")),
    ("give Byte a different voice", ("voice_next", "")),
    ("next voice for Byte", ("voice_next", "")),
    ("change the character's voice to Natasha", ("voice_to", "natasha")),
    ("Byte's voice to Connor", ("voice_to", "connor")),
    ("use Mitchell for Byte", ("voice_to", "mitchell")),
    ("change the character's voice to my voice", ("voice_to", "my")),
    ("turn the character channel on", ("on", "")),
    ("turn on the character channel", ("on", "")),
    ("character channel off", ("off", "")),
    ("stop the character channel", ("off", "")),
    ("start the character channel", ("on", "")),
    ("Is the character channel on?", ("status", "")),
    ("character channel status", ("status", "")),
    ("How's the character channel doing?", ("numbers", "")),
    ("character channel stats", ("numbers", "")),
    ("What voice does Byte use?", ("voice_is", "")),
    ("change bite's voice", ("voice_next", "")),
    ("which voice is the character using?", ("voice_is", "")),
])
def test_phrases(tmp_path, monkeypatch, text, wanted):
    skill, _ = make(tmp_path, monkeypatch)
    assert skill.match(text) == wanted


@pytest.mark.parametrize("text", [
    "make a Short now", "make this week's videos", "how do you make character videos?", "change voice",
    "try a different voice", "use the Heavy voice", "is the character channel worth it?", "turn on the autopilot",
    "what's a byte?", "how many bytes in a kilobyte",
])
def test_not_for_this_skill(tmp_path, monkeypatch, text):
    skill, _ = make(tmp_path, monkeypatch)
    assert skill.match(text) is None


@pytest.mark.parametrize("text", [
    "change the character's voice", "change the character's voice to Natasha", "give Byte a different voice",
    "change the character's voice to my voice", "change Byte's voice to Dilshan", "use my voice for Byte",
    "switch the owl's voice to your normal voice", "change bite's voice", "give bite a different voice",
])
def test_the_characters_voice_never_changes_arvexs_own_voice(text):
    assert commands.preset_command(text) is None
    assert commands.voice_command(text) is None


def test_arvexs_own_voice_commands_still_work():
    assert commands.preset_command("change voice") == "next"
    assert commands.preset_command("try a different voice") == "next"
    assert commands.voice_command("use my voice") == "clone"


def test_the_ai_tips_channel_stats_never_answer_for_the_character():
    stats = YouTubeStatsSkill()
    for text in ("How's the character channel doing?", "character channel stats", "how's Byte doing?"):
        assert stats.match(text) is None
    assert stats.match("how's the channel doing?") == "status"


def test_turning_it_on_needs_dilshans_voice(tmp_path, monkeypatch):
    skill, _ = make(tmp_path, monkeypatch)
    assert skill.tier_for(("on", "")) == Tier.CONFIRM
    assert skill.tier_for(("off", "")) == Tier.SAFE and skill.tier_for(("make", "")) == Tier.SAFE


# ---------------------------------------------------------------- the switch and the 3-to-5 limit


async def test_off_by_default_and_the_job_makes_nothing(tmp_path, monkeypatch):
    claude = Claude()
    skill, ctx = make(tmp_path, monkeypatch, on=None, claude=claude)
    assert skill.on is False
    assert await Adapters(lambda: ctx).character_short() == "the character channel is off"
    assert await skill.run(ctx, ("make", "")) == cc.SAID_IS_OFF
    assert claude.calls == [] and not skill.root.exists()


async def test_arvex_character_channel_0_is_off(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, on="0")
    assert skill.on is False
    assert await Adapters(lambda: ctx).character_short() == "the character channel is off"


@pytest.mark.parametrize("raw, want", [("", 4), ("3", 3), (" 5 ", 5), ("1", 3), ("0", 3), ("9", 5), ("many", 4)])
def test_videos_a_week_is_3_to_5(raw, want, caplog):
    with caplog.at_level(logging.WARNING):
        assert character_per_week(raw) == want
    assert ("ARVEX_CHARACTER_VIDEOS_PER_WEEK" in caplog.text) == (raw.strip() not in ("", "3", "5"))


async def test_the_setting_sets_the_batch_size(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, per_week="9")
    assert skill.per_week == 5
    result = await skill.make_batch(ctx)
    assert result.made == 5


def test_the_budget_rule_holds_the_batch_while_oks_pile_up():
    from arvex.autopilot.planner import make_plan

    assert not make_plan(NOW.date(), 6).allows("character_short")
    assert make_plan(NOW.date(), 2).allows("character_short")


async def test_a_batch_missed_while_the_pc_was_off_runs_once(tmp_path):
    from arvex.autopilot.routine import JobState, Routine

    runs = []

    async def body():
        runs.append(1)

    manager = JobManager()
    routine = Routine([RoutineJob("character_short", autopilot_jobs.CHARACTER_SCHEDULE, body)],
                      tmp_path / "state.json", clock=lambda: NOW + timedelta(days=15), runner=lambda: manager,
                      on=True)
    routine.state = {"character_short": JobState(last_slot=NOW - timedelta(days=21))}
    for _ in range(3):
        await routine.tick()
        await asyncio.gather(*manager._tasks.values(), return_exceptions=True)
    assert runs == [1]


async def test_voice_on_off_and_status(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch, on=None)
    auto = SimpleNamespace(name="autopilot", routine=SimpleNamespace(on=False, job=lambda k: None, state={}))
    ctx.assistant.skills.append(auto)
    assert await skill.run(ctx, ("status", "")) == cc.SAID_STATUS_OFF
    assert await skill.run(ctx, ("on", "")) == cc.SAID_ON_NO_AUTO and skill.on
    auto.routine.on = True
    assert await skill.run(ctx, ("status", "")) == "Yes, it's on. Byte's next batch starts right away."
    assert await skill.run(ctx, ("off", "")) == cc.SAID_OFF.format(name="Byte")
    assert skill.on is False


# ---------------------------------------------------------------- the batch


async def test_a_batch_makes_four_videos_each_waiting_for_an_ok(tmp_path, monkeypatch, queue, fake_cards):
    def no_network(*args, **kwargs):
        raise AssertionError("the character channel opened a network connection")

    monkeypatch.setattr("aiohttp.ClientSession", no_network)
    skill, ctx = make(tmp_path, monkeypatch)
    result = await skill.make_batch(ctx)
    assert result.line("Byte") == "Byte's videos, 4 made, waiting for your OK."
    folders = sorted(p for p in skill.root.iterdir() if p.is_dir())
    assert len(folders) == 4
    for folder in folders:
        for name in ("script.json", "voice.wav", "words.json", "short.mp4", "pack.md", "post.json",
                     "captions.ass"):
            assert (folder / name).is_file(), (folder.name, name)
        assert len(list((folder / "visuals").glob("line-*-character.mp4"))) == 6
        assert json.loads((folder / "script.json").read_text())["end_line"] == skill.profile.end_line
    items = queue.waiting()
    assert [i.kind for i in items] == ["publish"] * 4
    assert items[0].summary == "Byte's video, Habit 1 in a minute"
    assert {i.ref for i in items} == {f"character:byte/{f.name}" for f in folders}
    assert {c[1] for c in fake_cards} == {"THREATS BLOCKED: 6", "THREATS BLOCKED: 7", "THREATS BLOCKED: 8",
                                          "THREATS BLOCKED: 9"}
    assert skill.state.next == 10 and skill.state.made == 4
    saved = json.loads((skill.root / "state.json").read_text())
    assert saved["next"] == 10 and saved["voice"] == "William"


async def test_the_videos_live_apart_from_the_ai_tips_shorts(tmp_path, monkeypatch):
    skill = CharacterChannelSkill()
    monkeypatch.delenv("ARVEX_CHARACTER_CHANNEL", raising=False)
    assert skill.setup(SkillContext(settings=SimpleNamespace(user_name="Dilshan", voice="en-GB-RyanNeural")))
    assert skill.root == cc.ROOT / "byte"
    assert not skill.root.resolve().is_relative_to(SHORTS_ROOT.parent.resolve())  # data/youtube


async def test_the_voiceover_is_the_characters_edge_voice_never_arvexs_or_the_clone(tmp_path, monkeypatch):
    seen = {}

    async def spy(lines, folder, *, own, edge, timer=None, runner=None):
        seen.update(own=own, edge=edge)
        raise cc.VoiceoverFailed("stop here")

    monkeypatch.setattr(cc, "render_voiceover", spy)
    skill, ctx = make(tmp_path, monkeypatch)
    await skill.make_batch(ctx)
    assert seen["own"] is None
    assert skill.edges.made[0] == "en-AU-WilliamNeural"
    assert all(v.lower() != "en-gb-ryanneural" for v in skill.edges.made)


async def test_a_profile_voice_that_is_arvexs_own_is_never_used(tmp_path, monkeypatch):
    raw = json.loads(ch.PROFILE.read_text(encoding="utf-8"))
    raw["voices"][0]["id"] = "en-GB-RyanNeural"
    path = tmp_path / "p.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    skill, ctx = make(tmp_path, monkeypatch, profile_path=path)
    with pytest.raises(cc.VoiceoverFailed):
        skill.current_voice()
    result = await skill.make_batch(ctx)
    assert result.made == 0 and result.failed == 4 and skill.edges.made == []
    said = await skill.run(ctx, ("voice_next", ""))
    assert said == "Byte now speaks in the Natasha voice. The next videos use it."
    assert await skill.run(ctx, ("voice_to", "william")) == (
        "That's my voice, so Byte can't have it. The choices are Natasha, Mitchell and Connor.")


async def test_a_script_that_breaks_a_rule_is_fixed_once(tmp_path, monkeypatch):
    claude = Claude(reply(1, hook="This hook is much much too long for anyone"), reply(1))
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    result = await skill.make_batch(ctx)
    assert result.made == 3
    assert "Fix only these problems: the hook is 9 words" in claude.calls[1][1]
    assert "That's Byte's safety check" not in claude.calls[1][1]  # Claude never sees or writes the end line


async def test_a_script_that_fails_twice_is_skipped_with_a_log_line(tmp_path, monkeypatch, caplog, queue):
    bad = reply(1, caption="Made with Claude.")
    claude = Claude(bad, bad)
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    with caplog.at_level(logging.INFO):
        result = await skill.make_batch(ctx)
    assert (result.made, result.skipped) == (2, 1)
    assert result.line("Byte") == "Byte's videos, 2 of 3 made. 1 didn't pass the script check."
    assert "the script broke 1 rule(s) after one fix; skipped" in caplog.text
    assert "Claude" not in caplog.text.replace("Character", "")
    assert len(queue.waiting()) == 2


async def test_each_video_saves_its_question_comment_in_script_json_and_the_pack(tmp_path, monkeypatch):
    claude = Claude()
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    assert (await skill.make_batch(ctx)).made == 3
    assert len(claude.calls) == 3  # asked in the same call as the script, never an extra one
    assert "question" in claude.calls[0][0]
    folders = sorted(p for p in skill.root.iterdir() if p.is_dir())
    for k, folder in enumerate(folders, 1):
        question = json.loads((folder / "script.json").read_text())["question"]
        assert question == f"Which habit {k} will you try first?"
        assert f"## Question comment\n{question}\n" in (folder / "pack.md").read_text()


async def test_a_missing_question_goes_to_the_fix_pass(tmp_path, monkeypatch):
    claude = Claude(reply(1, question=""), reply(1))
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    assert (await skill.make_batch(ctx)).made == 3
    assert "Fix only these problems: there is no question for the comments" in claude.calls[1][1]
    assert json.loads((skill.root / "2026-11-07-habit-1" / "script.json").read_text())["question"]


async def test_a_fix_pass_that_drops_the_question_keeps_the_first_good_one(tmp_path, monkeypatch):
    claude = Claude(reply(1, title="x" * 61), reply(1, question=None))
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    assert (await skill.make_batch(ctx)).made == 3
    saved = json.loads((skill.root / "2026-11-07-habit-1" / "script.json").read_text())
    assert saved["question"] == "Which habit 1 will you try first?" and saved["title"] != "x" * 61


@pytest.mark.parametrize("fix", [TimeoutError(), "not json at all"])
async def test_a_question_only_fix_that_fails_keeps_the_video_without_the_question(tmp_path, monkeypatch, fix):
    claude = Claude(reply(1, question=""), fix)
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    result = await skill.make_batch(ctx)
    assert (result.made, result.skipped) == (3, 0)
    assert "question" not in json.loads((skill.root / "2026-11-07-habit-1" / "script.json").read_text())


async def test_a_question_only_fix_takes_only_the_question(tmp_path, monkeypatch):
    claude = Claude(reply(1, question=""), reply(1, caption="A different caption.", question="Will you try it?"))
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    assert (await skill.make_batch(ctx)).made == 3
    saved = json.loads((skill.root / "2026-11-07-habit-1" / "script.json").read_text())
    assert saved["question"] == "Will you try it?" and "different" not in saved["caption"]


async def test_a_question_still_broken_after_the_fix_drops_the_question_not_the_video(tmp_path, monkeypatch,
                                                                                         queue, caplog):
    bad = reply(1, question="Have you seen www.example.com yet?")
    claude = Claude(bad, bad)
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, per_week="3")
    with caplog.at_level(logging.INFO):
        result = await skill.make_batch(ctx)
    assert (result.made, result.skipped) == (3, 0) and len(queue.waiting()) == 3
    folder = skill.root / "2026-11-07-habit-1"
    assert "question" not in json.loads((folder / "script.json").read_text())
    assert f"## Question comment\n{ch.NO_QUESTION}\n" in (folder / "pack.md").read_text()
    assert "no question comment passed the checks" in caplog.text and "example.com" not in caplog.text


async def test_a_repeated_hook_is_a_rule_break(tmp_path, monkeypatch):
    same = reply(1, hook="Your password is too short.")  # from the hand-made scripts (#932)
    skill, ctx = make(tmp_path, monkeypatch, claude=Claude(same, same))
    monkeypatch.setattr(skill, "per_week", 3)
    result = await skill.make_batch(ctx)
    assert result.skipped == 1


async def test_no_writing_service_makes_nothing(tmp_path, monkeypatch, queue):
    skill, ctx = make(tmp_path, monkeypatch, claude=Claude(ConnectionError("down")))
    result = await skill.make_batch(ctx)
    assert result.line("Byte") == "I couldn't reach my writing service, so Byte has no new videos."
    assert queue.waiting() == []


async def test_missing_poses_keep_the_script_and_voice_and_never_crash(tmp_path, monkeypatch, queue, caplog):
    claude = Claude()
    skill, ctx = make(tmp_path, monkeypatch, claude=claude, with_poses=False)
    with caplog.at_level(logging.WARNING):
        result = await skill.make_batch(ctx)
    assert result.line("Byte") == "Byte's poses not found, so I kept the script and voice but made no videos."
    assert "poses not found" in caplog.text
    # the batch stops at the first one: the others would cost a Claude call and a voiceover for nothing
    folders = [p for p in skill.root.iterdir() if p.is_dir()]
    assert len(folders) == 1 and len(claude.calls) == 1
    assert (folders[0] / "script.json").is_file() and (folders[0] / "voice.wav").is_file()
    assert not (folders[0] / "short.mp4").exists() and not (folders[0] / "pack.md").exists()
    assert queue.waiting() == [] and skill.state.next == 6


async def test_poses_missing_after_some_videos_stop_the_rest(tmp_path, monkeypatch, queue):
    skill, ctx = make(tmp_path, monkeypatch)
    original = skill._build

    async def build_then_lose_poses(draft):
        built = await original(draft)
        for png in skill.poses.iterdir():
            png.unlink()
        return built

    skill._build = build_then_lose_poses
    result = await skill.make_batch(ctx)
    assert (result.made, result.no_poses) == (1, True) and len(queue.waiting()) == 1
    assert result.line("Byte") == "Byte's videos, 1 of 4 made. Poses not found for the rest."


async def test_one_missing_pose_file_counts_as_poses_not_found(tmp_path, monkeypatch, queue):
    skill, ctx = make(tmp_path, monkeypatch)
    (skill.poses / "thumbs-up.png").unlink()
    result = await skill.make_batch(ctx)
    assert result.no_poses and result.made == 0 and queue.waiting() == []


async def test_a_failed_edit_keeps_the_script_and_voice(tmp_path, monkeypatch, queue):
    from arvex.youtube.ffmpeg import FfmpegError

    skill, ctx = make(tmp_path, monkeypatch)
    skill._runner = Runner(video_error=FfmpegError("ffmpeg isn't installed"))
    result = await skill.make_batch(ctx)
    assert (result.made, result.failed) == (0, 4) and queue.waiting() == []
    assert result.line("Byte") == "Byte's videos, 0 of 4 made. 4 couldn't be voiced or edited."


async def test_no_new_video_starts_once_time_runs_out(tmp_path, monkeypatch, queue):
    ticks = iter([0.0, 10.0, 100.0, cc.BATCH_SECONDS + 1])
    skill, ctx = make(tmp_path, monkeypatch, monotonic=lambda: next(ticks))
    result = await skill.make_batch(ctx)
    assert result.made == 2 and result.out_of_time
    assert result.line("Byte").startswith("Byte's videos, 2 of 4 made before time ran out.")
    # "make this week's character videos" finishes the other two
    skill.monotonic = lambda: 0.0
    again = await skill.make_batch(ctx)
    assert (again.wanted, again.made) == (2, 2) and len(queue.waiting()) == 4


async def test_a_slow_video_is_cut_short_before_the_routine_fails_the_job(tmp_path, monkeypatch, queue, caplog):
    monkeypatch.setattr(cc, "HARD_STOP", 20.05)
    ticks = iter([0.0, 10.0, 20.0])  # the second video starts 0.05 s before the hard stop
    skill, ctx = make(tmp_path, monkeypatch, monotonic=lambda: next(ticks))
    original = skill._video
    edits = []

    async def slow_second_edit(*args):
        edits.append(1)
        if len(edits) == 2:
            await asyncio.sleep(10)  # a slow ffmpeg, still going at the hard stop
        await original(*args)

    skill._video = slow_second_edit
    with caplog.at_level(logging.WARNING):
        result = await skill.make_batch(ctx)
    assert (result.made, result.out_of_time) == (1, True) and len(queue.waiting()) == 1
    assert result.line("Byte").startswith("Byte's videos, 1 of 4 made before time ran out.")
    assert "time ran out part way" in caplog.text
    assert skill.state.made == 1 and skill.state.next == 7
    assert (skill.root / "state.json").is_file()


def test_the_hard_stop_comes_before_the_routines_timeout():
    from arvex.autopilot.routine import RUN_TIMEOUT

    assert cc.BATCH_SECONDS < cc.HARD_STOP < RUN_TIMEOUT


async def test_a_full_week_makes_nothing_unless_asked_and_a_new_week_resets(tmp_path, monkeypatch, queue):
    claude = Claude()
    skill, ctx = make(tmp_path, monkeypatch, claude=claude)
    skill.state.week, skill.state.made = skill.week_now(), 4
    result = await skill.make_batch(ctx)
    assert (result.wanted, result.already) == (0, True) and claude.calls == [] and queue.waiting() == []
    assert result.line("Byte") == "Byte's videos for this week are already made."
    skill._fresh = True  # "make this week's character videos", said and confirmed
    assert (await skill.make_batch(ctx)).made == 4 and not skill._fresh
    skill.state.week, skill.state.made = "2026-10-31", 3
    assert (await skill.make_batch(ctx)).wanted == 4 and skill.state.week == "2026-11-07"


async def test_turning_it_off_mid_batch_stops_new_videos(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    original = skill._one

    async def one_then_off(draft, seconds):
        outcome = await original(draft, seconds)
        skill.on = False
        return outcome

    skill._one = one_then_off
    result = await skill.make_batch(ctx)
    assert result.made == 1 and result.stopped


# ---------------------------------------------------------------- the character's voice


async def test_change_the_characters_voice_round_robin_and_saved(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    for want in ("Natasha", "Mitchell", "Connor", "William"):
        said = await skill.run(ctx, ("voice_next", ""))
        assert said == f"Byte now speaks in the {want} voice. The next videos use it."
    assert await skill.run(ctx, ("voice_to", "mitchell")) == (
        "Byte now speaks in the Mitchell voice. The next videos use it.")
    assert await skill.run(ctx, ("voice_is", "")) == "Byte speaks in the Mitchell voice."
    again, _ = make(tmp_path, monkeypatch)
    assert again.state.voice == "Mitchell" and again.current_voice().id == "en-NZ-MitchellNeural"


@pytest.mark.parametrize("asked, said", [
    ("ryan", "That's my voice, so Byte can't have it. The choices are William, Natasha, Mitchell and Connor."),
    ("your", "That's my voice, so Byte can't have it. The choices are William, Natasha, Mitchell and Connor."),
    ("my", "Byte never uses your voice. The choices are William, Natasha, Mitchell and Connor."),
    ("dilshan", "Byte never uses your voice. The choices are William, Natasha, Mitchell and Connor."),
    ("bob", "I don't have a Bob voice for Byte. The choices are William, Natasha, Mitchell and Connor."),
])
async def test_refused_voices(tmp_path, monkeypatch, asked, said):
    skill, ctx = make(tmp_path, monkeypatch)
    assert await skill.run(ctx, ("voice_to", asked)) == said
    assert skill.state.voice == "William"


async def test_a_broken_state_file_starts_fresh(tmp_path, monkeypatch, caplog):
    root = tmp_path / "data" / "earning" / "character" / "byte"
    root.mkdir(parents=True)
    (root / "state.json").write_text('{"voice": 3}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        skill, _ = make(tmp_path, monkeypatch)
    assert skill.state.voice == "William" and skill.state.next == 6
    assert "could not be read" in caplog.text


async def test_editing_counter_start_in_the_profile_resets_the_counter(tmp_path, monkeypatch):
    root = tmp_path / "data" / "earning" / "character" / "byte"
    root.mkdir(parents=True)
    (root / "state.json").write_text(json.dumps({"voice": "Connor", "counter_start": 1, "next": 40}),
                                     encoding="utf-8")
    skill, _ = make(tmp_path, monkeypatch)
    assert (skill.state.voice, skill.state.next) == ("Connor", 6)


# ---------------------------------------------------------------- by voice, through the autopilot


def with_autopilot(tmp_path, monkeypatch, skill, ctx, gate=None):
    monkeypatch.delenv("ARVEX_AUTOPILOT", raising=False)
    auto = AutopilotSkill()
    auto.clock = lambda: NOW
    assert auto.setup(ctx)
    adapters = Adapters(lambda: ctx)

    async def run():
        if gate is not None:
            await gate.wait()
        return await adapters.character_short()

    auto.routine = auto.build_routine([RoutineJob("character_short", autopilot_jobs.CHARACTER_SCHEDULE, run)],
                                      tmp_path / "autopilot" / "state.json")
    auto.routine.load()
    autopilot_jobs.QUEUE = auto.oks
    ctx.assistant.skills.insert(0, auto)
    ctx.notifier = SimpleNamespace(sent=[])

    async def notify(text, budget=None):
        ctx.notifier.sent.append(text)

    ctx.notifier.notify = notify
    return auto


async def settle(ctx):
    tasks = list(ctx.assistant.jobs._tasks.values())
    if tasks:
        await asyncio.wait(tasks)


async def test_make_by_voice_starts_the_batch_in_the_background(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    gate = asyncio.Event()
    auto = with_autopilot(tmp_path, monkeypatch, skill, ctx, gate)
    said = await skill.run(ctx, ("make", ""))
    assert said == "Making this week's 4 videos for Byte now. I'll tell you when they're waiting for your OK."
    assert await skill.run(ctx, ("make", "")) == cc.SAID_RUNNING.format(name="Byte")
    gate.set()
    await settle(ctx)
    assert ctx.notifier.sent == ["The character videos: Byte's videos, 4 made, waiting for your OK."]
    assert len(auto.oks.waiting()) == 4
    assert skill.tier_for(("make", "")) == Tier.CONFIRM  # a fresh batch costs more calls: Dilshan confirms
    assert await skill.run(ctx, ("make", "")) == "This week's videos are all made. Starting a fresh batch of 4 now."
    await settle(ctx)
    assert len(auto.oks.waiting()) == 8


async def test_the_scheduled_run_never_remakes_a_week_made_by_hand(tmp_path, monkeypatch):
    # Autopilot off over Saturday 9 AM; Sunday "make this week's character videos"; Monday the autopilot is
    # started and still sees the Saturday slot as due.
    claude = Claude()
    skill, ctx = make(tmp_path, monkeypatch, claude=claude)
    auto = with_autopilot(tmp_path, monkeypatch, skill, ctx)
    await skill.run(ctx, ("make", ""))
    await settle(ctx)
    assert len(auto.oks.waiting()) == 4 and len(claude.calls) == 4
    auto.routine.on = True
    assert await auto.routine.tick() is not None  # the missed slot runs
    await settle(ctx)
    assert len(auto.oks.waiting()) == 4 and len(claude.calls) == 4 and skill.state.made == 4


async def test_a_fresh_batch_that_could_not_start_leaves_no_flag(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    auto = with_autopilot(tmp_path, monkeypatch, skill, ctx)
    skill.state.week, skill.state.made = skill.week_now(), 4
    auto.routine.tools_paused = lambda: True
    assert await skill.run(ctx, ("make", "")) != cc.SAID_NEW_BATCH.format(n=4)
    assert skill._fresh is False


async def test_make_by_voice_finishes_a_part_made_week(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    with_autopilot(tmp_path, monkeypatch, skill, ctx)
    skill.state.week, skill.state.made = skill.week_now(), 3
    assert await skill.run(ctx, ("make", "")) == "Byte has 3 of 4 done this week. Making the other 1 now."
    await settle(ctx)
    assert skill.state.made == 4


async def test_make_by_voice_uses_the_autopilots_hold_lines(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    auto = with_autopilot(tmp_path, monkeypatch, skill, ctx)
    auto.routine.tools_paused = lambda: True
    assert await skill.run(ctx, ("make", "")) == "I can't while tools are paused."


# ---------------------------------------------------------------- the final OK


async def ok_ready(tmp_path, monkeypatch, opened):
    skill, ctx = make(tmp_path, monkeypatch)
    skill.startfile = opened.append
    auto = with_autopilot(tmp_path, monkeypatch, skill, ctx)
    monkeypatch.setattr(skill, "per_week", 3)
    await skill.make_batch(ctx)
    assert auto.oks.waiting()[0].summary.startswith("Byte's video, Habit 1")
    listed = await auto.answer_ok("list")
    assert "First, publish Byte's video, Habit 1 in a minute. Say yes, publish it" in listed
    return skill, ctx, auto


async def test_a_yes_at_the_pc_opens_the_pack_and_finishes_the_item(tmp_path, monkeypatch):
    opened = []
    skill, ctx, auto = await ok_ready(tmp_path, monkeypatch, opened)
    first = auto.oks.waiting()[0]
    ctx.speaker = SimpleNamespace(trigger="hotkey")
    said = await auto.answer_ok("yes", ctx)
    assert said.startswith(cc.SAID_OPENED)
    folder = skill.root / first.ref.split("/", 1)[1]
    assert opened == [str(folder)] and (folder / "pack.md").is_file()
    assert first.status != WAITING and len(auto.oks.waiting()) == 2


async def test_a_yes_from_the_phone_keeps_the_item_and_opens_nothing(tmp_path, monkeypatch):
    opened = []
    _, ctx, auto = await ok_ready(tmp_path, monkeypatch, opened)
    ctx.speaker = SimpleNamespace(trigger="remote")
    assert await auto.answer_ok("yes", ctx) == "Do that at the PC, please."
    assert opened == [] and len(auto.oks.waiting()) == 3


@pytest.mark.parametrize("ref", ["character:byte/../../youtube", "character:nova/2026-11-07-habit-1",
                                 "character:byte/2026-11-07-gone", "character:byte/", "character:"])
async def test_a_bad_or_gone_ref_opens_nothing(tmp_path, monkeypatch, ref):
    skill, ctx = make(tmp_path, monkeypatch)
    opened = []
    skill.startfile = opened.append
    assert await skill.ok_approved(ctx, ref) == (cc.SAID_GONE, True)
    assert opened == []


async def test_a_symlinked_folder_is_never_opened(tmp_path, monkeypatch):
    skill, ctx = make(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "pack.md").write_text("x")
    skill.root.mkdir(parents=True, exist_ok=True)
    try:
        (skill.root / "2026-11-07-link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("no symlinks here")
    opened = []
    skill.startfile = opened.append
    assert await skill.ok_approved(ctx, "character:byte/2026-11-07-link") == (cc.SAID_GONE, True)
    assert opened == []


async def test_no_way_to_open_it_keeps_the_item_waiting(tmp_path, monkeypatch):
    opened = []
    skill, ctx, auto = await ok_ready(tmp_path, monkeypatch, opened)
    skill.startfile = None  # not Windows
    assert (await auto.answer_ok("yes", ctx)).startswith(cc.SAID_CANT_OPEN)
    assert len(auto.oks.waiting()) == 3


def test_the_skill_has_no_upload_or_post_code():
    main = Path(cc.__file__)
    parts = sorted(main.parent.glob("_character_channel_*.py"))
    assert parts  # most of the skill's code lives in these private modules
    for source in [main, *parts]:
        text = source.read_text(encoding="utf-8")
        for word in ("aiohttp", "upload(", "requests", "googleapis", "tiktok.com", "instagram.com"):
            assert word not in text, f"{word!r} in {source.name}"
