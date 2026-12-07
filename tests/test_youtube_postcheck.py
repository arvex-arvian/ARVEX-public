"""The post-upload check (#1101): a fake YouTube, tmp_path, a fake clock. No network, token or channel."""

import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.routine import NotBuiltYet
from arvex.skills import SkillContext, discover
from arvex.skills.youtube_postcheck import SAID_NOT_CONNECTED, YoutubePostcheckSkill
from arvex.vault.types import SecretStr
from arvex.youtube import postcheck
from arvex.youtube.analytics import YouTubeNotConnected, YouTubeUnreachable
from arvex.youtube.plan import ShortFolder
from arvex.youtube.postcheck import FakeLiveVideos, GoogleLiveVideos
from arvex.youtube.upload import title_and_description

QUESTION = "Which password do you reuse the most?"
PUBLISH = datetime(2026, 11, 4, 8, 0, tzinfo=timezone.utc)
NOW = PUBLISH + timedelta(hours=2)
TOKEN = "ya29.SECRET-TOKEN-VALUE"


def make_short(root, name="2026-11-03-byte-password", channel="byte", question=QUESTION, video_id="vid1",
               save_text=True, publish=PUBLISH):
    folder = root / name
    folder.mkdir(parents=True)
    script = {"topic": "Password leaked", "hook": "Your password is out.", "point": ["Change it today."],
              "channel": channel}
    if question is not None:
        script["question"] = question
    (folder / "script.json").write_text(json.dumps(script), encoding="utf-8")
    title, description = title_and_description(ShortFolder(folder))
    record = {"video_id": video_id, "publish_at": publish.isoformat(timespec="minutes"), "channel": channel}
    if save_text:
        record |= {"title": title, "description": description}
    (folder / "uploaded.json").write_text(json.dumps(record), encoding="utf-8")
    return ShortFolder(folder), title, description


def live_for(title, description, **changes):
    live = {"id": "vid1", "snippet": {"title": title, "description": description, "channelId": "UC1",
                                      "publishedAt": PUBLISH.strftime("%Y-%m-%dT%H:%M:%SZ")},
            "status": {"privacyStatus": "public", "containsSyntheticMedia": True}}
    for path, value in changes.items():
        section, key = path.split("__")
        live[section][key] = value
    return live


def fake(title, description, comments=(QUESTION,), **changes):
    return FakeLiveVideos({"vid1": live_for(title, description, **changes)}, {"vid1": list(comments)})


async def failed_ids(tmp_path, client):
    results = await postcheck.check_due(tmp_path, client, NOW)
    assert len(results) == 1
    return {i.id for i in results[0].failed}


async def test_all_ok_is_saved_and_never_checked_again(tmp_path):
    folder, title, description = make_short(tmp_path)
    client = fake(title, description)
    (result,) = await postcheck.check_due(tmp_path, client, NOW)
    assert result.result == "ok" and not result.failed and result.fresh
    assert json.loads((folder.path / "postcheck.json").read_text())["result"] == "ok"
    calls = len(client.calls)
    again = await postcheck.check_due(tmp_path, client, NOW + timedelta(hours=1))
    assert again[0].result == "ok" and not again[0].fresh and len(client.calls) == calls


async def test_not_due_before_the_publish_time_has_passed(tmp_path):
    _, title, description = make_short(tmp_path)
    client = fake(title, description)
    assert await postcheck.check_due(tmp_path, client, PUBLISH + timedelta(minutes=10)) == []
    assert client.calls == []


@pytest.mark.parametrize("change,comments,expected", [
    ({"snippet__title": "Something else #Shorts"}, (QUESTION,), "title"),
    ({"status__privacyStatus": "private"}, (QUESTION,), "visibility"),
    ({"snippet__publishedAt": "2026-11-04T09:00:00Z"}, (QUESTION,), "on_time"),
    ({"status__containsSyntheticMedia": False}, (QUESTION,), "ai_label"),
    ({}, (), "question"),
    ({}, ("Nice video",), "question"),
])
async def test_each_check_fails_on_its_own(tmp_path, change, comments, expected):
    _, title, description = make_short(tmp_path)
    assert await failed_ids(tmp_path, fake(title, description, comments, **change)) == {expected}


async def test_a_missing_synthetic_flag_is_a_failure(tmp_path):
    _, title, description = make_short(tmp_path)
    client = fake(title, description)
    del client.videos["vid1"]["status"]["containsSyntheticMedia"]
    assert await failed_ids(tmp_path, client) == {"ai_label"}


async def test_missing_description_lines_and_hashtags_fail(tmp_path):
    _, title, description = make_short(tmp_path)
    client = fake(title.replace(" #Shorts", ""), description.replace("Change it today.", ""))
    client.videos["vid1"]["snippet"]["title"] = title.replace(" #Shorts", "")
    assert await failed_ids(tmp_path, client) == {"title", "hashtags", "description"}


async def test_affiliate_text_that_was_not_approved_fails(tmp_path):
    _, title, description = make_short(tmp_path)
    live_description = description + "\nBuy with my affiliate link: https://example.com/x"
    assert await failed_ids(tmp_path, fake(title, live_description)) == {"affiliate"}


async def test_no_approved_question_is_a_failure_not_a_pass(tmp_path):
    _, title, description = make_short(tmp_path, question=None)
    assert await failed_ids(tmp_path, fake(title, description)) == {"question"}


async def test_a_cut_plans_its_full_video_line_as_the_comment(tmp_path, monkeypatch):
    folder, _, _ = make_short(tmp_path, question=None)
    monkeypatch.setattr(postcheck, "full_video", lambda f: ("https://youtu.be/abcdefghijk", None))
    assert postcheck.planned(folder).question == "Full video: https://youtu.be/abcdefghijk"


async def test_older_uploads_without_saved_text_are_rebuilt(tmp_path):
    _, title, description = make_short(tmp_path, save_text=False)
    (result,) = await postcheck.check_due(tmp_path, fake(title, description), NOW)
    assert result.result == "ok"


async def test_no_plan_is_a_failure(tmp_path):
    folder, title, description = make_short(tmp_path, save_text=False)
    (folder.path / "script.json").write_text("{}", encoding="utf-8")
    (result,) = await postcheck.check_due(tmp_path, fake(title, description), NOW)
    assert result.result == "failed" and [i.id for i in result.failed] == ["plan"]


async def test_a_video_youtube_does_not_have_fails(tmp_path):
    make_short(tmp_path)
    assert await failed_ids(tmp_path, FakeLiveVideos()) == {"video"}


async def test_unreachable_is_retried_next_run_and_not_failed(tmp_path):
    folder, title, description = make_short(tmp_path)
    (result,) = await postcheck.check_due(tmp_path, FakeLiveVideos(error=YouTubeUnreachable("x")), NOW)
    assert result.result == "unreached" and result.note == "couldn't reach YouTube"
    assert json.loads((folder.path / "postcheck.json").read_text())["result"] == "unreached"
    (later,) = await postcheck.check_due(tmp_path, fake(title, description), NOW + timedelta(hours=1))
    assert later.result == "ok"


async def test_sign_in_expired_says_sign_in_again_and_stops_calling(tmp_path):
    make_short(tmp_path)
    make_short(tmp_path, name="2026-11-03-nova", channel="nova", video_id="vid2")
    client = FakeLiveVideos(error=YouTubeNotConnected("expired"))
    results = await postcheck.check_due(tmp_path, client, NOW)
    assert [r.note for r in results] == ["sign in again"] * 2
    assert len(client.calls) == 1  # the second Short got no call


async def test_a_failed_short_is_checked_again_and_turns_ok_after_a_fix(tmp_path):
    _, title, description = make_short(tmp_path)
    assert await failed_ids(tmp_path, fake(title, description, comments=())) == {"question"}
    (fixed,) = await postcheck.check_due(tmp_path, fake(title, description), NOW + timedelta(hours=1))
    assert fixed.result == "ok"


@pytest.mark.parametrize("error,note", [(YouTubeUnreachable("x"), "couldn't reach YouTube"),
                                        (YouTubeNotConnected("x"), "sign in again")])
async def test_a_youtube_error_keeps_a_saved_failure(tmp_path, error, note):
    folder, title, description = make_short(tmp_path)
    await failed_ids(tmp_path, fake(title, description, comments=()))
    (kept,) = await postcheck.check_due(tmp_path, FakeLiveVideos(error=error), NOW + timedelta(hours=1))
    assert kept.result == "failed" and [i.id for i in kept.failed] == ["question"] and kept.note == note
    saved = json.loads((folder.path / "postcheck.json").read_text())
    assert saved["result"] == "failed" and saved["note"] == note and saved["items"]
    (fixed,) = await postcheck.check_due(tmp_path, fake(title, description), NOW + timedelta(hours=2))
    assert fixed.result == "ok" and fixed.note == ""


async def test_a_second_short_after_the_error_keeps_its_saved_failure_too(tmp_path):
    _, title, description = make_short(tmp_path)
    make_short(tmp_path, name="2026-11-04-nova", channel="nova", video_id="vid2")
    client = fake(title, description, comments=())
    client.videos["vid2"] = live_for(title, description)
    await postcheck.check_due(tmp_path, client, NOW)
    results = await postcheck.check_due(tmp_path, FakeLiveVideos(error=YouTubeUnreachable("x")), NOW)
    assert [r.result for r in results] == ["failed", "failed"]
    assert all(r.failed for r in results)


async def test_a_failed_short_is_given_up_after_48_hours(tmp_path):
    _, title, description = make_short(tmp_path)
    await failed_ids(tmp_path, fake(title, description, comments=()))
    client = fake(title, description)
    assert await postcheck.check_due(tmp_path, client, PUBLISH + timedelta(hours=50)) == []
    assert client.calls == []


async def test_a_vanished_video_never_crashes_a_failed_item_read(tmp_path):
    folder, _, _ = make_short(tmp_path)
    (folder.path / "postcheck.json").write_text("not json", encoding="utf-8")
    assert await failed_ids(tmp_path, FakeLiveVideos()) == {"video"}


def test_summary_line_counts_and_names_only(tmp_path):
    def result(name, channel, kind, items=(), note=""):
        return postcheck.Result(name, channel, "Title", PUBLISH, kind, items, note)

    bad = (postcheck.Item("question", False, "x"),)
    results = [result("a", "nova", "ok"), result("b", "revo", "ok"), result("c", "nova", "ok"),
               result("d", "byte", "failed", bad)]
    assert postcheck.summary_line(results) == "post check: 3 OK, 1 needs you (Byte: no question comment)"
    assert postcheck.summary_line([result("a", "nova", "ok")]) == "post check: 1 OK"
    assert postcheck.summary_line([result("a", "nova", "unreached", note="sign in again")]) == \
        "post check: 1 not checked, sign in again"
    assert postcheck.summary_line([]) == "post check: nothing to check yet"


def test_push_text_has_channel_title_items_and_the_approved_comment():
    item = postcheck.Item("question", False, "x")
    long_q = "Which one? " * 60
    text = postcheck.push_text(postcheck.Result("a", "byte", "Password leaked", PUBLISH, "failed", (item,),
                                                question=QUESTION))
    assert "Byte" in text and "Password leaked" in text and "no question comment" in text
    assert f'"{QUESTION}"' in text and "pin it in Studio" in text
    assert len(postcheck.push_text(postcheck.Result("a", "byte", "T", PUBLISH, "failed", (item,),
                                                    question=long_q))) <= postcheck.PUSH_MAX
    other = postcheck.push_text(postcheck.Result("a", "byte", "T", PUBLISH, "failed",
                                                 (postcheck.Item("title", False, "x"),), question=QUESTION))
    assert QUESTION not in other


# ---- the real client: GET only, token only in the header slot ----

class RecordingCall:
    def __init__(self, status=200, data=None, error=None):
        self.calls, self.status, self.data, self.error = [], status, data or {}, error

    async def __call__(self, method, url, params, body, token):
        self.calls.append((method, url, dict(params), body, token.get_secret_value()))
        if self.error:
            raise self.error
        return self.status, self.data


async def token():
    return SecretStr(TOKEN)


async def test_the_google_client_only_makes_get_calls_and_keeps_the_token_out_of_the_url(caplog):
    caplog.set_level(logging.DEBUG)
    call = RecordingCall(data={"items": [{"snippet": {"topLevelComment": {"snippet": {
        "authorChannelId": {"value": "UC1"}, "textOriginal": QUESTION}}}}, {"snippet": {"topLevelComment": {
            "snippet": {"authorChannelId": {"value": "UCfan"}, "textOriginal": "hi"}}}}]})
    client = GoogleLiveVideos(token, call=call)
    assert await client.own_comments("vid1", "UC1") == [QUESTION]
    call.data = {"items": [{"id": "vid1"}]}
    assert await client.video("vid1") == {"id": "vid1"}
    assert {c[0] for c in call.calls} == {"GET"} and len(call.calls) == 2
    assert all(c[3] is None and TOKEN not in c[1] and TOKEN not in json.dumps(c[2]) for c in call.calls)
    assert all(c[1].startswith("https://www.googleapis.com/youtube/v3/") for c in call.calls)
    assert call.calls[0][2]["videoId"] == "vid1" and call.calls[1][2]["part"] == "snippet,status"
    assert not hasattr(client, "post_reply") and TOKEN not in caplog.text


async def test_the_google_client_maps_errors_without_the_token():
    for status, error in ((401, YouTubeNotConnected), (500, YouTubeUnreachable), (404, YouTubeUnreachable)):
        with pytest.raises(error) as caught:
            await GoogleLiveVideos(token, call=RecordingCall(status)).video("v")
        assert TOKEN not in str(caught.value)
    with pytest.raises(YouTubeUnreachable) as caught:
        await GoogleLiveVideos(token, call=RecordingCall(error=RuntimeError(f"boom {TOKEN}"))).video("v")
    assert TOKEN not in str(caught.value) and TOKEN not in repr(caught.value.__cause__)


async def test_comments_turned_off_is_no_comments_not_an_outage():
    data = {"error": {"errors": [{"reason": "commentsDisabled"}]}}
    assert await GoogleLiveVideos(token, call=RecordingCall(403, data)).own_comments("v", "UC1") == []


async def test_a_grant_without_the_read_permission_says_sign_in_again():
    data = {"error": {"errors": [{"reason": "insufficientPermissions"}]}}
    with pytest.raises(YouTubeNotConnected):
        await GoogleLiveVideos(token, call=RecordingCall(403, data)).video("v")


# ---- the autopilot job ----

class Notifier:
    def __init__(self):
        self.sent: list[str] = []

    async def notify(self, text, **kw):
        self.sent.append(text)


def job_for(tmp_path, client, notifier, monkeypatch, now=NOW):
    upload = SimpleNamespace(name="youtube_upload", root=tmp_path)
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[upload]), notifier=notifier)
    jobs = autopilot_jobs.Adapters(lambda: ctx)
    jobs.live_videos = client

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(autopilot_jobs, "datetime", Clock)
    return jobs


async def test_job_pushes_once_per_failed_short_and_nothing_when_all_is_ok(tmp_path, monkeypatch):
    _, title, description = make_short(tmp_path)
    make_short(tmp_path, name="2026-11-03-nova", channel="nova", video_id="vid2")
    client = fake(title, description, comments=())
    client.videos["vid2"] = live_for(title, description)
    client.comments["vid2"] = [QUESTION]
    notifier = Notifier()
    jobs = job_for(tmp_path, client, notifier, monkeypatch)
    line = await jobs.post_check()
    assert line == "post check: 1 OK, 1 needs you (Byte: no question comment)"
    assert len(notifier.sent) == 1 and "Byte" in notifier.sent[0] and QUESTION in notifier.sent[0]
    await jobs.post_check()
    assert len(notifier.sent) == 1  # not again
    client.comments["vid1"] = [QUESTION]
    assert await jobs.post_check() == "post check: 2 OK"
    assert len(notifier.sent) == 1


async def test_job_sign_in_expired_pushes_once_a_day_not_once_per_short(tmp_path, monkeypatch):
    make_short(tmp_path)
    make_short(tmp_path, name="2026-11-03-nova", channel="nova", video_id="vid2")
    notifier = Notifier()
    jobs = job_for(tmp_path, FakeLiveVideos(error=YouTubeNotConnected("x")), notifier, monkeypatch)
    assert "sign in again" in await jobs.post_check()
    await jobs.post_check()
    assert len(notifier.sent) == 1 and "sign in again" in notifier.sent[0]
    assert TOKEN not in notifier.sent[0]


async def test_job_sign_in_expired_does_not_push_a_saved_failure_again(tmp_path, monkeypatch):
    _, title, description = make_short(tmp_path)
    notifier = Notifier()
    await job_for(tmp_path, fake(title, description, comments=()), notifier, monkeypatch).post_check()
    assert len(notifier.sent) == 1 and QUESTION in notifier.sent[0]
    jobs = job_for(tmp_path, FakeLiveVideos(error=YouTubeNotConnected("x")), notifier, monkeypatch)
    assert "no question comment" in await jobs.post_check()
    assert len(notifier.sent) == 2 and "sign in again" in notifier.sent[1]


async def test_job_unreachable_sends_no_push(tmp_path, monkeypatch):
    make_short(tmp_path)
    notifier = Notifier()
    jobs = job_for(tmp_path, FakeLiveVideos(error=YouTubeUnreachable("x")), notifier, monkeypatch)
    assert "couldn't reach YouTube" in await jobs.post_check()
    assert notifier.sent == []


async def test_job_without_the_upload_skill_or_a_sign_in_set_up_is_not_built(tmp_path, monkeypatch):
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=[]), notifier=None)
    with pytest.raises(NotBuiltYet):
        await autopilot_jobs.Adapters(lambda: ctx).post_check()
    jobs = job_for(tmp_path, None, None, monkeypatch)
    monkeypatch.setattr(postcheck, "make_client", lambda: None)
    with pytest.raises(NotBuiltYet):
        await jobs.post_check()


# ---- by voice ----

@pytest.mark.parametrize("text", ["did today's uploads go live okay", "Did today's uploads go live okay?",
                                  "ARVEX, check my uploads", "did my uploads go live ok"])
def test_voice_matches(text):
    assert YoutubePostcheckSkill().match(text) == "check"


@pytest.mark.parametrize("text", ["upload the new short", "check my email", "did the build go okay"])
def test_voice_ignores_other_commands(text):
    assert YoutubePostcheckSkill().match(text) is None


async def test_voice_speaks_the_live_result(tmp_path):
    _, title, description = make_short(tmp_path)
    skill = YoutubePostcheckSkill(tmp_path, fake(title, description, comments=()), lambda: NOW)
    said = await skill.run(SkillContext(), "check")
    assert said == "1 needs you: Byte, no question comment."


async def test_voice_offline_says_so_and_reads_the_last_saved_result(tmp_path):
    _, title, description = make_short(tmp_path)
    await postcheck.check_due(tmp_path, fake(title, description), NOW)
    skill = YoutubePostcheckSkill(tmp_path, FakeLiveVideos(error=YouTubeUnreachable("x")), lambda: NOW)
    said = await skill.run(SkillContext(), "check")
    assert said == "1 of 1 is fine."  # the passed Short is not re-checked, so the answer needs no network
    make_short(tmp_path, name="2026-11-03-nova", channel="nova", video_id="vid2")
    said = await skill.run(SkillContext(), "check")
    assert said.startswith("I couldn't reach YouTube, so this is the last saved check.") and "1 of 2" in said


@pytest.mark.parametrize("error,lead", [(YouTubeUnreachable("x"), "I couldn't reach YouTube"),
                                        (YouTubeNotConnected("x"), "YouTube needs you to sign in again")])
async def test_voice_failed_then_offline_still_names_the_failure(tmp_path, error, lead):
    _, title, description = make_short(tmp_path)
    await postcheck.check_due(tmp_path, fake(title, description, comments=()), NOW)
    skill = YoutubePostcheckSkill(tmp_path, FakeLiveVideos(error=error), lambda: NOW)
    said = await skill.run(SkillContext(), "check")
    assert said == f"{lead}, so this is the last saved check. 1 needs you: Byte, no question comment."
    saved = postcheck.saved_results(tmp_path, NOW)
    assert "Byte, no question comment" in postcheck.spoken(saved, False)


async def test_voice_sign_in_expired_and_not_connected(tmp_path, monkeypatch):
    make_short(tmp_path)
    skill = YoutubePostcheckSkill(tmp_path, FakeLiveVideos(error=YouTubeNotConnected("x")), lambda: NOW)
    assert "sign in again" in await skill.run(SkillContext(), "check")
    monkeypatch.setattr(postcheck, "make_client", lambda: None)
    assert await YoutubePostcheckSkill(tmp_path, None, lambda: NOW).run(SkillContext(), "check") == SAID_NOT_CONNECTED


async def test_voice_with_no_uploads(tmp_path):
    skill = YoutubePostcheckSkill(tmp_path, FakeLiveVideos(), lambda: NOW)
    assert "None of your uploads" in await skill.run(SkillContext(), "check")


def test_the_skill_is_found_automatically():
    assert any(s.name == "youtube_postcheck" for s in discover())
