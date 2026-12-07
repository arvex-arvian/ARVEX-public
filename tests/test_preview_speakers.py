"""Who says each line on the phone preview of a T6 dialogue Short (#1108): `dialogue.preview_speakers`, the
`script.speakers` it adds to `preview()`, and the page showing them as text (tests/preview_speakers_harness.js).
tmp_path and a fake draft only: no network, ffmpeg or API key."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR
from arvex.youtube import dialogue, preview
from arvex.youtube.plan import ShortFolder
from tests.test_shorts_dialogue import WHO, make, make_t6_folder, say, t6_reply
from tests.test_skill_shorts import latest
from tests.test_youtube_review import make_short

T6 = {"hook": "Got a parcel text?", "point": ["Click here.", "No thanks."], "end_line": "Stay safe.",
      "speakers": ["Byte", "Hacker", "Byte", "Byte"], "template": "T6"}


def test_a_dialogue_gets_one_label_per_shown_line():
    assert dialogue.preview_speakers(T6) == ["BYTE", "HACKER", "BYTE", "BYTE"]


@pytest.mark.parametrize("change", [
    {"template": "T1"}, {"template": None}, {"speakers": None}, {"speakers": ["Byte", "Hacker", "Byte"]},
    {"speakers": ["Byte", "Hacker", "", "Byte"]}, {"speakers": ["Byte", "Hacker", "Byte", "<>"]},
    {"point": ["Click here.", ""]},  # the page shows a blank line the speakers can't be matched to
])
def test_anything_but_a_matching_dialogue_has_no_labels(change):
    assert dialogue.preview_speakers({**T6, **change}) is None


def test_the_preview_of_a_dialogue_carries_its_speakers(tmp_path):
    shown = preview.preview(make_t6_folder(tmp_path))["script"]
    assert shown["speakers"] == ["BYTE", "HACKER", "BYTE", "HACKER", "BYTE"]
    assert len(shown["speakers"]) == len([shown["hook"], *shown["point"], shown["end_line"]])


def test_mismatched_speakers_and_plain_shorts_preview_as_before(tmp_path):
    assert preview.preview(make_t6_folder(tmp_path / "a", speakers=WHO[:2]))["script"]["speakers"] is None
    plain = preview.preview(make_short(tmp_path, "2026-10-28-a"))["script"]
    assert plain["speakers"] is None and set(plain) == {"hook", "point", "end_line", "speakers"}


def test_after_a_pick_the_new_hook_is_still_the_main_characters(tmp_path):
    skill, _ = make(tmp_path, t6_reply())
    say(skill, "write a dialogue Short about phishing with Byte")
    folder = ShortFolder(latest(tmp_path / "yt"))
    preview.choose(folder, "B")
    shown = preview.preview(folder)["script"]
    assert shown["hook"] != "Got a parcel text?" and shown["speakers"][0] == "BYTE"
    assert shown["speakers"] == ["BYTE", "HACKER"] * 4


def test_the_page_shows_labels_as_text_and_bare_lines_without_them():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("preview_speakers_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "preview.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=30, check=True)
    shown = json.loads(done.stdout)
    labelled = shown["labelled"]
    assert [row["kids"] for row in labelled] == [
        [["b", "BYTE:"], ["span", " Got a parcel text?"]], [["b", "<b>:"], ["span", " <i>Click</i>"]],
        [["b", "BYTE:"], ["span", " Stay safe."]]]
    assert all(row["text"] == "" for row in labelled)  # nothing set as one string over the children
    for bare in (shown["none"], shown["short"]):
        assert bare == [{"text": "Got a parcel text?", "kids": []}, {"text": "<i>Click</i>", "kids": []},
                        {"text": "Stay safe.", "kids": []}]
