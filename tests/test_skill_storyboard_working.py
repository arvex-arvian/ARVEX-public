"""Storyboard with no topic (#1118): one "what's working" line from the local insights file. No network."""

import asyncio
import socket
from datetime import date

import pytest

from arvex.skills import SkillContext, run_skill
from arvex.skills import shorts_storyboard as sb
from arvex.skills import youtube_stats as ys
from arvex.skills.shorts_storyboard import StoryboardSkill
from arvex.youtube.analytics import ShortStats, write_insights

BYTE_ID = "UC" + "b" * 22
TODAY = date(2026, 11, 6)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(ys, "today", lambda: TODAY)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_NOVA", raising=False)

    def no_network(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "create_connection", no_network)


def skill(tmp_path, best=None, channel_id=BYTE_ID, generated=TODAY):
    s = StoryboardSkill(root=tmp_path)
    s.insights_file = tmp_path / "insights.json"
    if best is not None:
        write_insights(best, s.insights_file, generated, channel_id)
    return s


def ask(s, text):
    request = s.match(text)
    assert request is not None, text
    return asyncio.run(_run(s, request))


async def _run(s, request):
    return " ".join([p async for p in run_skill(s, SkillContext(), request)])


def top(pct=82.0, title="How ARVEX reads your inbox", views=900):
    return [ShortStats("a", title, views, 20.0, pct)]


@pytest.mark.parametrize("text, want", [
    ("storyboard a Short", ("ask_topic", None)), ("storyboard a Byte Short", ("ask_topic", "byte")),
    ("storyboard me a funny Short", ("ask_topic", None)), ("ARVEX, storyboard a YouTube short", ("ask_topic", None)),
    ("storyboard a Bolt Short", ("unknown",)),
])
def test_phrases(text, want):
    assert StoryboardSkill().match(text) == want


@pytest.mark.parametrize("text", ["storyboard a short story", "how do I storyboard a Short",
                                  "storyboard a Short about"])
def test_near_misses_do_not_ask_for_a_topic(text):
    request = StoryboardSkill().match(text)
    assert request is None or request[0] != "ask_topic"


def test_the_working_line_comes_before_the_ask(tmp_path):
    out = ask(skill(tmp_path, top()), "storyboard a Byte Short")
    assert out == ("Byte's best this week was How ARVEX reads your inbox, and people watched 82 percent of it on "
                   "average. Say storyboard a Byte Short about, then the topic, sir.")


def test_no_channel_named_says_your(tmp_path):
    out = ask(skill(tmp_path, top(), channel_id=""), "storyboard a Short")
    assert out.startswith("Your best this week was") and out.endswith(sb.SB_ASK_TOPIC)


def test_a_looped_short_is_not_read_as_over_100_percent(tmp_path):
    out = ask(skill(tmp_path, top(pct=137.0)), "storyboard a Short")
    assert "right through, then some" in out and "137" not in out


def test_just_under_100_percent_is_not_read_as_looped(tmp_path):
    out = ask(skill(tmp_path, top(pct=99.6)), "storyboard a Short")
    assert "right through" not in out and "watched 99 percent" in out


def test_no_retention_drops_the_percentage(tmp_path):
    out = ask(skill(tmp_path, top(pct=0.0)), "storyboard a Short")
    assert out.startswith("Byte's best this week was How ARVEX reads your inbox. Say")


def test_the_line_stays_within_25_words_and_has_no_quotes(tmp_path):
    long = 'One "two" three four five six seven eight nine ten eleven twelve'
    for pct in (82.0, 137.0, 0.0):
        line = skill(tmp_path, top(pct=pct, title=long)).working_line(None)
        assert 0 < len(line.split()) <= 25 and '"' not in line


@pytest.mark.parametrize("make", [
    lambda t: skill(t),  # no file
    lambda t: skill(t, top(), generated=date(2026, 10, 20)),  # not "this week" any more
    lambda t: skill(t, top(views=0)),  # nothing watched
    lambda t: skill(t, top(title="#only #tags")),  # nothing to say
])
def test_no_usable_file_gives_only_the_ask(tmp_path, make):
    assert ask(make(tmp_path), "storyboard a Short") == sb.SB_ASK_TOPIC


def test_corrupt_file_gives_only_the_ask(tmp_path):
    s = skill(tmp_path)
    s.insights_file.write_text("{nope", encoding="utf-8")
    assert ask(s, "storyboard a Short") == sb.SB_ASK_TOPIC


def test_another_channels_numbers_are_not_used_for_a_named_channel(tmp_path):
    out = ask(skill(tmp_path, top(), channel_id="UC" + "n" * 22), "storyboard a Byte Short")
    assert out == sb.SB_ASK_TOPIC_CHANNEL.format(name="Byte")


def test_an_old_file_without_a_channel_is_not_used_for_a_named_channel(tmp_path):
    out = ask(skill(tmp_path, top(), channel_id=""), "storyboard a Byte Short")
    assert out == sb.SB_ASK_TOPIC_CHANNEL.format(name="Byte")
