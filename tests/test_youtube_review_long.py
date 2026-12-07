"""The approve step for a long video (#1114): `ReviewKind` LONG, `tools_tested`, the fingerprint and the video hash."""

import json

import pytest

from arvex.youtube.plan import ShortFolder
from arvex.youtube.policy import CHECKLIST, LONG_OWNER_ITEMS, item
from arvex.youtube.review import LONG, SHORT, Review, fingerprint

from .long_helpers import make_script, mp4_bytes
from .test_youtube_review import make_short

QUESTIONS = ["tools_tested", "real_value", "synthetic_label", "honest_title_thumbnail"]


def make_long(root, name="2026-11-02-free-ai-tools", script=None, video=True):
    path = root / name
    path.mkdir(parents=True)
    (path / "script.json").write_text(json.dumps(script or make_script()), encoding="utf-8")
    (path / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    (path / "description.txt").write_text("Title\n\nChapters\n0:00 Intro\n\nMade with AI tools.\n", encoding="utf-8")
    if video:
        (path / "long.mp4").write_bytes(mp4_bytes(400.0))
    return ShortFolder(path)


def answer_all(review, yes=True):
    for owner in review.owner_items():
        review.answer(owner.id, yes)


def test_tools_tested_is_only_in_the_long_list_never_a_short_s():
    assert "tools_tested" not in {i.id for i in CHECKLIST}
    assert [i.id for i in LONG_OWNER_ITEMS] == ["tools_tested"]
    assert item("tools_tested").question == "Did you test every tool in this video yourself?"


def test_a_long_video_asks_four_questions_with_tools_tested_first(tmp_path):
    folder = make_long(tmp_path)
    assert [i.id for i in Review(folder, LONG).owner_items()] == QUESTIONS


def test_a_short_never_asks_tools_tested(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-clip")
    assert "tools_tested" not in [i.id for i in Review(folder, SHORT).owner_items()]
    assert "tools_tested" not in [r.item_id for r in Review(folder).results()]


def test_all_checks_pass_and_all_answers_yes_approves(tmp_path):
    folder = make_long(tmp_path)
    review = Review(folder, LONG)
    assert [r.item_id for r in review.results() if r.passed is True] == [
        "not_repetitive", "licensed_media", "facts_sourced", "content_rules"]
    answer_all(review)
    assert review.approve() is True
    assert Review(folder, LONG).approved() is True


def test_no_approval_while_any_question_is_unanswered_or_no(tmp_path):
    folder = make_long(tmp_path)
    review = Review(folder, LONG)
    for owner in review.owner_items()[:3]:
        review.answer(owner.id, True)
    assert review.approve() is False  # tools_tested... the fourth is waiting
    review.answer("honest_title_thumbnail", False)
    assert review.approve() is False and Review(folder, LONG).approved() is False


def test_saying_no_to_tools_tested_blocks_approval(tmp_path):
    folder = make_long(tmp_path)
    review = Review(folder, LONG)
    answer_all(review)
    review.answer("tools_tested", False)
    assert review.approve() is False


@pytest.mark.parametrize("name, content", [("script.json", None), ("captions.srt", "x"), ("description.txt", "x")])
def test_changing_any_tied_file_makes_the_approval_stale(tmp_path, name, content):
    folder = make_long(tmp_path)
    review = Review(folder, LONG)
    answer_all(review)
    assert review.approve()
    before = fingerprint(folder, LONG)
    path = folder.path / name
    if content is None:
        script = json.loads(path.read_text())
        script["title"] = "Another title"
        path.write_text(json.dumps(script), encoding="utf-8")
    else:
        path.write_text(path.read_text() + content, encoding="utf-8")
    assert fingerprint(folder, LONG) != before
    assert Review(folder, LONG).approved() is False


def test_one_changed_byte_of_the_video_with_the_same_size_makes_it_stale(tmp_path):
    folder = make_long(tmp_path)
    review = Review(folder, LONG)
    answer_all(review)
    assert review.approve()
    video = folder.path / "long.mp4"
    data = bytearray(video.read_bytes())
    data[-1] ^= 0xFF
    stat = video.stat()
    video.write_bytes(bytes(data))
    import os

    os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # same size, same time
    assert Review(folder, LONG).approved() is False


def test_no_video_means_licensed_media_fails_and_nothing_is_approved(tmp_path):
    folder = make_long(tmp_path, video=False)
    review = Review(folder, LONG)
    answer_all(review)
    assert review.approve() is False
    assert [r.passed for r in review.results() if r.item_id == "licensed_media"] == [False]


def test_a_script_with_an_unsourced_fact_or_an_affiliate_claim_fails_its_auto_checks(tmp_path):
    script = make_script()
    script["chapters"][1]["facts"][0]["url"] = "not-a-url"
    script["chapters"][2]["say"] += " Use my link below."
    folder = make_long(tmp_path, script=script)
    by_id = {r.item_id: r for r in Review(folder, LONG).results()}
    assert by_id["facts_sourced"].passed is False and "without a source" in by_id["facts_sourced"].note
    assert by_id["content_rules"].passed is False and "affiliate" in by_id["content_rules"].note
    review = Review(folder, LONG)
    answer_all(review)
    assert review.approve() is False


def test_a_script_with_no_facts_at_all_fails_facts_sourced(tmp_path):
    script = make_script()
    for chapter in script["chapters"]:
        chapter["facts"] = []
    folder = make_long(tmp_path, script=script)
    assert {r.item_id: r for r in Review(folder, LONG).results()}["facts_sourced"].passed is False


def test_a_credit_without_a_licence_fails_licensed_media(tmp_path):
    folder = make_long(tmp_path)
    (folder.path / "credits.json").write_text(json.dumps([{"author": "Bo", "licence": "", "link": ""}]))
    assert {r.item_id: r for r in Review(folder, LONG).results()}["licensed_media"].passed is False


def test_a_foreign_speaker_fails_content_rules(tmp_path):
    script = make_script()
    script["speakers"] = ["Nova", "Mickey"]
    folder = make_long(tmp_path, script=script)
    assert {r.item_id: r for r in Review(folder, LONG).results()}["content_rules"].passed is False


def test_a_video_with_the_same_tools_as_an_earlier_one_is_repetitive(tmp_path):
    make_long(tmp_path, "2026-10-26-older", script=make_script(topic="something else"))
    folder = make_long(tmp_path, "2026-11-02-newer")
    result = {r.item_id: r for r in Review(folder, LONG).results()}["not_repetitive"]
    assert result.passed is False and "2026-10-26-older" in result.note


def test_the_same_topic_is_repetitive_even_with_other_tools(tmp_path):
    make_long(tmp_path, "2026-10-26-older", script=make_script(tools=3))
    folder = make_long(tmp_path, "2026-11-02-newer", script=make_script(tools=10))
    # 3 of 10 tools overlap (0.3), but the topic is the same
    assert {r.item_id: r for r in Review(folder, LONG).results()}["not_repetitive"].passed is False


def test_a_different_topic_and_tools_is_fine(tmp_path):
    other = make_script(topic="5 free browser extensions")
    for chapter in other["chapters"]:
        if chapter["kind"] == "tool":
            chapter["data"]["name"] = "Other " + chapter["data"]["name"]
    other["chapters"] = [c for c in other["chapters"]]
    make_long(tmp_path, "2026-10-26-older", script=other)
    folder = make_long(tmp_path, "2026-11-02-newer")
    assert {r.item_id: r for r in Review(folder, LONG).results()}["not_repetitive"].passed is True


def test_only_the_last_20_earlier_videos_are_compared(tmp_path):
    make_long(tmp_path, "2026-01-01-oldest")
    for n in range(20):
        make_long(tmp_path, f"2026-02-{n + 1:02d}-filler", script=make_script(topic=f"filler {n}", tools=0))
    folder = make_long(tmp_path, "2026-11-02-newer")
    assert {r.item_id: r for r in Review(folder, LONG).results()}["not_repetitive"].passed is True


def test_a_short_s_review_is_unchanged_by_the_new_kind(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-clip")
    review = Review(folder)
    assert review.kind is SHORT and fingerprint(folder) == fingerprint(folder, SHORT)
