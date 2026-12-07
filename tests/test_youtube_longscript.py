"""The long-video script rules (#1114): chapters, words, sources, field limits, Nova only, no affiliate claims."""

import copy
import json

import pytest

from arvex.youtube.longscript import (
    LongScriptFailed,
    affiliate_claims,
    long_problems,
    parse_reply,
    tool_names,
    write_long_script,
)

from .long_helpers import make_script, reply_of


def test_a_whole_script_has_no_problems():
    assert long_problems(make_script()) == []


def test_too_few_and_too_many_chapters():
    few = make_script(tools=1)
    few["chapters"] = few["chapters"][:2]
    assert any("3 to 12 chapters" in p for p in long_problems(few))
    many = make_script(tools=10)
    many["chapters"].insert(2, copy.deepcopy(many["chapters"][2]))  # 13 chapters
    assert any("3 to 12 chapters" in p for p in long_problems(many))


def test_the_word_count_must_be_700_to_1150():
    assert any("spoken words" in p for p in long_problems(make_script(words_per_tool=40)))
    assert any("spoken words" in p for p in long_problems(make_script(words_per_tool=120)))
    assert not any("spoken words" in p for p in long_problems(make_script(words_per_tool=85)))


def test_the_first_chapter_is_the_title_and_the_last_is_the_outro():
    script = make_script()
    script["chapters"][0], script["chapters"][1] = script["chapters"][1], script["chapters"][0]
    assert any("first chapter must be kind title" in p for p in long_problems(script))


def test_every_tool_needs_a_fact_with_an_http_source():
    script = make_script()
    script["chapters"][1]["facts"] = []
    assert any("no fact with a source" in p for p in long_problems(script))
    script = make_script()
    script["chapters"][2]["facts"][0]["url"] = "ftp://example.com/x"
    assert any("without an http(s) source" in p for p in long_problems(script))
    script = make_script()
    script["chapters"][2]["facts"][0]["url"] = "not a url"
    assert any("without an http(s) source" in p for p in long_problems(script))


@pytest.mark.parametrize("field, value", [("name", "x" * 29), ("what", "x" * 71), ("free_plan", "x" * 41),
                                          ("site", "Not A Domain"), ("site", "")])
def test_scene_field_limits_fail_the_script(field, value):
    script = make_script()
    script["chapters"][1]["data"][field] = value
    assert long_problems(script)


def test_steps_and_outro_limits():
    script = make_script(tools=2)
    script["chapters"].insert(2, {"kind": "steps", "title": "How", "say": "ok.", "facts": [],
                                  "data": {"heading": "Three steps", "steps": ["one"]}})
    assert any("2 to 4 steps" in p for p in long_problems(script))
    script["chapters"][2]["data"]["steps"] = ["one", "two"]
    assert not any("steps" in p for p in long_problems(script))
    script["chapters"][-1]["data"]["recap"] = ["x" * 21]
    assert any("recap" in p for p in long_problems(script))


def test_only_nova_may_speak():
    script = make_script()
    script["speakers"] = ["Nova", "Mickey"]
    assert any("channel rules" in p and "character" in p for p in long_problems(script))


def test_money_promises_and_handles_fail():
    script = make_script()
    script["chapters"][1]["say"] += " You will get rich quick with this."
    assert any("money promise" in p for p in long_problems(script))
    script = make_script()
    script["chapters"][1]["say"] += " Follow @somebody for more."
    assert any("real account" in p for p in long_problems(script))


@pytest.mark.parametrize("text", ["Use my link below.", "This video is sponsored by Alpha.", "Use the promo code NOVA.",
                                  "My affiliate links are in the description.", "Link in bio for the deal.",
                                  "Here is a discount code for you."])
def test_affiliate_and_sponsor_claims_fail(text):
    script = make_script()
    script["chapters"][1]["say"] += " " + text
    assert any("affiliate or sponsor" in p for p in long_problems(script))


def test_a_negated_mention_is_fine_that_is_what_the_intro_says():
    assert affiliate_claims(["No sponsors, no affiliate links."]) == []
    assert affiliate_claims(["Nothing here is sponsored. We never take paid promotion."]) == []
    assert affiliate_claims(["This video is sponsored."]) != []


def test_the_banned_handles_of_the_style_library_count():
    script = make_script()
    script["chapters"][1]["say"] += " Thanks to Big Creator for the idea."
    assert any("real account" in p for p in long_problems(script, banned=["@big_creator"]))


def test_tool_names_are_read_from_the_tool_chapters_only():
    assert tool_names(make_script(tools=3)) == ["Alpha", "Bravo", "Charlie"]
    assert tool_names({}) == [] and tool_names({"chapters": "no"}) == []


def test_parse_reply_keeps_known_fields_numbers_the_tools_and_forces_nova():
    reply = json.loads(reply_of(make_script(tools=2)))
    reply["speakers"] = ["Mickey"]
    reply["chapters"][1]["onclick"] = "alert(1)"
    script = parse_reply(json.dumps(reply), "my topic")
    assert script.speakers == ["Nova"] and script.channel == "nova"
    assert [c["data"].get("n") for c in script.chapters if c["kind"] == "tool"] == [1, 2]
    assert "onclick" not in json.dumps(script.to_json())


@pytest.mark.parametrize("reply", ["not json", "[]", '{"chapters": 3}', '{"chapters": [{"kind": "video"}]}'])
def test_parse_reply_refuses_other_shapes(reply):
    with pytest.raises(ValueError):
        parse_reply(reply, "t")


class Scripted:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


async def test_a_good_first_draft_is_taken_without_a_fix_pass():
    draft = Scripted(reply_of(make_script()))
    script, left = await write_long_script("10 free AI tools", draft)
    assert left == [] and script is not None and len(draft.prompts) == 1


async def test_a_note_about_the_last_rejected_draft_goes_into_the_first_prompt_only_when_there_is_one():
    note = "The last script took 8 minutes 40 to speak, over the 8-minute limit: write this one about 12% shorter."
    draft = Scripted(reply_of(make_script()))
    await write_long_script("t", draft, note=note)
    assert draft.prompts[0] == f"Topic: t\n{note}\nWrite the script."
    draft = Scripted(reply_of(make_script()))
    await write_long_script("t", draft, note="  ")
    assert draft.prompts[0] == "Topic: t\nWrite the script."


async def test_one_fix_pass_then_the_corrected_script_is_returned():
    bad = make_script()
    bad["chapters"][1]["facts"] = []
    draft = Scripted(reply_of(bad), reply_of(make_script()))
    script, left = await write_long_script("t", draft)
    assert left == [] and len(draft.prompts) == 2 and "no fact with a source" in draft.prompts[1]


async def test_still_broken_after_the_fix_pass_leaves_the_problems_and_asks_no_third_time():
    bad = make_script()
    bad["speakers"] = ["Mickey"]
    draft = Scripted(reply_of(make_script(words_per_tool=10)), reply_of(make_script(words_per_tool=10)))
    script, left = await write_long_script("t", draft)
    assert left and len(draft.prompts) == 2


async def test_an_unparseable_fix_saves_nothing():
    draft = Scripted("nonsense", "still nonsense")
    script, left = await write_long_script("t", draft)
    assert script is None and left


async def test_claude_unreachable_raises_a_plain_error():
    with pytest.raises(LongScriptFailed):
        await write_long_script("t", Scripted(RuntimeError("secret key sk-123 failed")))
    with pytest.raises(LongScriptFailed) as raised:
        await write_long_script("t", Scripted("nonsense", RuntimeError("down")))
    assert "sk-123" not in str(raised.value)
