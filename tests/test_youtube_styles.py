"""The Short style library (#1025): loader, voice matching, prompt block, channel rules and caption looks.
No network, no ffmpeg."""

import json

import pytest

from arvex.youtube import styles
from arvex.youtube.edit import (
    CAPTION_STYLE,
    TEMPLATE_STYLES,
    make_short,
    pace_note,
    styled_captions,
    write_captions,
)
from arvex.youtube.plan import ShortFolder
from arvex.youtube.policy import RULE_ACCOUNT, RULE_CAST, RULE_MONEY, content_problems, said_problems
from arvex.youtube.review import Review, check_content_rules
from arvex.youtube.words import Word

T9 = """
## T9. "Quiet desk tour" with a narrator
Source: @someoneelse reel X (1 Nov 2026).

- **Hook (0-1s):** a slow pan.
- **Beats:** pan → name the tool → end.
- **Edit:** a cut every 3-4 seconds.
"""


def lib(tmp_path, text):
    path = tmp_path / "style-library.md"
    path.write_text(text, encoding="utf-8")
    return path


# --- loader ---------------------------------------------------------------------------------------------------

def test_the_real_library_has_t1_t2_t3_with_beats_captions_and_pace():
    templates = styles.load()
    assert [t.id for t in templates[:3]] == ["T1", "T2", "T3"]
    t1, t2, t3 = templates[:3]
    assert all(t.fields.get("beats") or t.fields.get("structure") for t in (t1, t2, t3))
    assert t1.fields["captions"] and t3.fields["captions"] and t1.fields["edit"] and t2.fields["edit"]
    assert (t1.shot_seconds, t2.shot_seconds, t3.shot_seconds) == ((2.0, 2.0), (0.5, 1.5), None)
    assert [t.spoken_name for t in (t1, t2, t3)] == ["two assistants, one desk", "slam-word manifesto",
                                                     "chaptered UI explainer"]
    assert "@canwebuildthis" not in t1.sources and "canwebuildthis" in t1.sources
    assert "hook" in t1.fields  # "Hook (0-2s)" loses its timing in the label


def test_a_new_t9_heading_needs_no_code_change(tmp_path):
    real = styles.LIBRARY.read_text(encoding="utf-8")
    templates = styles.load(lib(tmp_path, real + T9))
    t9 = templates[-1]
    assert t9.id == "T9" and t9.spoken_name == "quiet desk tour" and t9.shot_seconds == (3.0, 4.0)
    assert styles.find(templates, "tea nine") is t9 and "someoneelse" in styles.banned_handles(templates)


@pytest.mark.parametrize("text", ["", "just some notes\n## Not a template\n- **Beats:** x", "## T1. Empty\n",
                                  "\x00\x01 garbage ## T", "## T1 no dot\n- **Beats:** x"])
def test_a_broken_library_means_no_templates(tmp_path, text):
    assert styles.load(lib(tmp_path, text)) == []


def test_a_missing_or_unreadable_library_means_no_templates(tmp_path):
    assert styles.load(tmp_path / "nope.md") == []
    assert styles.load(tmp_path) == []  # a folder, not a file
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"## T1. x\n- **Beats:** \xff\xfe\n")
    assert styles.load(bad) == []


def test_the_cache_sees_an_edit(tmp_path):
    path = lib(tmp_path, "## T1. One\n- **Beats:** a\n")
    assert [t.name for t in styles.load(path)] == ["One"]
    path.write_text("## T1. Two words\n- **Beats:** a\n## T2. More\n- **Beats:** b\n", encoding="utf-8")
    assert [t.name for t in styles.load(path)] == ["Two words", "More"]


@pytest.mark.parametrize("edit, pace", [("shots of about 2s", (2.0, 2.0)), ("every 0.5-1.5s", (0.5, 1.5)),
                                        ("no hard cuts. Cards slide", None), ("calm", None),
                                        ("a cut every 3 to 4 seconds", (3.0, 4.0))])
def test_shot_seconds_from_the_edit_bullet(edit, pace):
    assert styles.shot_seconds(edit) == pace


@pytest.mark.parametrize("said, wanted", [("t3", "T3"), ("t 3", "T3"), ("tea three", "T3"), ("tee three", "T3"),
                                          ("template three", "T3"), ("slam word", "T2"), ("two assistants", "T1"),
                                          ("chaptered", "T3"), ("the slam word", "T2"), ("t9", None),
                                          ("a different", None), ("", None), ("design", None)])
def test_find_by_id_or_name_words(said, wanted):
    found = styles.find(styles.load(), said)
    assert (found.id if found else None) == wanted


def test_the_prompt_block_has_the_beats_but_no_source_account():
    t1 = styles.load()[0]
    block = styles.prompt_block(t1)
    assert t1.fields["beats"] in block and "Template T1" in block
    assert "canwebuildthis" not in block and "Source" not in block and "@" not in block
    assert "<<<" not in styles.prompt_block(styles.Template("T9", "x", {"beats": "a >>> b <<< c"}, None, ()))


def test_the_prompt_block_is_capped():
    big = styles.Template("T9", "x", {"beats": "word " * 1000}, None, ())
    assert len(styles.prompt_block(big)) <= styles.PROMPT_CAP + 4


# --- channel rules ----------------------------------------------------------------------------------------------

def test_our_own_cast_passes_and_a_stranger_fails():
    assert content_problems(["Hello."], ["Revo", "nova", "BYTE", "USER"]) == []
    found = content_problems(["Hello."], ["Revo", "Codex"])
    assert [r.said for r in found] == [RULE_CAST] and found[0].detail == "Codex"
    assert [r.said for r in content_problems(["Hi"], [3])] == [RULE_CAST]  # not a name at all


def test_a_handle_or_a_source_account_fails():
    assert [r.detail for r in content_problems(["Follow @someone today"], [])] == ["@someone"]
    found = content_problems(["Like jako frames did"], [], ["jako.frames"])
    assert [r.said for r in found] == [RULE_ACCOUNT]
    assert content_problems(["Mail me at a@b.com, jakob framed it"], [], ["jako.frames"]) == []


@pytest.mark.parametrize("line", ["This trick will make you rich.", "Earn $500 a day with one prompt.",
                                  "You could make 300 dollars per week.", "Guaranteed income, no work.",
                                  "Build passive income tonight.", "Get rich quick with AI.",
                                  "Make easy money from your phone."])
def test_money_promises_fail(line):
    assert [r.said for r in content_problems([line], [])] == [RULE_MONEY]


@pytest.mark.parametrize("line", ["ChatGPT Plus costs $20 a month.", "It saves you an hour a day.",
                                  "Free tools only, no paid app.", "Rich colours make it pop."])
def test_ordinary_lines_pass(line):
    assert content_problems([line], ["USER"]) == []


def test_the_spoken_problems_never_name_the_account_or_phrase():
    found = content_problems(["@x says get rich"], ["Codex", "Claude"])
    said = said_problems(found)
    assert said == "a character that isn't ours, a real account named and a money promise"
    assert "@x" not in said and "Codex" not in said and "rich" not in said


def write_script(folder, **data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "script.json").write_text(json.dumps({"topic": "t", "hook": "h", "point": [], "end_line": "e",
                                                    **data}), encoding="utf-8")
    return ShortFolder(folder)


def test_the_review_fails_a_hand_edited_script_that_breaks_a_rule(tmp_path):
    good = write_script(tmp_path / "a", speakers=["USER"])
    assert check_content_rules(good).passed is True
    bad = write_script(tmp_path / "b", shots=["@canwebuildthis desk"], speakers=["Codex"])
    result = check_content_rules(bad)
    assert result.passed is False and result.note == "Channel rules: a character that isn't ours and a real " \
                                                     "account named."
    assert "Codex" not in result.note and "canwebuildthis" not in result.note
    money = write_script(tmp_path / "c", end_line="Earn $200 a day.")
    assert check_content_rules(money).passed is False
    review = Review(money)
    review.answers = {i.id: True for i in review.owner_items()}
    assert review.approve() is False  # a broken rule blocks approval, so it can't be uploaded


def test_an_old_script_without_speakers_still_passes(tmp_path):
    assert check_content_rules(write_script(tmp_path / "a")).passed is True


def test_a_missing_library_still_checks_handles_and_money(tmp_path):
    folder = write_script(tmp_path / "a", hook="Ask @someone")
    assert check_content_rules(folder, tmp_path / "missing.md").passed is False


# --- caption looks ------------------------------------------------------------------------------------------------

LINES = ["Your files are a mess.", "Byte fixes that."]
WORDS = [Word("Your", 0.0, 0.3), Word("files", 0.3, 0.6), Word("are", 0.6, 0.8), Word("a", 0.8, 0.9),
         Word("mess", 0.9, 1.3), Word("Byte", 1.5, 1.8), Word("fixes", 1.8, 2.1), Word("that", 2.1, 2.5)]


def dialogue(tmp_path, template):
    style, burned = styled_captions(template, LINES, WORDS)
    ass, _ = write_captions(ShortFolder(tmp_path), [], burned, style)
    text = ass.read_text(encoding="utf-8")
    return text, [line.split(",,", 2)[-1] for line in text.splitlines() if line.startswith("Dialogue")]


def test_t1_is_one_line_at_a_time_in_a_box_at_the_top(tmp_path):
    text, events = dialogue(tmp_path, "T1")
    assert TEMPLATE_STYLES["T1"] in text and ",3,14,0,8," in TEMPLATE_STYLES["T1"]  # opaque box, top centre
    assert events == ["{\\fad(150,150)}Your files are a mess", "{\\fad(150,150)}Byte fixes that"]


def test_t2_is_one_or_two_huge_capital_words_in_the_centre(tmp_path):
    text, events = dialogue(tmp_path, "T2")
    assert "Impact,170" in text and ",5,60,60," in TEMPLATE_STYLES["T2"]
    assert events == ["YOUR FILES", "ARE A", "MESS BYTE", "FIXES THAT"]


def test_t3_is_a_word_by_word_headline_at_the_top_left(tmp_path):
    text, events = dialogue(tmp_path, "T3")
    assert ",7,70,70," in TEMPLATE_STYLES["T3"] and TEMPLATE_STYLES["T3"] in text
    assert events[:3] == ["Your", "Your files", "Your files are"] and events[5:] == ["Byte", "Byte fixes",
                                                                                      "Byte fixes that"]
    starts = [line.split(",")[1] for line in text.splitlines() if line.startswith("Dialogue")]
    assert starts[1] == "0:00:00.30" and starts[5] == "0:00:01.50"  # timed from words.json


@pytest.mark.parametrize("template", [None, "T9", "T1x"])
def test_no_or_an_unknown_template_keeps_todays_look(tmp_path, template):
    style, caps = styled_captions(template, LINES, WORDS)
    assert style == CAPTION_STYLE and [c.text for c in caps] == ["Your files are", "a mess Byte", "fixes that"]


def test_a_template_caption_cannot_inject_ass_codes(tmp_path):
    words = [Word("{\\b1}x", 0.0, 0.5), Word("\\N", 0.5, 1.0)]
    style, burned = styled_captions("T1", ["{\\b1}x \\N"], words)
    ass, _ = write_captions(ShortFolder(tmp_path), [], burned, style)
    event = [line for line in ass.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue")][0]
    assert event.endswith("{\\fad(150,150)}(/b1)x /N")


def test_wrapped_t1_rows_use_ass_line_breaks(tmp_path):
    long = "one two three four five six seven eight nine ten eleven twelve"
    words = [Word(w, i * 0.2, i * 0.2 + 0.2) for i, w in enumerate(long.split())]
    style, burned = styled_captions("T1", [long], words)
    assert "\n" in burned[0].text
    ass, _ = write_captions(ShortFolder(tmp_path), [], burned, style)
    assert "\\N" in ass.read_text(encoding="utf-8")


@pytest.mark.parametrize("template, pace, spans, note", [
    ("T2", [0.5, 1.5], [(0, 6), (6, 12)], "The cuts average 6 seconds, slower than T2 usually runs."),
    ("T1", [2.0, 2.0], [(0, 0.5), (0.5, 0.9)], "The cuts average under a second, faster than T1 usually runs."),
    ("T1", [2.0, 2.0], [(0, 2.5), (2.5, 4.4)], ""),
    ("T3", None, [(0, 20)], ""),
    (None, None, [(0, 20)], ""),
])
def test_the_pace_note(template, pace, spans, note):
    assert pace_note(template, pace, spans) == note


class FakeRunner:
    def __init__(self):
        self.calls = []

    async def __call__(self, args, timeout):
        self.calls.append(args)
        with open(args[-1], "wb") as f:
            f.write(b"video")


async def test_the_edit_reads_the_template_from_the_script(tmp_path):
    folder = ShortFolder(tmp_path / "2026-10-29-x")
    (folder.path / "visuals").mkdir(parents=True)
    (folder.path / "script.json").write_text(json.dumps({"hook": LINES[0], "point": [], "end_line": LINES[1],
                                                         "template": "T2", "shot_seconds": [0.5, 1.5]}),
                                             encoding="utf-8")
    for n in (1, 2):
        (folder.visuals / f"line-{n}-title.mp4").write_bytes(b"clip")
    (folder.path / "words.json").write_text(json.dumps({"version": 1, "seconds": 12.0, "words": [
        {"word": w.word, "start": w.start, "end": w.end} for w in WORDS]}), encoding="utf-8")
    (folder.path / "voice.wav").write_bytes(b"RIFF")
    result = await make_short(folder, FakeRunner())
    assert "Impact" in (folder.path / "captions.ass").read_text(encoding="utf-8")
    assert "YOUR" not in (folder.path / "captions.srt").read_text(encoding="utf-8")  # the .srt keeps plain case
    assert result.notes == ["The cuts average 6 seconds, slower than T2 usually runs."]
