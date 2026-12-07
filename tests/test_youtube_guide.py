"""The "comment GUIDE" funnel (#1123): settings, the planned pinned comment, the preview, the upload record, the
post check, and the pure GUIDE sorting and draft checks. No network, Claude or YouTube."""

import datetime as dt
import json
import os

import pytest

from arvex.youtube import postcheck, slots
from arvex.youtube.comments import GUIDE, GUIDE_REPLY, YouTubeComment, check_draft, guide_reply, presort
from arvex.youtube.guide import GUIDE_LINE, planned_comment, with_guide
from arvex.youtube.preview import preview
from arvex.youtube.review import Review
from arvex.youtube.upload import UPLOADED, upload, upload_for, video_channels

from .fakes import mp4_bytes
from .test_youtube_postcheck import NOW, QUESTION, fake, make_short
from .test_youtube_review import make_short as review_short
from .test_youtube_review import voice_short
from .test_youtube_upload import TOKEN, VIDEO, FakeHttp

URL = "https://dilshan.gumroad.com/l/ai-prompt-pack"


def settings_with(root, **guides):
    """Save Shorts settings where each keyword is a channel id -> (url, on)."""
    settings = slots.load(root)
    for channel, (url, on) in guides.items():
        settings.guides[channel] = slots.Guide(url, on)
    slots.save(root, settings)
    return slots.load(root)


# ---- settings ----

def test_an_old_settings_file_without_guide_still_loads_with_no_links(tmp_path):
    (tmp_path / "shorts-settings.json").write_text(json.dumps({"version": 1, "voice": "own", "slots": {}}))
    settings = slots.load(tmp_path / "shorts")
    assert settings.voice == "own"
    assert all(settings.guide(c) == slots.Guide("", True) and settings.guide(c).link is None
               for c in slots.CHANNEL_NAMES)


def test_guide_entries_are_saved_for_every_channel_and_survive_a_reload(tmp_path):
    root = tmp_path / "shorts"
    settings_with(root, nova=(URL, True), byte=("", False))
    data = json.loads((tmp_path / "shorts-settings.json").read_text())
    assert data["guide"] == {"nova": {"url": URL, "on": True}, "byte": {"url": "", "on": False},
                             "revo": {"url": "", "on": True}}
    again = slots.load(root)
    assert again.guide("nova").link == URL and again.guide("byte").on is False and again.guide(None).link is None


@pytest.mark.parametrize("bad", ["http://x.gumroad.com/l/a", "https://x.com/a b", "https://x.com/a?ref=1",
                                 "javascript:alert(1)", "https://x.com/\"><b>", 42, "https://" + "a" * 200 + ".com"])
def test_a_guide_link_that_is_not_a_plain_https_link_is_ignored(tmp_path, bad, caplog):
    (tmp_path / "shorts-settings.json").write_text(json.dumps({"guide": {"nova": {"url": bad, "on": "yes"}}}))
    settings = slots.load(tmp_path / "shorts")
    assert settings.guide("nova") == slots.Guide("", True)  # a non-bool "on" falls back to the default
    assert all(str(bad) not in r.getMessage() for r in caplog.records)


# ---- the planned pinned comment ----

def test_the_guide_line_is_added_only_with_a_link_and_the_funnel_on(tmp_path):
    with_link = slots.ShortsSettings(guides={"byte": slots.Guide(URL, True), "nova": slots.Guide(URL, False),
                                             "revo": slots.Guide("", True)})
    assert with_guide(QUESTION, "byte", with_link) == f"{QUESTION}\n{GUIDE_LINE}"
    assert with_guide(QUESTION, "nova", with_link) == QUESTION  # funnel off
    assert with_guide(QUESTION, "revo", with_link) == QUESTION  # no link: never promise a guide
    assert with_guide(QUESTION, None, with_link) == QUESTION  # no channel
    assert GUIDE_LINE == "Comment GUIDE for the free step-by-step."


def test_planned_comment_reads_the_script_and_the_saved_settings(tmp_path):
    folder, _, _ = make_short(tmp_path / "shorts")
    assert planned_comment(folder) == QUESTION  # no settings file yet: no link
    settings_with(tmp_path / "shorts", byte=(URL, True))
    assert planned_comment(folder) == f"{QUESTION}\n{GUIDE_LINE}"
    other, _, _ = make_short(tmp_path / "shorts", name="2026-11-03-byte-noq", question=None)
    assert planned_comment(other) is None


def test_the_preview_shows_the_full_pinned_comment(tmp_path):
    folder, _, _ = make_short(tmp_path / "shorts")
    assert preview(folder)["pinned_comment"] == QUESTION
    settings_with(tmp_path / "shorts", byte=(URL, True))
    assert preview(folder)["pinned_comment"] == f"{QUESTION}\n{GUIDE_LINE}"


# ---- the upload record and the post check ----

def approved_channel_short(root, channel="byte"):
    folder = review_short(root, "2026-10-28-clipboard")
    script = json.loads((folder.path / "script.json").read_text())
    script |= {"channel": channel, "question": QUESTION}
    (folder.path / "script.json").write_text(json.dumps(script))
    voice_short(folder)
    (folder.path / VIDEO).write_bytes(mp4_bytes())
    past = (folder.path / VIDEO).stat().st_mtime - 60
    os.utime(folder.path / "words.json", (past - 1, past - 1))
    os.utime(folder.path / VIDEO, (past, past))
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()
    return folder


@pytest.mark.parametrize("guides, want", [({"byte": (URL, True)}, f"{QUESTION}\n{GUIDE_LINE}"),
                                          ({"byte": (URL, False)}, QUESTION), ({}, QUESTION)])
async def test_the_upload_records_the_pinned_comment_as_planned(tmp_path, guides, want):
    root = tmp_path / "shorts"  # the settings file sits next to it, inside tmp_path
    folder = approved_channel_short(root)
    settings_with(root, **guides)
    now = dt.datetime(2026, 10, 28, 9, 30, tzinfo=dt.timezone.utc)
    item = upload_for(folder, root, now)
    assert await upload(item, TOKEN, FakeHttp(), root, now) == "vid123"
    assert json.loads((folder.path / UPLOADED).read_text())["comment"] == want
    assert video_channels(root) == {"vid123": "byte"}


async def test_the_post_check_looks_for_the_recorded_comment_and_pushes_it_whole(tmp_path):
    root = tmp_path / "shorts"
    folder, title, description = make_short(root)
    record = json.loads((folder.path / "uploaded.json").read_text())
    planned = f"{QUESTION}\n{GUIDE_LINE}"
    (folder.path / "uploaded.json").write_text(json.dumps(record | {"comment": planned}))
    # the question alone is on the video: the GUIDE line that was planned is missing
    (result,) = await postcheck.check_due(root, fake(title, description, comments=(QUESTION,)), NOW)
    assert [i.id for i in result.failed] == ["question"]
    assert postcheck.push_text(result).endswith(f"Post and pin it in Studio: \"{planned}\"")
    (folder.path / "postcheck.json").unlink()
    # one comment with both lines, as Dilshan pasted it: it matches
    both = f"{QUESTION}\r\n{GUIDE_LINE}"
    (result,) = await postcheck.check_due(root, fake(title, description, comments=(both,)), NOW)
    assert result.result == "ok"


async def test_an_older_upload_without_a_recorded_comment_still_checks_the_question(tmp_path):
    root = tmp_path / "shorts"
    folder, title, description = make_short(root)
    settings_with(root, byte=(URL, True))  # a link added later doesn't change what was planned then
    (result,) = await postcheck.check_due(root, fake(title, description, comments=(QUESTION,)), NOW)
    assert result.result == "ok" and result.question == QUESTION


# ---- sorting and drafts ----

def comment(text):
    return YouTubeComment("c1", "v1", "Tip", "Sam", text, dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc))


@pytest.mark.parametrize("text", ["GUIDE", "guide", "Guide!", " guide 🙏 ", "GUIDE!!! 🔥🔥", "...guide..."])
def test_the_word_guide_is_sorted_in_code(text):
    assert presort(comment(text)) == GUIDE


@pytest.mark.parametrize("text, want", [
    ("guide please, how do I start?", None), ("the guide was great", None), ("guides", None),
    ("GUIDE " + "!" * 40, None), ("guide https://spam.biz", "spam"), ("misguided", None)])
def test_anything_else_is_not_a_guide_request(text, want):
    assert presort(comment(text)) == want


def test_a_guide_draft_allows_only_that_one_link():
    reply = guide_reply(URL)
    assert reply == GUIDE_REPLY.format(url=URL) == f"Here you go: {URL} Enjoy!"
    assert check_draft(reply, URL) == reply
    assert check_draft(reply) is None  # an ordinary draft still allows no link
    assert check_draft(f"Here you go: {URL} and https://spam.biz Enjoy!", URL) is None
    assert check_draft(f"Here you go: {URL} {URL} Enjoy!", URL) is None  # the link once only
    assert check_draft(f"Here you go: {URL}evil Enjoy!", URL) is None  # a longer link is another link
    assert check_draft("Here you go: https://other.gumroad.com/l/x Enjoy!", URL) is None
    assert check_draft(f"Here you go: {URL} email me at a@b.co", URL) is None


def test_video_channels_skips_lines_without_a_known_channel(tmp_path):
    lines = [{"video_id": "v1", "channel": "nova"}, {"video_id": "v2", "channel": None},
             {"video_id": "v3", "channel": "zed"}, {"channel": "byte"}]
    (tmp_path / "uploaded.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
    assert video_channels(tmp_path) == {"v1": "nova"}
    assert video_channels(tmp_path / "missing") == {}
