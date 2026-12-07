"""T6 two-voice dialogue Shorts (#1108): script checks, the cast rule, voice commands, a voice per speaker,
speaker captions. Fake draft, fake voices, fake ffmpeg and tmp_path. No network, ffmpeg or API key."""

import asyncio
import json

import pytest

from arvex.skills import SkillContext, run_skill
from arvex.skills.shorts import (
    SAID_DIALOGUE_ACK,
    SAID_DIALOGUE_DROPPED,
    SAID_DIALOGUE_NOT_NOVA,
    SAID_DIALOGUE_WHICH,
    SAID_DRAFT_FAILED,
    SAID_VOICE_FAILED,
    ScriptFailed,
    ShortsSkill,
    clean,
    parse_reply,
    problems,
)
from arvex.youtube import dialogue, edit, preview, review, styles
from arvex.youtube.character import PROFILE, load_profile
from arvex.youtube.plan import ShortFolder
from arvex.youtube.policy import T6_OPPONENTS, content_problems, dialogue_problems
from arvex.youtube.voiceover import VOICE_WAV, VoiceoverFailed, render_voiceover
from arvex.youtube.words import WORDS_JSON, Word
from tests.test_skill_shorts import START, FakeDraft, latest, options_for
from tests.test_youtube_voiceover import FakeFfmpeg, secs

NO_ONE = SkillContext()


def line(n, tag="w"):
    return " ".join(f"{tag}{i}" for i in range(n)) + "."


def t6_reply(main="Byte", opponent="Hacker", count=8, hook="Got a parcel text?", words_each=11, speakers=None):
    """A model reply for a T6 dialogue: `count` lines, the main character first, then taking turns."""
    names = speakers or [main if i % 2 == 0 else opponent for i in range(count)]
    texts = [hook] + [line(words_each, f"x{i}") for i in range(1, count)]
    data = {"lines": [{"speaker": s, "text": t} for s, t in zip(names, texts, strict=True)],
            "shots": ["a card"] * count, "facts": [],
            "options": options_for(hook), "question": "Have you ever had a parcel text like this?"}
    return json.dumps(data)


def make(tmp_path, *replies, edge_for=None, runner=None):
    draft = FakeDraft(*replies)
    skill = ShortsSkill(root=tmp_path / "yt", draft=draft, clock=lambda: START, edge_for=edge_for,
                        runner=runner or FakeFfmpeg(), private_root=tmp_path / "pc",
                        voices=lambda ctx: (None, None, None))
    skill.templates = styles.load(skill.library)  # what setup() does at start
    return skill, draft


def say(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [piece async for piece in run_skill(skill, NO_ONE, request)]

    return asyncio.run(go())


def saved(tmp_path):
    return json.loads((latest(tmp_path / "yt") / "script.json").read_text(encoding="utf-8"))


# --- the style entry and the profile --------------------------------------------------------------------------

def test_the_library_has_t6_and_it_is_found_by_its_name():
    found = {t.id: t for t in styles.load()}
    assert "T6" in found and found["T6"].spoken_name == "two-voice dialogue"
    assert found["T6"].shot_seconds == (2.0, 5.0)
    assert styles.find(list(found.values()), "dialogue").id == "T6"
    assert styles.said_id("T6") == "T6"


def test_revo_has_a_complete_profile_and_byte_is_unchanged():
    profile = load_profile(PROFILE.parent / "revo.json")
    assert profile.name == "Revo" and profile.niche == "car trouble explained simply"
    assert profile.voice_named(profile.voice).id == "en-NZ-MitchellNeural"
    assert load_profile(PROFILE).voice_named("William").id == "en-AU-WilliamNeural"


def test_opponent_voices_differ_from_the_characters_and_are_never_en_gb():
    for channel_id, role in dialogue.OPPONENTS.items():
        profile = load_profile(PROFILE.parent / f"{channel_id}.json")
        character_voice = profile.voice_named(profile.voice).id
        opponent_voice = dialogue.OPPONENT_VOICES[role]
        assert opponent_voice != character_voice and not opponent_voice.startswith("en-GB")
    assert set(dialogue.OPPONENT_VOICES) == set(T6_OPPONENTS)


# --- script parsing and the rules ------------------------------------------------------------------------------

def test_a_reply_with_lines_becomes_hook_point_end_line_and_speakers():
    script = parse_reply(t6_reply(count=6), "phishing")
    assert script.hook == "Got a parcel text?" and len(script.point) == 4 and script.end_line.startswith("x5")
    assert script.speakers == ["Byte", "Hacker"] * 3


@pytest.mark.parametrize("lines", [[], [{"speaker": "Byte", "text": "one"}], "nope",
                                   [{"speaker": "Byte"}, {"speaker": "Hacker", "text": "x"}]])
def test_a_broken_lines_reply_is_rejected(lines):
    with pytest.raises(ValueError):
        parse_reply(json.dumps({"lines": lines}), "t")


def t6_script(**kwargs):
    script = parse_reply(t6_reply(**kwargs), "phishing")
    script.template, script.channel = "T6", "byte"
    return clean(script)


def test_a_good_dialogue_has_no_problems():
    assert problems(t6_script()) == []


@pytest.mark.parametrize("kwargs, said", [
    ({"count": 5, "words_each": 18}, "too few or too many lines"),
    ({"count": 13, "words_each": 8}, "too few or too many lines"),
    ({"speakers": ["Byte", "Hacker", "Hacker", "Byte", "Hacker", "Byte", "Hacker", "Byte"]},
     "lines that don't take turns"),
    ({"speakers": ["Byte", "Hacker", "Byte", "Hacker", "Byte", "Hacker", "Customer", "Byte"]},
     "more than two speakers"),
    ({"speakers": ["Hacker", "Byte", "Hacker", "Byte", "Hacker", "Byte", "Hacker", "Byte"]}, "Byte doesn't open it"),
    ({"opponent": "Customer"}, "a character that isn't ours"),
    ({"words_each": 5}, "spoken words"),
    ({"hook": "Got a text about a parcel that you didn't order?"}, "the hook is"),
])
def test_dialogue_rule_breaks_are_found(kwargs, said):
    found = problems(t6_script(**kwargs))
    assert any(said in f for f in found), found


def test_a_hacker_is_ours_only_in_a_dialogue():
    assert content_problems(["x"], ["Hacker"]) and not content_problems(["x"], ["Hacker"], extra_cast=T6_OPPONENTS)
    assert content_problems(["x"], ["Villain"], extra_cast=T6_OPPONENTS)  # a name that isn't a fixed role
    assert not [f for f in problems(t6_script()) if "cast" in f]


def test_a_named_opponent_or_a_money_promise_still_fails():
    script = t6_script()
    script.point[1] = "Send me five hundred dollars a week and get rich quick"
    assert any("money" in f for f in problems(script))
    script.point[1] = "Follow @realperson for more"
    assert any("real account" in f for f in problems(script))
    script.speakers[1] = "Dave"
    assert any("isn't ours" in f for f in problems(script))


def test_dialogue_problems_alone():
    assert dialogue_problems(["Byte", "Hacker"] * 3, 6, "Byte", "Hacker") == []
    assert dialogue_problems([], 6, "Byte", "Hacker")  # no speakers saved


def test_the_saved_json_has_a_lines_mirror_but_plain_scripts_do_not():
    script = t6_script()
    data = script.to_json()
    mirrored = [(i["speaker"], i["text"]) for i in data["lines"]]
    assert mirrored == list(zip(script.speakers, script.spoken(), strict=True))
    assert "lines" not in parse_reply(json.dumps({"hook": "h", "point": ["p"], "end_line": "e"}), "t").to_json()
    shown = script.for_model()
    assert "lines" in shown and "hook" not in shown and "speakers" not in shown


def test_a_saved_script_reads_back_from_hook_not_from_its_stale_mirror():
    data = t6_script().to_json()
    data["hook"] = "A new opening line"  # what a pick does
    data["lines"][0]["text"] = "a stale mirror"
    assert parse_reply(json.dumps(data), "t").hook == "A new opening line"


# --- voice commands -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("write a dialogue Short about phishing with Byte", ("dialogue", "byte", "phishing")),
    ("write a dialogue Short: Byte versus a hacker about phishing", ("dialogue", "byte", "phishing")),
    ("ARVEX, write a dialogue short about a strange noise with Revo", ("dialogue", "revo", "a strange noise")),
    ("make a Byte dialogue Short about fake refunds", ("dialogue", "byte", "fake refunds")),
    ("write a dialogue short about phishing in template T6", ("dialogue", "", "phishing")),
    ("write a dialogue short about phishing in the dialogue style", ("dialogue", "", "phishing")),
    ("write a dialogue short about a strange noise", ("dialogue", "", "a strange noise")),
])
def test_the_dialogue_phrases(tmp_path, text, expected):
    skill, _ = make(tmp_path)
    assert skill.match(text) == expected


@pytest.mark.parametrize("text", [
    "what's a dialogue Short", "how does the dialogue style work", "is the Byte dialogue done",
    "write a Short about phishing with Byte", "use the two assistants style", "byte", "write a dialogue short about",
])
def test_other_phrases_are_not_dialogues(tmp_path, text):
    skill, _ = make(tmp_path)
    request = skill.match(text)
    assert request is None or request[0] not in ("dialogue", "pick"), text


def test_write_with_byte_saves_a_t6_script_and_says_it(tmp_path):
    skill, draft = make(tmp_path, t6_reply())
    out = say(skill, "write a dialogue Short about phishing with Byte")
    assert out[0] == SAID_DIALOGUE_ACK.format(name="Byte", opponent="hacker", topic="phishing")
    assert out[1].startswith("Done, sir. Byte and a hacker on phishing, 8 lines, about ")
    assert "Pick A, B or C." in out[1]
    data = saved(tmp_path)
    assert data["template"] == "T6" and data["channel"] == "byte" and data["speakers"][:2] == ["Byte", "Hacker"]
    assert [i["speaker"] for i in data["lines"]] == data["speakers"]
    assert "Style guide T6" in draft.prompts[0] and "HERO" not in draft.prompts[0]
    assert "between Byte and Hacker" in draft.prompts[0]
    assert "calm, careful" in draft.prompts[0] and "Revo is a patient" not in draft.prompts[0]


def test_labels_are_given_the_exact_spelling(tmp_path):
    skill, _ = make(tmp_path, t6_reply(main="BYTE", opponent="hacker"))
    say(skill, "write a dialogue Short about phishing with Byte")
    assert saved(tmp_path)["speakers"][:2] == ["Byte", "Hacker"]


def test_revo_gets_the_customer(tmp_path):
    skill, draft = make(tmp_path, t6_reply(main="Revo", opponent="Customer", hook="Hear that noise?"))
    out = say(skill, "make a Revo dialogue Short about a strange noise")
    assert out[0] == SAID_DIALOGUE_ACK.format(name="Revo", opponent="customer", topic="a strange noise")
    assert saved(tmp_path)["speakers"][:2] == ["Revo", "Customer"] and "patient, plain-spoken" in draft.prompts[0]


def test_no_character_asks_then_the_answer_goes_ahead(tmp_path):
    skill, draft = make(tmp_path, t6_reply(main="Revo", opponent="Customer", hook="Hear that noise?"))
    assert say(skill, "write a dialogue Short about a strange noise") == [SAID_DIALOGUE_WHICH]
    assert draft.prompts == []
    assert skill.match("the mechanic") == ("pick", "revo")
    out = say(skill, "the mechanic")
    assert out[0].startswith("On it, sir. Revo and a customer, on a strange noise.")
    assert saved(tmp_path)["channel"] == "revo"
    assert skill.match("revo") is None  # nothing is pending any more


def test_nova_is_refused_and_the_question_stays_open(tmp_path):
    skill, draft = make(tmp_path)
    assert say(skill, "make a Nova dialogue Short about AI tools") == [SAID_DIALOGUE_NOT_NOVA]
    assert draft.prompts == []
    say(skill, "write a dialogue Short about AI tools")
    assert say(skill, "Nova") == [SAID_DIALOGUE_NOT_NOVA]
    assert skill.match("Byte") == ("pick", "byte")


def test_cancel_drops_it_and_old_questions_expire(tmp_path):
    skill, _ = make(tmp_path)
    say(skill, "write a dialogue Short about AI tools")
    assert say(skill, "never mind") == [SAID_DIALOGUE_DROPPED]
    assert skill.match("byte") is None
    skill, _ = make(tmp_path)
    say(skill, "write a dialogue Short about AI tools")
    from datetime import timedelta
    skill.clock = lambda: START + timedelta(minutes=31)
    assert skill.match("byte") is None


def test_the_open_question_waits_two_minutes_only(tmp_path):
    from datetime import timedelta
    skill, _ = make(tmp_path)
    say(skill, "write a dialogue Short about AI tools")
    skill.clock = lambda: START + timedelta(minutes=1)
    assert skill.match("cancel") == ("pick", "cancel")
    skill.clock = lambda: START + timedelta(minutes=3)
    assert skill.match("cancel") is None  # a "cancel" meant for another prompt is left alone


def test_use_the_dialogue_style_then_a_plain_write_asks_for_the_character(tmp_path):
    skill, draft = make(tmp_path)
    assert say(skill, "use the dialogue style")[0].startswith("T6, two-voice dialogue, for the next Short.")
    assert say(skill, "write a Short about fake refunds") == [SAID_DIALOGUE_WHICH]
    assert say(skill, "write a Short about phishing in template T6") == [SAID_DIALOGUE_WHICH]
    assert draft.prompts == []


def test_a_dialogue_that_keeps_breaking_the_rules_is_flagged_aloud_and_in_the_file(tmp_path):
    twice = ["Byte", "Hacker", "Hacker", "Byte", "Hacker", "Byte", "Hacker", "Byte"]
    skill, draft = make(tmp_path, t6_reply(speakers=twice), t6_reply(speakers=twice))
    out = say(skill, "write a dialogue Short about phishing with Byte")
    assert "One more pass." in out and any("lines that don't take turns" in piece for piece in out)
    assert "take turns" in draft.prompts[1] and '"lines"' in draft.prompts[1]


def test_a_dialogue_script_with_no_lines_after_the_fix_pass_saves_nothing(tmp_path):
    skill, _ = make(tmp_path, "not json", "still not json")
    assert say(skill, "write a dialogue Short about phishing with Byte")[-1] == SAID_DRAFT_FAILED


def test_the_autopilot_cannot_write_a_dialogue_without_a_character(tmp_path):
    skill, draft = make(tmp_path)
    template = next(t for t in styles.load() if t.id == "T6")
    with pytest.raises(ScriptFailed):
        asyncio.run(skill.write_quietly(NO_ONE, "phishing", template))
    assert draft.prompts == []


def test_read_the_script_says_who_speaks(tmp_path):
    skill, _ = make(tmp_path, t6_reply())
    say(skill, "write a dialogue Short about phishing with Byte")
    out = say(skill, "read me the script")
    assert out[0] == "Here it is." and out[1] == "Byte: Got a parcel text?" and out[2].startswith("Hacker: x1")


def test_the_pick_keeps_the_lines_mirror_in_step_and_review_accepts_the_cast(tmp_path):
    skill, _ = make(tmp_path, t6_reply())
    say(skill, "write a dialogue Short about phishing with Byte")
    folder = ShortFolder(latest(tmp_path / "yt"))
    preview.choose(folder, "B")
    data = saved(tmp_path)
    assert data["hook"] == "Your cat is testing gravity" and data["lines"][0]["text"] == data["hook"]
    assert review.check_content_rules(folder).passed  # a Hacker speaker is allowed in a T6 Short
    data["template"] = None
    (folder.path / "script.json").write_text(json.dumps(data), encoding="utf-8")
    assert not review.check_content_rules(folder).passed  # and only there


# --- a voice per speaker -----------------------------------------------------------------------------------------

class VoiceFake:
    """A fake Edge voice: `voice` is its id, like EdgeSynthesizer; `fail_on` makes one line fail."""

    def __init__(self, voice, fail_on=None):
        self.voice, self.fail_on, self.said = voice, fail_on, []

    async def synthesize_with_words(self, text):
        self.said.append(text)
        if self.fail_on and self.fail_on in text:
            raise ConnectionError("down")
        words = text.split()
        step = secs(text) / len(words)
        return b"MP3" + text.encode(), [(w.strip(".,?"), i * step, (i + 1) * step) for i, w in enumerate(words)]


LINES = ["Got a parcel text?", "Click here now, friend.", "Not a chance, it looks fake.", "Please, just one tap.",
         "Check with a number you trust."]
WHO = ["Byte", "Hacker", "Byte", "Hacker", "Byte"]


def render(folder, speakers=WHO, voices=None, lines=LINES, ffmpeg=None):
    voices = voices or {"Byte": VoiceFake("en-AU-WilliamNeural"), "Hacker": VoiceFake("en-US-AriaNeural")}
    return asyncio.run(render_voiceover(lines, folder, own=None, edge=voices["Byte"], runner=ffmpeg or FakeFfmpeg(),
                                        speakers=speakers, voices=voices)), voices


def test_each_line_is_spoken_by_its_speakers_voice_and_words_json_records_who(tmp_path):
    made, voices = render(tmp_path)
    assert voices["Byte"].said == [LINES[0], LINES[2], LINES[4]] and voices["Hacker"].said == [LINES[1], LINES[3]]
    assert made.voice == "edge" and made.speakers == {"Byte": "en-AU-WilliamNeural", "Hacker": "en-US-AriaNeural"}
    data = json.loads((tmp_path / WORDS_JSON).read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["speakers"] == made.speakers
    assert [w["speaker"] for w in data["words"]][:5] == ["Byte"] * 4 + ["Hacker"]
    assert {w["speaker"] for w in data["words"]} == {"Byte", "Hacker"} and len(data["words"]) == sum(
        len(x.split()) for x in LINES)
    starts = [w["start"] for w in data["words"]]
    assert starts == sorted(starts) and (tmp_path / VOICE_WAV).is_file()
    assert not (tmp_path / ".voice-tmp").exists()


def test_one_voice_failing_writes_nothing_and_never_falls_back_to_one_voice(tmp_path):
    voices = {"Byte": VoiceFake("en-AU-WilliamNeural"), "Hacker": VoiceFake("en-US-AriaNeural", fail_on="Please")}
    with pytest.raises(VoiceoverFailed, match="one of the two voices didn't come through"):
        render(tmp_path, voices=voices)
    assert sorted(p.name for p in tmp_path.iterdir()) == []
    assert voices["Byte"].said == [LINES[0], LINES[2]]  # stopped at the failing line, no retry with another voice


def test_a_failure_keeps_an_older_voiceover(tmp_path):
    render(tmp_path)
    before = (tmp_path / VOICE_WAV).read_bytes()
    with pytest.raises(VoiceoverFailed):
        render(tmp_path, voices={"Byte": VoiceFake("en-AU-WilliamNeural", fail_on="Not a"),
                                 "Hacker": VoiceFake("en-US-AriaNeural")})
    assert (tmp_path / VOICE_WAV).read_bytes() == before


@pytest.mark.parametrize("voices, speakers", [
    ({"Byte": VoiceFake("en-AU-WilliamNeural"), "Hacker": VoiceFake("en-AU-WilliamNeural")}, WHO),  # the same voice
    ({"Byte": VoiceFake("en-GB-RyanNeural"), "Hacker": VoiceFake("en-US-AriaNeural")}, WHO),  # ARVEX's own
    ({"Byte": VoiceFake("en-AU-WilliamNeural")}, WHO),  # no voice for Hacker
    ({"Byte": VoiceFake("a"), "Hacker": VoiceFake("b")}, ["Byte"] * 5),  # one speaker is not a dialogue
    ({"Byte": VoiceFake("a"), "Hacker": VoiceFake("b")}, WHO[:3]),  # speakers don't match the lines
])
def test_bad_voices_are_refused_before_any_call(tmp_path, voices, speakers):
    with pytest.raises(VoiceoverFailed):
        render(tmp_path, speakers=speakers, voices=voices)
    assert all(not v.said for v in voices.values()) and list(tmp_path.iterdir()) == []


def test_the_whole_dialogue_has_a_time_limit(tmp_path, monkeypatch):
    from arvex.youtube import voiceover

    monkeypatch.setattr(voiceover, "DIALOGUE_TOTAL_TIMEOUT", 0.05)

    class Slow(VoiceFake):
        async def synthesize_with_words(self, text):
            await asyncio.sleep(1)

    with pytest.raises(VoiceoverFailed, match="ninety seconds"):
        render(tmp_path, voices={"Byte": Slow("a"), "Hacker": Slow("b")})
    assert list(tmp_path.iterdir()) == []


def test_one_voice_shorts_are_unchanged(tmp_path):
    from arvex.youtube.words import read_words

    asyncio.run(render_voiceover(LINES, tmp_path, own=None, edge=VoiceFake("x"), runner=FakeFfmpeg(), prefer="edge"))
    data = json.loads((tmp_path / WORDS_JSON).read_text(encoding="utf-8"))
    assert "speakers" not in data and all("speaker" not in w for w in data["words"])
    assert read_words(tmp_path / WORDS_JSON)


def test_make_the_voiceover_uses_the_profile_voice_and_the_fixed_opponent_voice(tmp_path):
    asked = []

    def edge_for(voice_id):
        asked.append(voice_id)
        return VoiceFake(voice_id)

    skill, _ = make(tmp_path, t6_reply(), edge_for=edge_for)
    say(skill, "write a dialogue Short about phishing with Byte")
    out = say(skill, "make the voiceover")
    assert asked == ["en-AU-WilliamNeural", "en-US-AriaNeural"]  # never Ryan, never the slot's or the clone's voice
    assert out[0].startswith("Voiceover done, sir.") and out[0].endswith("two voices, Byte and the hacker.")
    words = json.loads((latest(tmp_path / "yt") / WORDS_JSON).read_text(encoding="utf-8"))
    assert {w["speaker"] for w in words["words"]} == {"Byte", "Hacker"}


def test_a_failing_voice_is_spoken_and_leaves_no_voiceover(tmp_path):
    skill, _ = make(tmp_path, t6_reply(), edge_for=lambda v: VoiceFake(v, fail_on="x3"))
    say(skill, "write a dialogue Short about phishing with Byte")
    assert say(skill, "make the voiceover") == [
        SAID_VOICE_FAILED.format(reason="one of the two voices didn't come through")]
    assert not (latest(tmp_path / "yt") / VOICE_WAV).exists()


def test_hand_edited_speakers_stop_the_voiceover_cleanly(tmp_path):
    skill, _ = make(tmp_path, t6_reply(), edge_for=lambda v: VoiceFake(v))
    say(skill, "write a dialogue Short about phishing with Byte")
    path = latest(tmp_path / "yt") / "script.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["speakers"] = data["speakers"][:3]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "speakers don't match" in say(skill, "make the voiceover")[0]


# --- captions ------------------------------------------------------------------------------------------------------

def spoken_words():
    words, t = [], 0.0
    for text in LINES:
        for w in text.rstrip(".?").replace(",", "").split():
            words.append(Word(w, t, t + 0.3))
            t += 0.3
        t += 0.3
    return words


def test_t6_captions_are_labelled_and_coloured_per_speaker():
    style, caps = edit.styled_captions("T6", LINES, spoken_words(), WHO)
    assert style == edit.TEMPLATE_STYLES["T1"] and len(caps) == 5
    assert [c.text.split(":")[0] for c in caps] == ["BYTE", "HACKER", "BYTE", "HACKER", "BYTE"]
    assert caps[0].tags.endswith(edit.DIALOGUE_COLOURS[0]) and caps[1].tags.endswith(edit.DIALOGUE_COLOURS[1])
    assert caps[2].tags == caps[0].tags and caps[0].tags != caps[1].tags
    assert caps[0].end == caps[1].start


def test_a_speaker_label_cannot_inject_ass_codes():
    _, caps = edit.styled_captions("T6", LINES, spoken_words(), ["{\\an9}Byte", "Hacker", "Byte", "Hacker", "Byte"])
    assert caps[0].text.startswith("ANBYTE:") and "{" not in caps[0].text and "\\" not in caps[0].text


def test_t6_without_matching_speakers_looks_like_t1():
    assert edit.styled_captions("T6", LINES, spoken_words(), None)[1] == edit.styled_captions(
        "T1", LINES, spoken_words())[1]
    assert edit.styled_captions("T6", LINES, spoken_words(), WHO[:2])[1][0].text.count(":") == 0


def make_t6_folder(tmp_path, speakers=WHO):
    folder = ShortFolder(tmp_path / "2026-10-28-phishing")
    (folder.path / "visuals").mkdir(parents=True)
    (folder.path / "script.json").write_text(json.dumps({
        "hook": LINES[0], "point": LINES[1:-1], "end_line": LINES[-1], "speakers": speakers, "template": "T6"}),
        encoding="utf-8")
    for n in range(1, 6):
        (folder.visuals / f"line-{n}-title.mp4").write_bytes(b"clip")
    words = spoken_words()
    (folder.path / WORDS_JSON).write_text(json.dumps({"version": 1, "seconds": words[-1].end, "words": [
        {"word": w.word, "start": w.start, "end": w.end} for w in words]}), encoding="utf-8")
    (folder.path / VOICE_WAV).write_bytes(b"RIFF")
    return folder


class Runner:
    async def __call__(self, args, timeout):
        with open(args[-1], "wb") as f:
            f.write(b"video")


def test_both_caption_files_carry_the_speaker_name_and_only_the_ass_has_colour(tmp_path):
    folder = make_t6_folder(tmp_path)
    result = asyncio.run(edit.make_short(folder, runner=Runner()))
    ass = (folder.path / edit.CAPTIONS_ASS).read_text(encoding="utf-8")
    srt = (folder.path / edit.CAPTIONS_SRT).read_text(encoding="utf-8")
    assert "BYTE: Got a parcel text" in ass and "BYTE: Got a parcel text" in srt
    assert "HACKER: Click here" in ass and "HACKER: Click here" in srt
    assert edit.DIALOGUE_COLOURS[1] in ass and "\\c&" not in srt and "<font" not in srt
    assert srt.count("-->") == 5  # one line each, not 3-word chunks
    assert not any("speakers" in n for n in result.notes)


def test_mismatched_speakers_fall_back_to_plain_captions_with_a_note(tmp_path):
    folder = make_t6_folder(tmp_path, speakers=WHO[:2])
    result = asyncio.run(edit.make_short(folder, runner=Runner()))
    assert "BYTE:" not in (folder.path / edit.CAPTIONS_ASS).read_text(encoding="utf-8")
    assert any("speakers don't match" in n for n in result.notes)
