"""Nothing goes up without Dilshan's OK on that exact version, and the AI label is always on (#1053).

Fake HTTP, fake token, tmp_path: no network, token, microphone or ffmpeg.
"""

import asyncio
import copy
import json
import os
import re
from datetime import timezone
from pathlib import Path

import pytest

from arvex.skills import SkillContext
from arvex.skills.youtube_review import SAID_REVIEW_AGAIN, YoutubeReviewSkill
from arvex.skills.youtube_upload import SAID_NOT_PUBLIC, SAID_UPLOADING, YoutubeUploadSkill
from arvex.youtube import upload as upload_module
from arvex.youtube.review import REVIEW, Review, approved_shorts, video_hash
from arvex.youtube.upload import (
    AI_NOTE,
    DESCRIPTION_MAX,
    LEAD_TIME,
    NOT_THAT_VIDEO,
    TOO_SOON,
    UPLOADED,
    UPLOADED_LOG,
    UPLOADING,
    VIDEO,
    Upload,
    UploadError,
    gate,
    next_upload,
    ready,
    title_and_description,
    upload,
)

from .fakes import mp4_bytes
from .test_shorts_chain import say_yes, upload_skill
from .test_youtube_review import make_short
from .test_youtube_upload import LOCATION, NOW, TOKEN, FakeHttp, approved_short, skill_for, upload_by_voice

ARVEX = Path(__file__).resolve().parent.parent / "arvex"


def same_size_and_time(folder, data=None):
    """Swap the video's bytes but keep its size and mtime, as a copy that keeps the time would."""
    data = mp4_bytes(fill=b"\x01") if data is None else data
    video = folder.path / VIDEO
    st = video.stat()
    video.write_bytes(data)
    os.utime(video, ns=(st.st_atime_ns, st.st_mtime_ns))


def legacy(folder):
    """`review.json` as approvals were saved before #1053: no video hash."""
    path = folder.path / REVIEW
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("video_sha256")
    st = path.stat()
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


# ---------------------------------------------------------------- the approval holds the video's hash


def test_approval_stores_the_video_hash_and_keeps_the_fingerprint(tmp_path):
    folder = approved_short(tmp_path)
    data = json.loads((folder.path / REVIEW).read_text(encoding="utf-8"))
    assert data["video_sha256"] == video_hash(folder) and len(data["video_sha256"]) == 64
    assert data["fingerprint"] and Review(folder).approved()


def test_one_changed_byte_with_the_same_size_and_time_voids_the_approval(tmp_path):
    folder = approved_short(tmp_path)
    same_size_and_time(folder)
    assert not Review(folder).approved()
    assert approved_shorts(tmp_path) == [] and "review it again" in ready(folder)
    assert next_upload(tmp_path, NOW) is None


def test_an_old_review_without_a_video_hash_is_not_approved(tmp_path):
    folder = approved_short(tmp_path)
    legacy(folder)
    review = Review(folder)
    assert review.status == "approved" and review.needs_rereview() and not review.approved()
    assert "review it again" in ready(folder)


def test_an_unreadable_video_is_not_approved(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)

    def broken(*_):
        raise PermissionError("locked")

    monkeypatch.setattr("arvex.youtube.review.video_hash", broken)
    assert Review(folder).approved() is False


async def test_is_the_short_approved_tells_the_truth_about_the_bytes(tmp_path):
    folder = approved_short(tmp_path)
    skill = YoutubeReviewSkill()
    skill.root = tmp_path
    assert await skill.run(SkillContext(), "status") == "Yes, it's approved and waiting to upload."
    same_size_and_time(folder)
    assert await skill.run(SkillContext(), "status") == \
        "It was approved, but it changed since, so it needs a fresh review."


async def test_is_the_short_approved_asks_for_a_new_review_of_an_old_approval(tmp_path):
    folder = approved_short(tmp_path)
    legacy(folder)
    skill = YoutubeReviewSkill()
    skill.root = tmp_path
    assert await skill.run(SkillContext(), "status") == SAID_REVIEW_AGAIN


def test_upload_the_short_on_an_old_approval_says_review_it_again(tmp_path):
    folder = approved_short(tmp_path)
    legacy(folder)
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    asked, _, _ = upload_by_voice(skill)
    assert len(asked) == 1 and asked[0].startswith("I can't upload") and "review it again" in asked[0]
    assert http.calls == []


# ---------------------------------------------------------------- upload hashes what it sends


async def test_bytes_that_change_after_the_last_check_are_never_sent(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    item = next_upload(tmp_path, NOW)
    same_size_and_time(folder)
    monkeypatch.setattr(upload_module, "ready", lambda folder: None)  # changed right after `ready` said yes
    http = FakeHttp()
    with pytest.raises(UploadError, match=NOT_THAT_VIDEO):
        await upload(item, TOKEN, http, tmp_path, NOW)
    assert http.calls == [] and not (folder.path / UPLOADING).exists()


async def test_a_resumed_upload_checks_the_bytes_too(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    digest = video_hash(folder)
    upload_module._mark_started(folder, LOCATION, NOW.replace(hour=18, minute=0), digest)
    item = next_upload(tmp_path, NOW)
    same_size_and_time(folder)
    monkeypatch.setattr(upload_module, "ready", lambda folder: None)
    http = FakeHttp()
    with pytest.raises(UploadError, match=NOT_THAT_VIDEO):
        await upload(item, TOKEN, http, tmp_path, NOW)
    assert http.calls == []


async def test_a_session_started_for_other_bytes_is_never_finished(tmp_path):
    folder = approved_short(tmp_path)
    upload_module._mark_started(folder, LOCATION + "-old", NOW.replace(hour=18, minute=0), "0" * 64)
    http = FakeHttp()
    assert await upload(next_upload(tmp_path, NOW), TOKEN, http, tmp_path, NOW) == "vid123"
    assert [c[0] for c in http.calls] == ["POST", "PUT"]  # a new upload, not the old session
    assert all(not c[1].endswith("-old") for c in http.calls)


async def test_uploaded_json_records_the_approved_hash(tmp_path):
    folder = approved_short(tmp_path)
    digest = video_hash(folder)
    await upload(next_upload(tmp_path, NOW), TOKEN, FakeHttp(), tmp_path, NOW)
    assert json.loads((folder.path / UPLOADED).read_text())["video_sha256"] == digest
    assert json.loads((tmp_path / UPLOADED_LOG).read_text().splitlines()[0])["video_sha256"] == digest


# ---------------------------------------------------------------- the gate


def good_body(tmp_path):
    approved_short(tmp_path)
    return next_upload(tmp_path, NOW).body()


def break_body(body, field):
    broken = copy.deepcopy(body)
    status, snippet = broken["status"], broken["snippet"]
    if field == "public":
        status["privacyStatus"] = "public"
    elif field == "unlisted":
        status["privacyStatus"] = "unlisted"
    elif field == "no_privacy":
        del status["privacyStatus"]
    elif field == "no_publish_at":
        del status["publishAt"]
    elif field == "bad_publish_at":
        status["publishAt"] = "tomorrow"
    elif field == "too_soon":
        status["publishAt"] = (NOW + LEAD_TIME / 2).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif field == "past":
        status["publishAt"] = "2026-10-27T07:00:00Z"
    elif field == "no_ai_label":
        status["containsSyntheticMedia"] = False
    elif field == "ai_label_missing":
        del status["containsSyntheticMedia"]
    elif field == "made_for_kids":
        status["selfDeclaredMadeForKids"] = True
    elif field == "kids_missing":
        del status["selfDeclaredMadeForKids"]
    elif field == "no_ai_note":
        snippet["description"] = snippet["description"].replace(AI_NOTE, "")
    return broken


FIELDS = ["public", "unlisted", "no_privacy", "no_publish_at", "bad_publish_at", "too_soon", "past",
          "no_ai_label", "ai_label_missing", "made_for_kids", "kids_missing", "no_ai_note"]


def test_the_gate_passes_the_body_upload_builds(tmp_path):
    assert gate(good_body(tmp_path), NOW) is None


@pytest.mark.parametrize("field", FIELDS)
def test_the_gate_refuses_each_broken_field(tmp_path, field):
    assert gate(break_body(good_body(tmp_path), field), NOW)


@pytest.mark.parametrize("field", FIELDS)
async def test_upload_sends_nothing_when_the_gate_refuses(tmp_path, monkeypatch, field):
    folder = approved_short(tmp_path)
    broken = break_body(next_upload(tmp_path, NOW).body(), field)
    monkeypatch.setattr(Upload, "body", lambda self: broken)
    http = FakeHttp()
    with pytest.raises(UploadError):
        await upload(next_upload(tmp_path, NOW), TOKEN, http, tmp_path, NOW)
    assert http.calls == [] and not (folder.path / UPLOADED).exists()


def test_the_gate_uses_no_assert():
    source = Path(upload_module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*assert\b", source, re.M)  # `python -O` drops asserts


async def test_a_resumed_upload_whose_time_is_too_close_is_refused_and_starts_afresh_next_time(tmp_path):
    folder = approved_short(tmp_path)
    upload_module._mark_started(folder, LOCATION, NOW + LEAD_TIME / 2, video_hash(folder))
    item = next_upload(tmp_path, NOW)
    assert item.publish_at == NOW + LEAD_TIME / 2  # a resumed upload keeps its time
    http = FakeHttp()
    with pytest.raises(UploadError, match=TOO_SOON):
        await upload(item, TOKEN, http, tmp_path, NOW)
    assert http.calls == [] and not (folder.path / UPLOADING).exists()
    again = next_upload(tmp_path, NOW)
    assert again.publish_at - NOW >= LEAD_TIME
    assert await upload(again, TOKEN, http, tmp_path, NOW) == "vid123"


def test_a_long_description_keeps_the_ai_note(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-long", hook="word " * 60)
    script = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    script["point"] = ["point " * 49] * 30
    (folder.path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    _, description = title_and_description(folder)
    assert len(description) <= DESCRIPTION_MAX and description.endswith(AI_NOTE)


# ---------------------------------------------------------------- both paths go through the gate


def test_upload_the_short_by_voice_goes_through_the_gate(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    monkeypatch.setattr(Upload, "body", lambda self: {"status": {"privacyStatus": "public"}, "snippet": {}})
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    _, answered, notes = upload_by_voice(skill)
    assert answered == SAID_UPLOADING
    assert notes == ["The upload didn't go through: it wouldn't be private. Nothing is public."]
    assert http.calls == [] and not (folder.path / UPLOADED).exists()


async def test_the_final_ok_yes_goes_through_the_gate(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    monkeypatch.setattr(Upload, "body", lambda self: {"status": {"privacyStatus": "public"}, "snippet": {}})
    http = FakeHttp()
    upload = upload_skill(tmp_path, http)
    skill, ctx, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said == SAID_UPLOADING
    assert ctx.notifier.sent[-1][0] == "The upload didn't go through: it wouldn't be private. Nothing is public."
    assert http.calls == [] and not (folder.path / UPLOADED).exists()


async def test_the_final_ok_yes_refuses_bytes_changed_since_the_approval(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    same_size_and_time(folder)
    http = FakeHttp()
    upload = upload_skill(tmp_path, http)
    _, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    assert "review the Short" in said and http.calls == []


# ---------------------------------------------------------------- "post it now" is turned down


@pytest.mark.parametrize("text", ["post the Short now", "ARVEX, make the Short public", "publish it now",
                                  "post my short right now", "publish the Short", "make it public",
                                  "upload the short publicly", "can you post the short now please"])
def test_going_public_at_once_is_turned_down_and_nothing_is_sent(tmp_path, text):
    approved_short(tmp_path)
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    assert skill.match(text) == "go_public"
    assert asyncio.run(skill.run(SkillContext(), "go_public")) == SAID_NOT_PUBLIC
    assert skill.take_question() is None and http.calls == [] and skill._job is None


@pytest.mark.parametrize("text", ["upload the Short", "upload the Short now", "post my short to YouTube",
                                  "schedule the next Short"])
def test_upload_the_short_keeps_working(tmp_path, text):
    assert YoutubeUploadSkill(root=tmp_path).match(text) == "upload"


def test_a_bare_publish_it_stays_with_the_autopilot(tmp_path):
    assert YoutubeUploadSkill(root=tmp_path).match("publish it") is None
    assert YoutubeUploadSkill(root=tmp_path).match("yes publish it now") is None


# ---------------------------------------------------------------- only upload.py talks to the videos endpoint

UPLOAD_URL_RE = re.compile(r"googleapis\.com/upload/youtube")
VIDEOS_URL_RE = re.compile(r"youtube/v3/videos")
PRIVACY_RE = re.compile(r"""privacyStatus['"]?\]?\s*[:=]\s*(?!['"]private['"])\S""")
PUBLIC_RE = re.compile(r"""['"]public['"]""")


def problems(text: str, read_only_videos: bool = False) -> list[str]:
    found = []
    if UPLOAD_URL_RE.search(text):
        found.append("upload URL")
    if VIDEOS_URL_RE.search(text) and not read_only_videos:
        found.append("videos URL")
    if PRIVACY_RE.search(text):
        found.append("privacyStatus not private")
    if PUBLIC_RE.search(text):
        found.append('"public"')
    return found


@pytest.mark.parametrize("text", [
    'URL = "https://www.googleapis.com/upload/youtube/v3/videos"',
    'url = "https://www.googleapis.com/youtube/v3/videos?part=status"',
    '{"privacyStatus": "unlisted"}',
    "status['privacyStatus'] = privacy",
    'privacy = "public"',
])
def test_the_scan_catches_what_it_looks_for(text):
    assert problems(text)


def test_only_upload_py_talks_to_the_youtube_videos_endpoint():
    found = {}
    for path in sorted(ARVEX.rglob("*.py")):
        rel = path.relative_to(ARVEX).as_posix()
        if rel == "youtube/upload.py":
            continue
        text = path.read_text(encoding="utf-8")
        if rel == "youtube/banners.py":  # the channel banner image (#1061), never a video
            text = text.replace("googleapis.com/upload/youtube/v3/channelBanners/insert", "")
        if rel == "youtube/postcheck.py":  # the post check (#1101) only reads: it compares the live status to "public"
            text = text.replace('status.get("privacyStatus") == "public"', "")
        # analytics.py reads video titles from videos.list with GET only; it never uploads or updates
        read_only = rel == "youtube/analytics.py" and not re.search(r"""['"](?:PUT|POST|PATCH|DELETE)['"]""", text)
        if hits := problems(text, read_only_videos=read_only):
            found[rel] = hits
    assert found == {}
