"""The storyboard voice commands (#1064): a fake draft, fake stills and tmp_path. No network, browser, Veo, mic or
API key."""

import asyncio
import json
import socket
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path

import pytest

from arvex.skills import SkillContext, discover, run_skill
from arvex.skills.shorts import (
    SAID_DRAFT_FAILED,
    SAID_HAS_STORYBOARD,
    SAID_ONE_MORE,
    SAID_RANKING_FAILED,
    SAID_UNREACHABLE,
    ShortsSkill,
)
from arvex.skills.shorts_storyboard import (
    SB_ACK,
    SB_ACK_CHANNEL,
    SB_ALREADY,
    SB_APPROVED,
    SB_CHANGE_ACK,
    SB_CHANGE_FAILED,
    SB_DRAWING,
    SB_NO_STILLS,
    SB_NO_SUCH_SHOT,
    SB_NONE,
    SB_NOT_HEARD,
    SB_READ_TAIL,
    SB_UNKNOWN_CHANNEL,
    StoryboardSkill,
)
from arvex.tools import Tier
from arvex.youtube import preview, storyboard

from .test_skill_shorts import FakeDraft, FakeNotifier, reply

START = datetime(2026, 10, 29, 9, 0, 0)
VEO = {"subject": "A grey cat on a kitchen table", "camera": "slow push-in", "motion": "it nudges a glass"}
HOST = "pc.tail1234.ts.net"
# 25 words: replacing one of reply()'s 45-word point lines keeps the script inside the writer's 75 to 125 words.
LONG = ("A cat stares at a glass while the kettle hums and the morning light moves slowly across the table toward "
        "the edge where it waits.")


def board_reply(veo=None, title="Why cats push things", **kwargs):
    """A model reply with the storyboard keys: 4 spoken lines, so 4 Veo prompts unless `veo` is given."""
    data = json.loads(reply(**kwargs))
    data["veo"] = [VEO] * 4 if veo is None else veo
    if title is not None:
        data["title"] = title
    return json.dumps(data)


def shot_reply(line="A cat stares at a glass.", veo=None):
    return json.dumps({"line": line, "veo": VEO if veo is None else veo})


@pytest.fixture(autouse=True)
def fake_stills(monkeypatch):
    drawn = []

    def card(text, out):
        drawn.append(text)
        Path(out).write_bytes(b"PNG")

    monkeypatch.setattr(storyboard, "draw_card", card)
    return drawn


def make(tmp_path, *replies):
    draft = FakeDraft(*replies)
    return StoryboardSkill(root=tmp_path, draft=draft, clock=lambda: START), draft


async def say_async(skill, text, ctx=None):
    request = skill.match(text)
    assert request is not None, text
    out = [piece async for piece in run_skill(skill, ctx or SkillContext(), request)]
    await asyncio.gather(*skill._pushes)
    return out


def say(skill, text, ctx=None):
    return asyncio.run(say_async(skill, text, ctx))


def newest(tmp_path):
    folder = storyboard.latest(tmp_path / "shorts")
    assert folder is not None
    return folder


# --- matching ---------------------------------------------------------------------------------------------------

def test_found_automatically_and_asked_before_the_options_skill():
    found = {c.__name__: c for c in discover()}
    assert "StoryboardSkill" in found
    assert found["StoryboardSkill"].order < found["YoutubeOptionsSkill"].order


@pytest.mark.parametrize("text, want", [
    ("ARVEX, storyboard a Short about why cats knock things over", ("write", None, "why cats knock things over")),
    ("storyboard a YouTube short on tides", ("write", None, "tides")),
    ("story board a short about tea", ("write", None, "tea")),
    ("storyboard a Byte Short about passwords", ("write", "byte", "passwords")),
    ("storyboard a bites short about passwords", ("write", "byte", "passwords")),
    ("storyboard a Zed Short about passwords", ("unknown",)),
    ("approve the storyboard", ("approve",)),
    ("approve storyboard", ("approve",)),
    ("storyboard ok", ("approve",)),
    ("Storyboard okay.", ("approve",)),
    ("read me the storyboard", ("read",)),
    ("read the storyboard back", ("read",)),
    ("change shot 3 to a cat staring at a glass", ("change", 3, "a cat staring at a glass")),
    ("change short three to a cat staring at a glass", ("change", 3, "a cat staring at a glass")),
    ("change shot number twenty to a wide shot", ("change", 20, "a wide shot")),
])
def test_phrases_that_trigger(tmp_path, text, want):
    skill, _ = make(tmp_path)
    assert skill.match(text) == want


@pytest.mark.parametrize("text", [
    "what's a storyboard", "should I storyboard a Short about cats", "is the storyboard ok",
    "approve the Short", "review the Short", "change the short to something funnier",
    "write a Short about storyboards", "change shot 21 to a cat", "change shot zero to a cat",
    "storyboard a short about " + "word " * 13,
])
def test_phrases_that_must_not_trigger(tmp_path, text):
    skill, _ = make(tmp_path)
    assert skill.match(text) is None


def test_the_ok_is_held_by_the_voice_lock():
    skill = StoryboardSkill()
    assert skill.tier_for(("approve",)) is Tier.CONFIRM and skill.tier_for(("read",)) is Tier.SAFE


def test_change_short_n_is_ours_before_any_other_skill():
    skills = []
    for cls in discover():
        try:
            skills.append(cls())
        except Exception:
            continue  # a skill that needs arguments isn't in the default list either
    skills.sort(key=lambda s: (s.order, s.name))
    first = next(s for s in skills if s.match("change short three to a cat staring at a glass") is not None)
    assert isinstance(first, StoryboardSkill)


# --- writing ------------------------------------------------------------------------------------------------------

def test_storyboard_writes_one_version_with_one_call_and_no_push_without_a_notifier(tmp_path, fake_stills):
    skill, draft = make(tmp_path, board_reply())
    out = say(skill, "storyboard a short about tea")
    assert out[0] == SB_ACK and len(draft.prompts) == 1
    assert "Topic: tea" in draft.prompts[0] and "veo" in draft.prompts[0] and "Leave out options" in draft.prompts[0]
    assert out[1] == SB_DRAWING  # its own piece, so the stills don't share the Claude call's time limit
    assert out[2].startswith("Storyboard ready, sir: 4 shots on tea.") and "show me the preview" in out[2]
    folder = newest(tmp_path)
    assert (folder.path / "script.md").is_file() and (folder.path / storyboard.BOARD).is_file()
    script = json.loads((folder.path / "script.json").read_text())
    assert script["options"] is None and script["title"] is None  # no A, B or C
    board = storyboard.read(folder)
    assert [s["line"] for s in board["shots"]] == [script["hook"], *script["point"], script["end_line"]]
    assert board["title"] == "Why cats push things" and board["channel"] is None
    assert len(fake_stills) == 4 and storyboard.still_file(folder, 4) is not None
    assert storyboard.state(folder) == "waiting"


def test_options_from_the_model_are_dropped(tmp_path):
    skill, _ = make(tmp_path, board_reply())  # reply() includes options A to C
    say(skill, "storyboard a short about tea")
    folder = newest(tmp_path)
    assert json.loads((folder.path / "script.json").read_text())["options"] is None
    assert "options" not in json.loads((folder.path / storyboard.BOARD).read_text())


def test_a_channel_storyboard_is_filed_under_its_channel(tmp_path):
    skill, draft = make(tmp_path, board_reply())
    out = say(skill, "storyboard a Byte Short about passwords")
    assert out[0] == SB_ACK_CHANNEL.format(name="Byte") and "Character: Byte" in draft.prompts[0]
    folder = newest(tmp_path)
    assert json.loads((folder.path / "script.json").read_text())["channel"] == "byte"
    assert storyboard.read(folder)["channel"] == "byte"


def test_the_model_cannot_pick_the_channel(tmp_path):
    data = json.loads(board_reply())
    data["channel"] = "nova"
    skill, _ = make(tmp_path, json.dumps(data))
    say(skill, "storyboard a short about tea")
    assert storyboard.read(newest(tmp_path))["channel"] is None


def test_unknown_channel_writes_nothing(tmp_path):
    skill, draft = make(tmp_path)
    assert say(skill, "storyboard a Zed Short about tea") == [SB_UNKNOWN_CHANNEL]
    assert draft.prompts == [] and not (tmp_path / "shorts").exists()


def test_missing_prompts_get_one_fix_pass(tmp_path):
    skill, draft = make(tmp_path, board_reply(veo=[VEO] * 2), board_reply())
    out = say(skill, "storyboard a short about tea")
    assert out[1] == SAID_ONE_MORE and len(draft.prompts) == 2
    assert "2 veo prompts for 4 spoken lines" in draft.prompts[1] and '"veo"' in draft.prompts[1]
    assert len(storyboard.read(newest(tmp_path))["shots"]) == 4


@pytest.mark.parametrize("veo", [None, [VEO] * 3, [VEO, VEO, {"subject": "x"}, VEO]])
def test_prompts_still_broken_after_the_fix_pass_save_nothing(tmp_path, veo):
    bad = json.loads(board_reply())
    if veo is None:
        del bad["veo"]
    else:
        bad["veo"] = veo
    skill, draft = make(tmp_path, json.dumps(bad), json.dumps(bad))
    out = say(skill, "storyboard a short about tea")
    assert out[-1] == SAID_DRAFT_FAILED and len(draft.prompts) == 2
    assert storyboard.latest(tmp_path / "shorts") is None


def test_a_t4_storyboard_without_a_clean_ranking_saves_nothing(tmp_path):
    skill, draft = make(tmp_path, board_reply(), board_reply())

    async def go():
        return [p async for p in skill._produce_board(draft, "prompt", "tea", "T4", None)]

    out = asyncio.run(go())
    assert out[-1] == SAID_RANKING_FAILED and len(draft.prompts) == 2
    assert not [p for p in out if isinstance(p, tuple)]


def test_a_missing_title_is_asked_for_once(tmp_path):
    skill, draft = make(tmp_path, board_reply(title=None), board_reply())
    say(skill, "storyboard a short about tea")
    assert "title must be 1 to 60 characters" in draft.prompts[1]


def test_a_prompt_that_breaks_the_channel_rules_is_fixed_or_said(tmp_path):
    bad = [VEO, VEO, {**VEO, "motion": "a sign says get rich quick"}, VEO]
    skill, draft = make(tmp_path, board_reply(veo=bad), board_reply(veo=bad))
    out = say(skill, "storyboard a short about tea")
    assert "a veo prompt breaks a channel rule" in draft.prompts[1]
    assert "breaks the channel rules: a money promise" in out[-1]


def test_offline_saves_nothing(tmp_path):
    skill, _ = make(tmp_path, ConnectionError("offline"))
    out = say(skill, "storyboard a short about tides")
    assert out == [SB_ACK, SAID_UNREACHABLE] and not (tmp_path / "shorts").exists()


def test_stills_that_fail_still_save_the_board(tmp_path, monkeypatch):
    def broken(_text, _out):
        raise OSError("disk full")

    monkeypatch.setattr(storyboard, "draw_card", broken)
    skill, _ = make(tmp_path, board_reply())
    out = say(skill, "storyboard a short about tea")
    assert out[-1].endswith(SB_NO_STILLS) and storyboard.read(newest(tmp_path)) is not None


async def test_one_storyboard_push_with_the_topic_and_link_only(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    skill.phone_host = HOST
    notifier = FakeNotifier()
    out = await say_async(skill, "storyboard a Byte short about tea", SkillContext(notifier=notifier))
    folder = newest(tmp_path).path.name
    assert notifier.sent == [(f"Byte storyboard ready: tea. Waiting for your OK. https://{HOST}/#short={folder}",
                              "shorts")]
    assert "clumsy" not in notifier.sent[0][0] and "kitchen" not in notifier.sent[0][0]
    assert "It's on your phone, waiting for your OK." in out[-1]
    pushed = json.loads((tmp_path / "shorts" / "pushed.json").read_text())
    assert set(pushed) == {f"{folder}#storyboard"}
    assert preview.claim_push(tmp_path / "shorts", folder)  # the later "Short ready" push isn't swallowed


# --- approving and reading back -------------------------------------------------------------------------------------

def test_approve_saves_the_ok_once(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    assert say(skill, "approve the storyboard") == [SB_APPROVED.format(n=4, topic="tea")]
    folder = newest(tmp_path)
    assert storyboard.storyboard_approved(folder)
    assert json.loads((folder.path / storyboard.OK).read_text())["from"] == "voice"
    assert say(skill, "storyboard okay") == [SB_ALREADY]


def test_approve_and_read_without_a_storyboard(tmp_path):
    skill, draft = make(tmp_path)
    assert say(skill, "approve the storyboard") == [SB_NONE]
    assert say(skill, "read me the storyboard") == [SB_NONE]
    assert say(skill, "change shot 2 to a cat") == [SB_NONE]
    assert draft.prompts == []


def test_read_speaks_the_lines_and_the_state(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    out = say(skill, "read me the storyboard")
    assert out[0] == "4 shots on tea, waiting for your OK." and out[1] == "Shot 1: Cats are not clumsy."
    assert out[4] == "Shot 4: Watch yours tonight." and out[-1] == SB_READ_TAIL
    assert not any("kitchen" in piece or "png" in piece for piece in out)  # never the prompt or the still path
    say(skill, "approve the storyboard")
    out = say(skill, "read me the storyboard")
    assert out[0] == "4 shots on tea, approved." and out[-1] != SB_READ_TAIL


def test_a_hand_edit_makes_the_ok_stale_and_read_says_so(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    say(skill, "approve the storyboard")
    path = newest(tmp_path).path / storyboard.BOARD
    board = json.loads(path.read_text())
    board["shots"][1]["line"] = "Edited by hand."
    path.write_text(json.dumps(board))
    out = say(skill, "read me the storyboard")
    assert out[0] == "4 shots on tea. It's changed since your OK, so it needs another." and "Edited by hand." in out[2]
    assert not storyboard.storyboard_approved(newest(tmp_path))
    assert say(skill, "approve the storyboard") == [SB_APPROVED.format(n=4, topic="tea")]


def test_a_voice_ok_is_only_for_the_board_he_last_heard(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    path = newest(tmp_path).path / storyboard.BOARD
    board = json.loads(path.read_text())
    board["shots"][1]["line"] = "Edited by hand."
    path.write_text(json.dumps(board))  # after "storyboard ready", before any read back
    assert say(skill, "approve the storyboard") == [SB_NOT_HEARD]
    assert storyboard.state(newest(tmp_path)) == "waiting"
    say(skill, "read me the storyboard")
    assert say(skill, "approve the storyboard") == [SB_APPROVED.format(n=4, topic="tea")]


def test_a_voice_ok_with_nothing_heard_this_session_is_for_the_board_as_it_is(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    fresh, _ = make(tmp_path)  # a restart: nothing heard yet, so SB_APPROVED says the count and topic back
    assert say(fresh, "approve the storyboard") == [SB_APPROVED.format(n=4, topic="tea")]


# --- changing a shot -------------------------------------------------------------------------------------------------

def test_change_short_three_rewrites_that_shot_with_one_call_and_clears_the_ok(tmp_path, fake_stills):
    skill, draft = make(tmp_path, board_reply(), shot_reply(line=LONG))
    say(skill, "storyboard a short about tea")
    say(skill, "approve the storyboard")
    out = say(skill, "change short three to a cat staring at a glass")
    assert out == [SB_CHANGE_ACK.format(n=3), f"Shot 3 now reads: {LONG} That clears your earlier OK."]
    assert len(draft.prompts) == 2 and "a cat staring at a glass" in draft.prompts[1] and "shot 3" in draft.prompts[1]
    folder = newest(tmp_path)
    script = json.loads((folder.path / "script.json").read_text())
    assert script["point"][1] == LONG and storyboard.read(folder)["shots"][2]["line"] == LONG
    assert LONG in (folder.path / "script.md").read_text()
    assert fake_stills[-1] == f"3. {LONG}"
    assert storyboard.state(folder) == "stale"
    assert not (folder.path / "review.json").exists()  # the storyboard OK is not the upload approval


def test_change_without_an_ok_says_nothing_about_one(tmp_path):
    skill, _ = make(tmp_path, board_reply(), shot_reply())
    say(skill, "storyboard a short about tea")
    assert say(skill, "change shot 1 to a bolder opening")[-1] == "Shot 1 now reads: A cat stares at a glass."


def test_change_out_of_range_asks_no_claude(tmp_path):
    skill, draft = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    assert say(skill, "change shot 12 to a cat") == [SB_NO_SUCH_SHOT.format(count=4)]
    assert len(draft.prompts) == 1


@pytest.mark.parametrize("answer", ["not json", json.dumps({"line": "", "veo": VEO}),
                                    json.dumps({"line": "Fine.", "veo": {"subject": "x"}}), ConnectionError("x")])
def test_a_failed_rewrite_keeps_the_old_shot(tmp_path, answer):
    skill, _ = make(tmp_path, board_reply(), answer)
    say(skill, "storyboard a short about tea")
    say(skill, "approve the storyboard")
    out = say(skill, "change shot 2 to a cat")
    assert out[-1] in (SB_CHANGE_FAILED.format(n=2), SAID_UNREACHABLE)
    assert storyboard.storyboard_approved(newest(tmp_path))


def test_a_new_shot_that_breaks_the_channel_rules_is_rejected(tmp_path):
    skill, _ = make(tmp_path, board_reply(), shot_reply(line="Make $500 a day with this trick."))
    say(skill, "storyboard a short about tea")
    out = say(skill, "change shot 2 to money")
    assert out[-1] == "The new shot 2 breaks the channel rules: a money promise. I kept the old one."
    assert "500" not in (newest(tmp_path).path / "script.json").read_text()


@pytest.mark.parametrize("n, line", [
    (1, "Cats are not clumsy at all, they are just very curious animals."),  # a 12-word hook
    (2, "A cat stares at a glass."),  # 45 words out leaves the script under 75
])
def test_a_new_line_that_breaks_the_writer_s_checks_is_refused(tmp_path, n, line):
    skill, _ = make(tmp_path, board_reply(), shot_reply(line=line))
    say(skill, "storyboard a short about tea")
    say(skill, "approve the storyboard")
    folder = newest(tmp_path)
    script = (folder.path / "script.json").read_text()
    assert say(skill, f"change shot {n} to something else")[-1] == SB_CHANGE_FAILED.format(n=n)
    assert (folder.path / "script.json").read_text() == script and storyboard.storyboard_approved(folder)


def test_a_new_line_is_cleaned_like_the_writer_s(tmp_path):
    skill, _ = make(tmp_path, board_reply(), shot_reply(line="Jarvis watches the cat."))
    say(skill, "storyboard a short about tea")
    assert say(skill, "change shot 1 to a robot")[-1] == "Shot 1 now reads: ARVEX watches the cat."
    assert json.loads((newest(tmp_path).path / "script.json").read_text())["hook"] == "ARVEX watches the cat."


def test_notes_the_short_already_had_stay_and_do_not_block_a_change(tmp_path):
    long_hook = "Cats are not clumsy at all, they are just curious"  # 10 words, noted after the fix pass
    skill, _ = make(tmp_path, board_reply(hook=long_hook), board_reply(hook=long_hook), shot_reply())
    say(skill, "storyboard a short about tea")
    md = newest(tmp_path).path / "script.md"
    assert "the hook is 10 words" in md.read_text()
    assert say(skill, "change shot 4 to a new ending")[-1] == "Shot 4 now reads: A cat stares at a glass."
    assert "## Notes" in md.read_text() and "the hook is 10 words" in md.read_text()


def test_a_board_with_a_broken_shot_keeps_its_numbers_and_is_not_changed(tmp_path):
    skill, draft = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    folder = newest(tmp_path)
    board = json.loads((folder.path / storyboard.BOARD).read_text())
    board["shots"][1]["veo"]["camera"] = ""  # a hand edit breaks shot 2
    (folder.path / storyboard.BOARD).write_text(json.dumps(board))
    out = say(skill, "read me the storyboard")
    assert out[1].startswith("Shot 1:") and out[2].startswith("Shot 3:") and out[3].startswith("Shot 4:")
    script = (folder.path / "script.json").read_text()
    for n in (2, 3):
        assert say(skill, f"change shot {n} to a cat") == [SB_CHANGE_FAILED.format(n=n)]
    assert len(draft.prompts) == 1  # no Claude call for a board that no longer lines up with its script
    assert (folder.path / "script.json").read_text() == script


def test_make_it_shorter_is_refused_for_a_storyboard_short(tmp_path):
    skill, _ = make(tmp_path, board_reply())
    say(skill, "storyboard a short about tea")
    shorts = ShortsSkill(root=tmp_path, draft=FakeDraft(), clock=lambda: START)
    request = shorts.match("make the script shorter")

    async def go():
        return [piece async for piece in run_skill(shorts, SkillContext(), request)]

    assert asyncio.run(go()) == [SAID_HAS_STORYBOARD]


# --- no browser, Flow, Veo or network -------------------------------------------------------------------------------

def test_the_whole_flow_opens_no_socket_process_or_browser(tmp_path, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the storyboard reached outside the PC")

    # Windows has no native socketpair: Python builds one with a local connect(), and asyncio's loop makes one at
    # start. Use that fallback here too (where this Python has it), so Linux CI catches a guard that would also
    # refuse the loop's own pair.
    monkeypatch.setattr(socket, "socketpair", getattr(socket, "_fallback_socketpair", socket.socketpair))
    skill, draft = make(tmp_path, board_reply(), shot_reply(line=LONG))
    skill.phone_host = HOST
    notifier = FakeNotifier()

    async def go():
        # The guards go up once the loop is running, so they watch the storyboard and not the loop's own start.
        monkeypatch.setattr(socket.socket, "connect", refuse)
        monkeypatch.setattr(socket, "create_connection", refuse)
        monkeypatch.setattr(subprocess, "Popen", refuse)
        monkeypatch.setattr(webbrowser, "open", refuse)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)
        ctx = SkillContext(notifier=notifier)
        for text in ("storyboard a Byte short about tea", "read me the storyboard", "approve the storyboard",
                     "change shot 2 to a cat"):
            await say_async(skill, text, ctx)

    asyncio.run(go())
    assert len(draft.prompts) == 2 and len(notifier.sent) == 1  # the only calls out are the fakes
