"""Options A to C (#1052): the pick gate in the review, choose(), change notes, the preview data, safe folders and the
push dedupe. tmp_path only: no network, microphone, API key or ffmpeg."""

import json
import os

import pytest

from arvex.youtube import preview
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import Review, approved_shorts, fingerprint, has_choice, media_matches, options_of
from arvex.youtube.upload import UPLOADED, VIDEO, title_and_description

from .test_youtube_review import make_short, options_for, voice_short


def approve(folder):
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()
    return review


def script(folder):
    return json.loads((folder.path / "script.json").read_text(encoding="utf-8"))


def write_script(folder, data):
    (folder.path / "script.json").write_text(json.dumps(data), encoding="utf-8")


# --- the shape of the options ------------------------------------------------------------------------------------

@pytest.mark.parametrize("options", [
    None, [], {}, {"A": {"hook": "x", "title": "y"}, "B": {"hook": "x", "title": "y"}},
    {**options_for("Hook"), "D": {"hook": "x", "title": "y"}},
    {**options_for("Hook"), "B": {"hook": "", "title": "y"}},
    {**options_for("Hook"), "C": {"hook": "x", "title": ""}},
    {**options_for("Hook"), "C": {"hook": "x", "title": "t" * 61}},
    {**options_for("Hook"), "A": "just text"},
])
def test_missing_or_broken_options_are_none(options):
    assert options_of({"options": options}) is None


def test_whole_options_are_kept():
    assert options_of({"options": options_for("Hook", "t" * 60)})["A"] == {"hook": "Hook", "title": "t" * 60}


# --- the gate: no pick, no approval -----------------------------------------------------------------------------

@pytest.mark.parametrize("choice", [None, "old"])
def test_no_pick_or_an_old_short_cannot_be_approved(tmp_path, choice):
    folder = make_short(tmp_path, "2026-10-28-a", choice=choice)
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert not has_choice(folder)
    assert review.approve() is False and approved_shorts(tmp_path) == []


def test_a_hand_written_approval_without_a_pick_is_no_back_door(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice="old")
    (folder.path / "review.json").write_text(json.dumps(
        {"status": "approved", "fingerprint": fingerprint(folder), "choice": "A"}), encoding="utf-8")
    assert not Review(folder).approved() and approved_shorts(tmp_path) == []


def test_a_hand_edited_hook_that_no_longer_matches_the_pick_is_refused(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    approve(folder)
    assert approved_shorts(tmp_path) == [folder]
    data = script(folder)
    data["hook"] = "A hook nobody picked"
    write_script(folder, data)
    review = Review(folder)
    review.print = fingerprint(folder)  # even with a fresh fingerprint the pick no longer holds
    review.save()
    assert not has_choice(folder) and approved_shorts(tmp_path) == [] and review.approve() is False


# --- choose ------------------------------------------------------------------------------------------------------

def test_choose_copies_the_option_into_the_script_and_saves_the_pick(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    assert preview.waiting(folder)
    assert preview.choose(folder, "B") is False
    data = script(folder)
    assert data["hook"] == data["options"]["B"]["hook"] and data["title"] == data["options"]["B"]["title"]
    saved = json.loads((folder.path / "review.json").read_text())
    assert saved["choice"] == "B" and saved["chosen_at"] and saved["status"] == "draft"
    assert has_choice(folder) and not preview.waiting(folder) and preview.picked(folder) == "B"


def test_picking_again_makes_an_earlier_approval_stale(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    approve(folder)
    assert preview.choose(folder, "C") is True
    assert not Review(folder).approved() and Review(folder).status == "draft" and approved_shorts(tmp_path) == []


def made(folder, video_after=True):
    """The voiceover of the script as it is now, then the video (made after it unless `video_after` is False)."""
    voice_short(folder)
    (folder.path / VIDEO).write_bytes(b"\x00" * 100)
    voiced = (folder.path / "words.json").stat().st_mtime
    shift = 5 if video_after else -5
    os.utime(folder.path / VIDEO, (voiced + shift, voiced + shift))


def test_picking_another_hook_after_the_voiceover_blocks_approval_until_it_is_made_again(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    preview.choose(folder, "A")
    made(folder)  # the autopilot voices and edits option A straight after the draft
    assert media_matches(folder) and preview.preview(folder)["video"] is True
    preview.choose(folder, "B")  # Dilshan taps B on the phone
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert not media_matches(folder) and review.approve() is False and approved_shorts(tmp_path) == []
    data = preview.preview(folder)
    assert data["captions"] is None and data["video"] is False  # no "Picked B" next to A's captions
    made(folder)  # voiced and edited again with B's hook
    assert review.approve() is True and approved_shorts(tmp_path) == [folder]


def test_a_video_older_than_the_voiceover_blocks_approval(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    made(folder, video_after=False)  # voiced again after the edit: the video still has the old voice
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve() is False


def test_an_approval_already_given_goes_stale_when_the_voiceover_no_longer_matches(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    made(folder)
    approve(folder)
    data = script(folder)
    data["hook"] = data["options"]["B"]["hook"]
    data["title"] = data["options"]["B"]["title"]
    write_script(folder, data)
    raw = json.loads((folder.path / "review.json").read_text())
    (folder.path / "review.json").write_text(json.dumps({**raw, "choice": "B", "fingerprint": fingerprint(folder)}))
    assert has_choice(folder) and not Review(folder).approved() and approved_shorts(tmp_path) == []


def test_approve_refuses_when_the_pick_is_not_the_one_reviewed(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    preview.choose(folder, "B")  # a phone tap while the review is open
    assert review.approve("A") is False and approved_shorts(tmp_path) == []
    assert review.approve("B") is True


def test_a_pick_on_an_older_short_keeps_the_newest_one_waiting(tmp_path):
    older = make_short(tmp_path, "2026-10-27-a", choice=None)
    make_short(tmp_path, "2026-10-28-b", choice=None)
    preview.set_waiting(tmp_path, True)
    preview.choose(older, "A")
    assert preview.is_waiting(tmp_path)


def test_an_uploaded_short_cannot_be_picked_again(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    (folder.path / UPLOADED).write_text("{}", encoding="utf-8")
    before = (script(folder), (folder.path / "review.json").read_text())
    with pytest.raises(preview.AlreadyUploaded):
        preview.choose(folder, "C")
    assert (script(folder), (folder.path / "review.json").read_text()) == before


def test_choose_refuses_an_old_short_and_a_bad_letter(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice="old")
    with pytest.raises(preview.NoOptions):
        preview.choose(folder, "A")
    with pytest.raises(ValueError):
        preview.choose(make_short(tmp_path, "2026-10-28-b"), "D")
    assert not (folder.path / "review.json").exists()


def test_saving_an_answer_keeps_the_pick_and_the_notes(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    open_review = Review(folder)  # loaded before the phone tap, as in a review in progress
    preview.choose(folder, "B")
    preview.ask_changes(folder, "Make it funnier", "phone")
    open_review.answer("real_value", True)
    saved = json.loads((folder.path / "review.json").read_text())
    assert saved["choice"] == "B" and saved["changes"][0]["note"] == "Make it funnier"
    assert saved["answers"] == {"real_value": True}


# --- change notes ------------------------------------------------------------------------------------------------

def test_change_notes_are_kept_capped_and_change_nothing_else(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    approve(folder)
    before = script(folder)
    for n in range(7):
        preview.ask_changes(folder, f"note {n}", "voice" if n % 2 else "phone")
    saved = Review(folder)
    assert [c["note"] for c in saved.changes] == [f"note {n}" for n in range(2, 7)]
    assert saved.changes[-1]["from"] == "phone" and script(folder) == before
    with pytest.raises(ValueError):
        preview.ask_changes(folder, "x" * 501, "phone")
    with pytest.raises(ValueError):
        preview.ask_changes(folder, "   ", "phone")


# --- the preview data --------------------------------------------------------------------------------------------

def test_the_preview_is_built_from_the_short_s_own_files(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    data = preview.preview(folder)
    assert data["id"] == "2026-10-28-a" and data["channel"] == "no channel" and data["choice"] is None
    assert data["options"]["B"]["title"] == "Clipboard history" and data["captions"] is None
    assert data["video"] is False and data["credits"][0]["who"] == "Bo" and "AI" in data["ai_label"]
    preview.choose(folder, "A")
    voice_short(folder)
    (folder.path / VIDEO).write_bytes(b"\x00" * 100)
    data = preview.preview(folder)
    assert data["captions"] == "Copy ten things at once" and data["video"] is True and data["choice"] == "A"
    write_script(folder, {**script(folder), "channel": "Byte"})
    assert preview.preview(folder)["channel"] == "Byte"


@pytest.mark.parametrize("bad", ["..", "../x", "/etc", "C:\\x", "2026-10-28-A", "", None, "2026-10-28-missing"])
def test_only_a_real_short_folder_under_the_root_is_found(tmp_path, bad):
    make_short(tmp_path, "2026-10-28-a")
    assert preview.short_folder(tmp_path, bad) is None
    assert preview.short_folder(tmp_path, "2026-10-28-a") == ShortFolder(tmp_path / "2026-10-28-a")


def test_symlinks_are_refused(tmp_path):
    outside = make_short(tmp_path / "elsewhere", "2026-10-28-x")
    (outside.path / VIDEO).write_bytes(b"\x00" * 10)
    root = tmp_path / "shorts"
    folder = make_short(root, "2026-10-28-a")
    try:
        (root / "2026-10-29-link").symlink_to(outside.path, target_is_directory=True)
        (folder.path / VIDEO).symlink_to(outside.path / VIDEO)
    except OSError:
        pytest.skip("this system can't make symlinks")
    assert preview.short_folder(root, "2026-10-29-link") is None
    assert preview.video_file(folder) is None


def test_a_video_over_the_cap_is_not_served(tmp_path, monkeypatch):
    folder = make_short(tmp_path, "2026-10-28-a")
    (folder.path / VIDEO).write_bytes(b"\x00" * 11)
    monkeypatch.setattr(preview, "VIDEO_MAX", 10)
    assert preview.video_file(folder) is None


# --- the upload title --------------------------------------------------------------------------------------------

def test_the_upload_uses_the_picked_title(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    assert title_and_description(folder)[0] == "clipboard history #Shorts"  # no pick yet: the topic, as before
    preview.choose(folder, "C")
    assert title_and_description(folder)[0] == "One shortcut, ten copies #Shorts"


# --- the push ----------------------------------------------------------------------------------------------------

def test_the_push_has_the_channel_topic_and_link_only():
    data = {"topic": "password managers", "hook": "Your password is already leaked", "point": ["Secret line."],
            "channel": "Byte"}
    text = preview.push_text(data, "2026-10-28-password-managers", "pc.tail1234.ts.net")
    assert text == ("Byte Short ready: password managers. Pick A, B or C. "
                    "https://pc.tail1234.ts.net/#short=2026-10-28-password-managers")
    assert "leaked" not in text and "Secret" not in text and "data" not in text
    assert preview.push_text({"topic": "tea"}, "2026-10-28-tea", "") == "Short ready: tea. Pick A, B or C."


def test_the_push_shows_the_question_comment_to_approve():
    data = {"topic": "tea", "hook": "Secret hook line", "question": "  Milk   first or last? "}
    assert preview.push_text(data, "2026-10-28-tea", "") == \
        'Short ready: tea. Question: "Milk first or last?" Pick A, B or C.'
    long = preview.push_text({"topic": "tea", "question": "q" * 500}, "2026-10-28-tea", "")
    assert "q" * preview.QUESTION_MAX in long and "q" * (preview.QUESTION_MAX + 1) not in long
    assert preview.push_text({"topic": "tea", "question": 5}, "2026-10-28-tea", "") == \
        "Short ready: tea. Pick A, B or C."


@pytest.mark.parametrize("host", ["", "evil host", "x/y", "a.ts.net/../", "javascript:alert(1)", "@x.ts.net"])
def test_a_bad_phone_host_gives_no_link(host):
    assert preview.push_link(host, "2026-10-28-tea") == ""


def test_one_push_per_short_in_ten_minutes_even_after_a_restart(tmp_path):
    now = {"t": 1000.0}
    clock = lambda: now["t"]  # noqa: E731
    assert preview.claim_push(tmp_path, "2026-10-28-a", clock) is True
    now["t"] += 599
    assert preview.claim_push(tmp_path, "2026-10-28-a", clock) is False  # read back from pushed.json
    assert preview.claim_push(tmp_path, "2026-10-28-b", clock) is True
    now["t"] += 2
    assert preview.claim_push(tmp_path, "2026-10-28-a", clock) is True


def test_a_broken_pushed_file_counts_as_empty(tmp_path):
    (tmp_path / preview.PUSHED).write_text("{not json", encoding="utf-8")
    assert preview.claim_push(tmp_path, "2026-10-28-a", lambda: 5.0) is True
    assert json.loads((tmp_path / preview.PUSHED).read_text()) == {"2026-10-28-a": 5.0}


def test_review_json_writes_are_atomic(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", choice=None)
    preview.choose(folder, "A")
    assert not any(p.name.endswith(".tmp") for p in folder.path.iterdir())
    assert os.path.getsize(folder.path / "review.json") > 0
