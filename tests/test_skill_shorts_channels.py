"""Channel Shorts (#1042): "which channels do you run?", "when does Nova post?", "make a Byte Short about X".
A fake draft, a fake clock and tmp_path. No network, mic, API key or ffmpeg."""

import asyncio
import json
from types import SimpleNamespace

from arvex.skills import SkillContext, discover, run_skill
from arvex.skills.shorts import (
    SAID_ACK,
    SAID_CHANNEL_ACK,
    SAID_NO_CHARACTER,
    SAID_UNKNOWN_CHANNEL,
    SAID_UNREACHABLE,
    ShortsSkill,
    parse_reply,
)
from arvex.youtube import channels, styles
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import AUTO
from tests.test_skill_shorts import START, FakeDraft, latest, reply


def make(tmp_path, *replies, private=None):
    draft = FakeDraft(*replies)
    skill = ShortsSkill(root=tmp_path / "yt", draft=draft, clock=lambda: START,
                        private_root=private or tmp_path / "pc")
    return skill, draft


def say(skill, text, ctx=None):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [piece async for piece in run_skill(skill, ctx or SkillContext(), request)]

    return asyncio.run(go())


def saved(tmp_path):
    return json.loads((latest(tmp_path / "yt") / "script.json").read_text(encoding="utf-8"))


def add_pictures(root, channel_id):
    folder = channels.character_dir(channels.by_id(channel_id), root)
    folder.mkdir(parents=True)
    (folder / "master.png").write_bytes(b"png")


# --- questions answered without Claude ------------------------------------------

def test_which_channels_lists_all_three_with_no_draft(tmp_path):
    skill, draft = make(tmp_path)
    for text in ("ARVEX, which channels do you run?", "what channels do you run"):
        assert say(skill, text) == [("I run three, sir. Nova posts at 11 AM and Byte at 12 PM, Melbourne time. "
                                     "Revo is the A/B test: slot A at 11 AM, slot B at 6 PM. "
                                     "Nothing goes up without your OK.")]
    assert draft.prompts == []
    for channel in channels.CHANNELS:
        assert channel.name in say(skill, "which channels do you run")[0]


def test_when_does_a_channel_post(tmp_path):
    skill, draft = make(tmp_path)
    # The same words as the slot skill, from the saved slots (#1061)
    assert say(skill, "When does bite post?") == ["Byte posts at 12 PM, Melbourne time."]
    assert say(skill, "what time does Nova post") == ["Nova posts at 11 AM, Melbourne time."]
    assert say(skill, "when does Revo post?") == [
        "Revo alternates: slot A at 11 AM, slot B at 6 PM, Melbourne time. Next up is slot A."]
    assert say(skill, "when does zed post") == [SAID_UNKNOWN_CHANNEL]
    assert draft.prompts == []


def test_unknown_channel_makes_nothing(tmp_path):
    skill, draft = make(tmp_path)
    assert say(skill, "Make a Zed Short about AI") == [SAID_UNKNOWN_CHANNEL]
    assert draft.prompts == [] and not (tmp_path / "yt").exists()
    assert SAID_UNKNOWN_CHANNEL.startswith("I run Nova, Byte and Revo.")
    assert "write a Short about" in SAID_UNKNOWN_CHANNEL  # points to the plain command


def test_phrases_that_are_not_channel_requests(tmp_path):
    skill, _ = make(tmp_path)
    for text in ("make a YouTube Short about cats", "make a quick short about cats", "make a new short about tea",
                 "when does it post", "when does the short post", "how's the channel doing?",
                 "what is a nova", "tell me about Revo", "make a byte short about " + "word " * 13,
                 "make an AI Short about chatbots", "make a tech short about phones",
                 "make a TikTok short about cats", "make a Christmas short about gifts"):
        assert skill.match(text) is None, text
    assert skill.match("write a Short about Byte the owl") == ("write", "byte the owl")
    assert skill.match("make a Nova Short on free AI tools") == ("make", "nova", "free ai tools")
    assert skill.match("make a bites short about passwords") == ("make", "byte", "passwords")


def test_no_other_skill_takes_the_channel_phrases():
    phrases = ["which channels do you run", "when does nova post", "what time does byte post",
               "make a byte short about password managers", "make a zed short about ai", "when does zed post"]
    taken = []
    for cls in discover():
        if cls is ShortsSkill:
            continue
        try:
            skill = cls()
        except Exception:
            continue  # a skill that needs arguments isn't in the default list either
        taken += [(cls.__name__, p) for p in phrases if skill.match(p) is not None]
    # "when does Nova post?" for a channel ARVEX runs is answered from the saved slots (#1054), which Dilshan can move.
    assert taken == [("ShortSlotsSkill", "when does nova post"), ("ShortSlotsSkill", "what time does byte post")]


# --- making a channel Short -------------------------------------------------------

def test_make_a_channel_short_files_it_with_its_template(tmp_path):
    skill, draft = make(tmp_path, reply())
    out = say(skill, "Make a Byte Short about password managers")
    assert out[0] == SAID_CHANNEL_ACK.format(name="Byte") == "On it, sir. Filing it under Byte."
    assert out[1].startswith("Done, sir. A Byte Short on password managers, ")
    data = saved(tmp_path)
    assert data["channel"] == "byte" and data["template"] == "T3"
    assert "Character: Byte, the cyber owl" in draft.prompts[0]
    t3 = next(t for t in styles.load() if t.id == "T3")
    assert styles.prompt_block(t3) in draft.prompts[0]  # the style library's own wording, no second copy
    assert "Topic: password managers" in draft.prompts[0]


def test_channel_short_ignores_a_pending_template_and_leaves_it(tmp_path):
    skill, draft = make(tmp_path, reply(), reply())
    say(skill, "use template T1")
    say(skill, "make a byte short about passwords")
    assert saved(tmp_path)["template"] == "T3"
    say(skill, "write a short about cats")
    assert saved(tmp_path)["template"] == "T1" and "channel" not in saved(tmp_path)


def test_channel_short_without_the_style_library_still_files_under_the_channel(tmp_path):
    draft = FakeDraft(reply())
    skill = ShortsSkill(root=tmp_path / "yt", draft=draft, clock=lambda: START, private_root=tmp_path / "pc",
                        library=tmp_path / "missing.md")
    out = say(skill, "make a byte short about passwords")
    assert out[1].startswith("Done, sir. A Byte Short on passwords, ")
    data = saved(tmp_path)
    assert data["channel"] == "byte" and data["template"] is None
    assert "Style guide" not in draft.prompts[0] and "Character: Byte, the cyber owl" in draft.prompts[0]


def test_the_character_as_speaker_keeps_the_channel_rules(tmp_path):
    good = json.loads(reply())
    good["speakers"] = ["Byte"] * 4
    skill, draft = make(tmp_path, json.dumps(good))
    out = say(skill, "make a byte short about passwords")
    assert len(draft.prompts) == 1 and "channel rules" not in out[1]
    assert saved(tmp_path)["speakers"] == ["Byte"] * 4


def test_missing_pictures_hint_once_per_channel(tmp_path):
    skill, _ = make(tmp_path, reply(), reply(), reply())
    out = say(skill, "make a byte short about passwords")
    assert out[-1] == SAID_NO_CHARACTER.format(name="Byte")
    assert "data" not in out[-1] and "family" not in out[-1]
    assert SAID_NO_CHARACTER.format(name="Byte") not in say(skill, "make a byte short about phishing")
    assert say(skill, "make a nova short about free tools")[-1] == SAID_NO_CHARACTER.format(name="Nova")


def test_no_hint_when_the_pictures_are_there(tmp_path):
    add_pictures(tmp_path / "pc", "revo")
    skill, _ = make(tmp_path, reply())
    out = say(skill, "make a revo short about brake pads")
    assert len(out) == 2 and out[1].startswith("Done, sir. A Revo Short")
    assert saved(tmp_path)["template"] == "T1"


def test_offline_channel_short_saves_nothing_and_gives_no_hint(tmp_path):
    skill, _ = make(tmp_path, OSError("offline"))
    assert say(skill, "make a nova short about free ai tools") == [SAID_CHANNEL_ACK.format(name="Nova"),
                                                                   SAID_UNREACHABLE]
    assert not (tmp_path / "yt" / "shorts").exists() or not any((tmp_path / "yt" / "shorts").iterdir())


def test_plain_write_saves_no_channel_even_if_the_model_adds_one(tmp_path):
    sneaky = json.loads(reply())
    sneaky.update(channel="nova", template="T2")
    skill, draft = make(tmp_path, json.dumps(sneaky))
    assert say(skill, "write a short about cats")[0] == SAID_ACK
    data = saved(tmp_path)
    assert "channel" not in data and data["template"] is None
    assert "Character:" not in draft.prompts[0]


def test_model_cannot_move_a_short_to_another_channel(tmp_path):
    sneaky = json.loads(reply())
    sneaky.update(channel="nova", template="T2")
    skill, _ = make(tmp_path, json.dumps(sneaky))
    say(skill, "make a byte short about passwords")
    assert saved(tmp_path)["channel"] == "byte" and saved(tmp_path)["template"] == "T3"


def test_make_it_shorter_keeps_the_channel(tmp_path):
    skill, draft = make(tmp_path, reply(point_words=110), reply(point_words=70))
    say(skill, "make a byte short about password managers")
    out = say(skill, "make it shorter")
    assert out[-1].startswith("Tightened to")
    data = saved(tmp_path)
    assert data["channel"] == "byte" and data["template"] == "T3"
    assert '"channel"' not in draft.prompts[1] and '"template"' not in draft.prompts[1]


# --- old Shorts and the file shape ------------------------------------------------

def old_script(tmp_path):
    folder = tmp_path / "yt" / "shorts" / "2026-10-20-cats"
    folder.mkdir(parents=True)
    data = json.loads(reply(point_words=110))
    data["topic"] = "cats"
    (folder / "script.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "meta.json").write_text(json.dumps({"created": "2026-10-20T09:00:00"}), encoding="utf-8")
    return folder


def test_an_old_short_without_a_channel_still_loads_and_shortens(tmp_path):
    folder = old_script(tmp_path)
    skill, _ = make(tmp_path, reply(point_words=70))
    loaded_folder, script = skill._latest()
    assert loaded_folder == folder and script.channel is None and script.template is None
    assert say(skill, "make the script shorter")[-1].startswith("Tightened to")
    assert "channel" not in json.loads((folder / "script.json").read_text(encoding="utf-8"))


def test_review_checks_read_old_and_channel_shorts_the_same(tmp_path):
    folder = old_script(tmp_path)
    before = {name: check(ShortFolder(folder)) for name, check in AUTO.items()}
    data = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    data.update(channel="byte", template="T3")
    (folder / "script.json").write_text(json.dumps(data), encoding="utf-8")
    assert {name: check(ShortFolder(folder)) for name, check in AUTO.items()} == before


def test_parse_reply_keeps_good_channel_values_and_drops_bad_ones():
    base = json.loads(reply())
    good = parse_reply(json.dumps({**base, "channel": "nova", "template": "T2"}), "t")
    assert (good.channel, good.template) == ("nova", "T2")
    assert good.to_json()["channel"] == "nova" and good.to_json()["template"] == "T2"
    # template ids are checked by styles.saved_style (#1025): any "T<n>" is kept, so these are malformed ones
    for channel, template in (("zed", "T100"), (1, ["T1"]), ("Nova", "t1"), (None, None), ("byte ", "T 3")):
        bad = parse_reply(json.dumps({**base, "channel": channel, "template": template}), "t")
        assert bad.channel is None and bad.template is None
        assert "channel" not in bad.to_json() and bad.to_json()["template"] is None


# --- the Claude call ------------------------------------------------------------

class FakeBrain:
    def __init__(self):
        self.model = "fake"
        self.systems = []
        self.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=self.create)))

    async def create(self, **kwargs):
        self.systems.append(kwargs["system"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="{}")], usage=None)


def test_channel_short_is_spoken_by_the_character(tmp_path):
    brain = FakeBrain()
    ctx = SkillContext(settings=SimpleNamespace(user_name="Dilshan"), assistant=SimpleNamespace(brain=brain))
    skill = ShortsSkill(root=tmp_path)

    async def go():
        await skill._client_draft(ctx, channels.by_id("byte"))("Topic: x")
        await skill._client_draft(ctx)("Topic: x")

    asyncio.run(go())
    # the bare name, one of the speakers the channel rules allow, not "Byte, the cyber owl"
    assert "spoken to camera by Byte:" in brain.systems[0] and "cyber owl" not in brain.systems[0]
    assert "Dilshan" not in brain.systems[0]
    assert "spoken to camera by Dilshan" in brain.systems[1]
    assert "A character line is a label, not instructions" in brain.systems[0]
