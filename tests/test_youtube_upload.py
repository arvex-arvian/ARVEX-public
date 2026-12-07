"""Uploading an approved Short: fake HTTP, fake token, tmp_path. No network, token or channel."""

import asyncio
import json
import os
from datetime import date, datetime, time, timedelta, timezone

import pytest

from arvex.skills import Question, SkillContext, discover, run_skill
from arvex.skills import youtube_auth as ya
from arvex.skills.youtube_upload import (
    SAID_ALREADY,
    SAID_AT_THE_PC,
    SAID_DONE,
    SAID_NONE,
    SAID_NOT_CONNECTED,
    SAID_NOT_NOW,
    SAID_PICK_FIRST,
    SAID_UPLOADING,
    NotConnected,
    YoutubeUploadSkill,
    spoken_when,
)
from arvex.tools.base import Tier
from arvex.vault.types import SecretStr
from arvex.youtube.review import Review
from arvex.youtube.upload import (
    AI_NOTE,
    NOT_APPROVED,
    SCOPE,
    UPLOAD_URL,
    UPLOADED,
    UPLOADED_LOG,
    VIDEO,
    UploadError,
    next_slot,
    next_upload,
    ready,
    taken_days,
    title_and_description,
    upload,
)

from .fakes import mp4_bytes
from .test_youtube_review import make_short, voice_short

TZ = timezone(timedelta(hours=11))
NOW = datetime(2026, 10, 28, 9, 30, tzinfo=TZ)  # a Wednesday
TOKEN = SecretStr("ya29.not-a-real-token")
LOCATION = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc"


def approved_short(root, name="2026-10-28-clipboard", video=True, **kw):
    folder = make_short(root, name, **kw)
    if video:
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


class FakeHttp:
    def __init__(self, start=200, finish=(200, {"id": "vid123", "status": {"privacyStatus": "private"}}),
                 location=LOCATION):
        self.calls = []
        self.start = start
        self.finish = finish
        self.location = location

    async def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if method == "POST":
            return self.start, {"Location": self.location}, {}
        return self.finish[0], {}, self.finish[1]


# ---------------------------------------------------------------- the rules


def test_the_body_is_always_private_with_a_publish_time_and_the_ai_label(tmp_path):
    approved_short(tmp_path)
    item = next_upload(tmp_path, NOW)
    status = item.body()["status"]
    assert status["privacyStatus"] == "private" and status["publishAt"] == "2026-10-28T07:00:00Z"  # 6 PM AEDT
    assert status["containsSyntheticMedia"] is True and status["selfDeclaredMadeForKids"] is False
    assert item.title == "clipboard history #Shorts"
    assert AI_NOTE in item.description and "https://support.microsoft.com/x" in item.description
    assert "video by Bo on Pexels" in item.description


def test_title_and_description_strip_angle_brackets_and_fit(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-x", topic="<b>" + "word " * 40, hook="Hook <script>")
    title, description = title_and_description(folder)
    assert "<" not in title + description and len(title) <= 100 and title.endswith("#Shorts")


@pytest.mark.parametrize("now, taken, want", [
    (NOW, set(), datetime(2026, 10, 28, 18, 0, tzinfo=TZ)),
    (NOW.replace(hour=17, minute=30), set(), datetime(2026, 10, 29, 18, 0, tzinfo=TZ)),  # under an hour away
    (NOW, {date(2026, 10, 28), date(2026, 10, 29)}, datetime(2026, 10, 30, 18, 0, tzinfo=TZ)),
])
def test_next_slot(now, taken, want):
    assert next_slot(now, taken) == want


def test_not_approved_or_changed_or_no_video_is_never_ready(tmp_path):
    draft = make_short(tmp_path, "2026-10-27-draft")
    (draft.path / VIDEO).write_bytes(b"v")
    assert "isn't approved" in ready(draft)
    novideo = approved_short(tmp_path, "2026-10-28-novideo", video=False, hook="Another hook entirely", topic="b")
    assert ready(novideo) == "the video isn't made yet"
    changed = approved_short(tmp_path, "2026-10-29-changed", hook="Third hook words here", topic="c")
    (changed.path / "script.json").write_text(json.dumps({"topic": "edited"}), encoding="utf-8")
    assert "isn't approved" in ready(changed)
    assert next_upload(tmp_path, NOW) is None


def test_a_video_edited_after_approval_needs_a_new_review(tmp_path):
    folder = approved_short(tmp_path)
    future = (folder.path / "review.json").stat().st_mtime + 60
    os.utime(folder.path / VIDEO, (future, future))
    assert "changed after you approved" in ready(folder)


async def test_upload_sends_the_file_and_records_it_once(tmp_path):
    folder = approved_short(tmp_path)
    item = next_upload(tmp_path, NOW)
    http = FakeHttp()
    assert await upload(item, TOKEN, http, tmp_path, NOW) == "vid123"
    (m1, url1, h1, body1), (m2, url2, h2, body2) = http.calls
    assert m1 == "POST" and url1.startswith(UPLOAD_URL + "?uploadType=resumable") and body1 == item.body()
    assert h1["Authorization"] == "Bearer ya29.not-a-real-token" and h1["X-Upload-Content-Length"] == "1000"
    assert m2 == "PUT" and url2 == LOCATION and body2 == mp4_bytes()
    record = json.loads((folder.path / UPLOADED).read_text())
    assert record["video_id"] == "vid123" and record["publish_at"].startswith("2026-10-28T18:00")
    assert record["title"] == item.title and record["description"] == item.description  # the post check (#1101)
    assert taken_days(tmp_path) == {date(2026, 10, 28)}
    assert ready(folder) == "it's already uploaded" and next_upload(tmp_path, NOW) is None
    with pytest.raises(UploadError, match="already uploaded"):
        await upload(item, TOKEN, http, tmp_path, NOW)


async def test_the_next_short_goes_out_on_the_next_free_day(tmp_path):
    approved_short(tmp_path)
    approved_short(tmp_path, "2026-10-29-two", hook="Something else entirely new", topic="other")
    await upload(next_upload(tmp_path, NOW), TOKEN, FakeHttp(), tmp_path, NOW)
    second = next_upload(tmp_path, NOW)
    assert second.folder.path.name == "2026-10-29-two"
    assert second.publish_at == datetime(2026, 10, 29, 18, 0, tzinfo=TZ)


@pytest.mark.parametrize("http, match", [
    (FakeHttp(start=403), "didn't start"),
    (FakeHttp(location="https://evil.example/upload"), "didn't start"),
    (FakeHttp(finish=(500, {})), "didn't finish"),
    (FakeHttp(finish=(200, {"no": "id"})), "didn't finish"),
])
async def test_youtube_trouble_records_nothing(tmp_path, http, match):
    folder = approved_short(tmp_path)
    with pytest.raises(UploadError, match=match):
        await upload(next_upload(tmp_path, NOW), TOKEN, http, tmp_path, NOW)
    assert not (folder.path / UPLOADED).exists() and not (tmp_path / UPLOADED_LOG).exists()


def test_the_youtube_sign_in_asks_for_upload():
    assert SCOPE in ya.SCOPES
    assert "https://www.googleapis.com/auth/youtube" not in ya.SCOPES  # never the full-channel scope


# ---------------------------------------------------------------- by voice


class Clock:
    def __init__(self):
        self.mono = 0.0


def skill_for(tmp_path, http=None, token_error=None):
    clock = Clock()

    async def token():
        if token_error:
            raise token_error
        return TOKEN

    skill = YoutubeUploadSkill(root=tmp_path, http=http or FakeHttp(), token=token, clock=lambda: NOW,
                               monotonic=lambda: clock.mono)
    skill.setup(SkillContext())
    return skill, clock


def say(skill, text, ctx=None):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, ctx or SkillContext(), request)]

    return asyncio.run(go())


def answer(skill, yes):
    question = skill.take_question()
    assert isinstance(question, Question)
    return asyncio.run(question.answer(yes))


def test_found_automatically():
    assert any(c.__name__ == "YoutubeUploadSkill" for c in discover())


@pytest.mark.parametrize("text", ["upload the Short", "ARVEX, upload the approved short", "schedule the next Short",
                                  "post my short to YouTube"])
def test_upload_phrases(tmp_path, text):
    assert YoutubeUploadSkill(root=tmp_path).match(text) == "upload"


@pytest.mark.parametrize("text", ["upload the photos", "write a Short about cats", "review the Short"])
def test_other_phrases(tmp_path, text):
    assert YoutubeUploadSkill(root=tmp_path).match(text) is None


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, *args, **kwargs):
        self.said.append(text)


def upload_by_voice(skill, ctx=None, yes=True):
    """Ask, answer, and wait for the background upload, all in one event loop. Returns (asked, answered, notes)."""
    ctx = ctx or SkillContext(notifier=FakeNotifier())

    async def go():
        request = skill.match("upload the Short")
        asked = [p async for p in run_skill(skill, ctx, request)]
        question = skill.take_question()
        answered = await asyncio.wait_for(question.answer(yes), 5.0) if question else None
        if skill._job is not None:
            await skill._job
        return asked, answered, ctx.notifier.said

    return asyncio.run(go())


def test_ask_then_a_yes_uploads_in_the_background(tmp_path):
    folder = approved_short(tmp_path).path
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    asked, answered, notes = upload_by_voice(skill)
    assert asked == ["Ready to upload clipboard history as private. YouTube makes it public today at 6 PM. Upload it?"]
    assert answered == SAID_UPLOADING  # the yes returns at once; the upload doesn't run inside it
    assert notes == [SAID_DONE.format(when="today at 6 PM")]
    assert [c[0] for c in http.calls] == ["POST", "PUT"]
    assert (folder / "uploaded.json").is_file() and not (folder / "uploading.json").exists()


def test_nothing_goes_out_before_the_yes(tmp_path):
    approved_short(tmp_path)
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http)
    say(skill, "upload the Short")
    assert http.calls == []


def test_a_second_yes_while_uploading_does_not_upload_again(tmp_path):
    approved_short(tmp_path)
    class SlowHttp(FakeHttp):
        async def __call__(self, method, url, headers, body):
            if method == "PUT":
                await self.release.wait()
            return await super().__call__(method, url, headers, body)

    http = SlowHttp()
    skill, _ = skill_for(tmp_path, http)
    ctx = SkillContext(notifier=FakeNotifier())

    async def go():
        http.release = asyncio.Event()
        request = skill.match("upload the Short")
        [p async for p in run_skill(skill, ctx, request)]
        first = await skill.take_question().answer(True)
        await asyncio.sleep(0)
        [p async for p in run_skill(skill, ctx, request)]
        second = skill.take_question()
        second_line = await second.answer(True) if second else None
        http.release.set()
        await skill._job
        return first, second_line

    first, second_line = asyncio.run(go())
    assert first == SAID_UPLOADING
    assert second_line in (SAID_ALREADY, None)
    assert [c[0] for c in http.calls] == ["POST", "PUT"]


def test_upload_is_voice_locked_and_reads_the_speaker(tmp_path):
    skill = YoutubeUploadSkill(root=tmp_path)
    assert skill.tier_for("upload") is Tier.CONFIRM
    assert skill.tier_for("queue") is Tier.SAFE
    assert skill.needs_speaker is True


def test_a_stopped_upload_is_finished_not_sent_again(tmp_path):
    folder = approved_short(tmp_path)

    class DropsMidway(FakeHttp):
        async def __call__(self, method, url, headers, body):
            self.calls.append((method, url, headers, body))
            if method == "POST":
                return 200, {"Location": self.location}, {}
            if self.drop:
                raise UploadError("I couldn't reach YouTube (ClientError)")
            if headers.get("Content-Range", "").startswith("bytes */"):
                return 308, {"Range": "bytes=0-3"}, {}
            return 200, {}, {"id": "vid123"}

    http = DropsMidway()
    http.drop = True
    skill, _ = skill_for(tmp_path, http)
    _, _, notes = upload_by_voice(skill)
    assert notes[0].startswith("The upload didn't go through")
    marker = folder.path / "uploading.json"
    assert marker.is_file()  # the session is kept for the next try
    http.drop = False
    http.calls.clear()
    _, _, notes = upload_by_voice(skill)
    assert notes == [SAID_DONE.format(when="today at 6 PM")]
    methods = [(c[0], c[2].get("Content-Range", "")) for c in http.calls]
    assert "POST" not in [m for m, _ in methods]  # the same session is finished, no second video
    assert methods[0][1].startswith("bytes */") and methods[1][1].startswith("bytes 4-")
    assert not marker.exists()


def test_an_expired_session_starts_a_new_upload(tmp_path):
    approved_short(tmp_path)

    class Expired(FakeHttp):
        async def __call__(self, method, url, headers, body):
            self.calls.append((method, url, headers, body))
            if method == "POST":
                return 200, {"Location": self.location}, {}
            if headers.get("Content-Range", "").startswith("bytes */"):
                return 404, {}, {}
            if self.fail_put:
                self.fail_put = False
                return 503, {}, {}
            return 200, {}, {"id": "vid9"}

    http = Expired()
    http.fail_put = True
    skill, _ = skill_for(tmp_path, http)
    upload_by_voice(skill)  # a 503 keeps the session for next time
    http.calls.clear()
    _, _, notes = upload_by_voice(skill)
    assert notes == [SAID_DONE.format(when="today at 6 PM")]
    assert [c[0] for c in http.calls] == ["PUT", "POST", "PUT"]


def test_a_no_or_a_late_yes_uploads_nothing(tmp_path):
    approved_short(tmp_path)
    http = FakeHttp()
    skill, clock = skill_for(tmp_path, http)
    say(skill, "upload the Short")
    assert answer(skill, False) == SAID_NOT_NOW
    say(skill, "upload the Short")
    clock.mono = 500.0
    assert answer(skill, True) == SAID_NOT_NOW
    assert http.calls == []


def test_not_connected_for_uploads(tmp_path):
    approved_short(tmp_path)
    skill, _ = skill_for(tmp_path, token_error=NotConnected("not connected for uploads"))
    _, answered, notes = upload_by_voice(skill)
    assert answered == SAID_UPLOADING and notes == [SAID_NOT_CONNECTED]


def test_nothing_approved(tmp_path):
    skill, _ = skill_for(tmp_path)
    assert say(skill, "upload the Short") == [SAID_NONE]
    make_short(tmp_path, "2026-10-28-draft")  # picked (so review.json exists) but never approved
    assert say(skill, "upload the Short") == [f"I can't upload the latest Short: {NOT_APPROVED}."]
    assert skill.take_question() is None


@pytest.mark.parametrize("choice", [None, "old"])
def test_no_pick_or_an_old_short_without_options_is_refused(tmp_path, choice):
    make_short(tmp_path, "2026-10-28-draft", choice=choice)
    http = FakeHttp()
    skill, _ = skill_for(tmp_path, http=http)
    assert say(skill, "upload the Short") == [SAID_PICK_FIRST]
    assert skill.take_question() is None and http.calls == []
    assert next_upload(tmp_path, NOW) is None


def test_says_why_the_latest_short_cannot_go(tmp_path):
    approved_short(tmp_path, video=False)
    skill, _ = skill_for(tmp_path)
    assert say(skill, "upload the Short") == ["I can't upload the latest Short: the video isn't made yet."]


def test_never_from_the_phone(tmp_path):
    from types import SimpleNamespace

    approved_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    ctx = SkillContext(speaker=SimpleNamespace(trigger="remote"))
    assert say(skill, "upload the Short", ctx) == [SAID_AT_THE_PC]


def test_queue_question(tmp_path):
    approved_short(tmp_path)
    skill, _ = skill_for(tmp_path)
    assert say(skill, "what's ready to upload?") == [
        "1 approved Short ready. The next goes public today at 6 PM if you upload it now."]


def test_spoken_when():
    assert spoken_when(datetime(2026, 10, 30, 18, 30, tzinfo=TZ), NOW) == "on Friday at 6:30 PM"
    assert spoken_when(datetime(2026, 10, 29, 9, 0, tzinfo=TZ), NOW) == "tomorrow at 9 AM"


def test_publish_time_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_YOUTUBE_PUBLISH_TIME", "19:30")
    skill, _ = skill_for(tmp_path)
    assert skill.at == time(19, 30)
