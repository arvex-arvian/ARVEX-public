"""The Short end to end: the autopilot makes the video, the final-OK queue holds it, and a yes there uploads it
in the background only after "review the Short". Fakes for Claude, the voices, ffmpeg, Pexels and YouTube; no
network, screen or token."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from arvex.autopilot import jobs as jobs_module
from arvex.autopilot.oks import OkQueue
from arvex.skills import SkillContext
from arvex.skills.autopilot import SAID_AT_THE_PC, SAID_NOT_STARTED, AutopilotSkill
from arvex.skills.youtube_upload import (
    SAID_ALREADY,
    SAID_DONE,
    SAID_GONE,
    SAID_NOT_CONNECTED,
    SAID_REVIEW_FIRST,
    SAID_REVIEW_NEXT,
    SAID_UP_ALREADY,
    SAID_UPLOADING,
    NotConnected,
    YoutubeUploadSkill,
    spoken_when,
)
from arvex.skills.youtube_visuals import YoutubeVisualsSkill
from arvex.youtube.edit import EditError, EditResult
from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import Review, fingerprint
from arvex.youtube.upload import OK_REF, UPLOADED, VIDEO
from arvex.youtube.visuals import Report

from .test_autopilot_jobs import Office, short_folders
from .test_skill_autopilot import make_skill
from .test_youtube_review import make_short
from .test_youtube_upload import TOKEN, FakeHttp, approved_short
from .test_youtube_visuals import SAMPLE, make

TZ = timezone(timedelta(hours=11))
NOW = datetime(2026, 10, 28, 9, 30, tzinfo=TZ)


@pytest.fixture
def queue(tmp_path, monkeypatch):
    q = OkQueue(tmp_path / "oks.json", clock=lambda: datetime(2026, 10, 28, 9, 30))
    monkeypatch.setattr(jobs_module, "QUEUE", q)
    return q


class FakeVisuals:
    """The visuals skill as the autopilot sees it: build_short writes short.mp4."""

    name = "youtube_visuals"

    def __init__(self, error=None):
        self.error, self.folders = error, []

    async def build_short(self, folder):
        self.folders.append(folder)
        if self.error:
            raise self.error
        out = folder.path / VIDEO
        out.write_bytes(b"\x00" * 1000)
        return Report(total=4, made=[1, 2, 3, 4]), EditResult(out, 21.4, 4, True)


def office_with(tmp_path, visuals):
    office = Office(tmp_path)
    office.ctx.assistant.skills.append(visuals)
    return office


# ---------------------------------------------------------------- the autopilot makes the video


async def test_autopilot_short_ends_in_the_ok_queue_with_the_video(tmp_path, queue):
    visuals = FakeVisuals()
    office = office_with(tmp_path, visuals)
    assert await office.jobs.short() == "Short made, 21 s, waiting for your review"
    [folder] = short_folders(tmp_path)
    assert visuals.folders == [ShortFolder(folder)]
    [item] = queue.waiting()
    assert (item.kind, item.ref) == ("upload", OK_REF + folder.name)
    assert item.summary == "the new Short, Five ARVEX tricks"
    assert not (folder / UPLOADED).exists()  # the autopilot never uploads


@pytest.mark.parametrize("error", [EditError("There are no clips yet."), FfmpegError("boom"), OSError("disk")])
async def test_a_failed_edit_keeps_the_script_and_voiceover_and_asks_nothing(tmp_path, queue, error):
    office = office_with(tmp_path, FakeVisuals(error))
    assert await office.jobs.short() == "Short script and voiceover saved, 97 words, 19 s; video not made"
    [folder] = short_folders(tmp_path)
    assert (folder / "voice.wav").is_file()
    assert queue.waiting() == []


async def test_build_short_turns_unrecorded_screen_lines_into_title_cards(tmp_path):
    path = tmp_path / "shorts" / "2026-10-27-tidy"
    path.mkdir(parents=True)
    (path / "script.md").write_text(SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    folder = ShortFolder(path)
    maker, parts = make(folder)
    skill = YoutubeVisualsSkill()
    skill.maker_for = lambda f: maker
    edited = []

    async def edit(f):
        edited.append(f)
        return EditResult(f.path / VIDEO, 30.0, 6, True)

    skill.edit = edit
    report, result = await skill.build_short(folder)
    assert report.needs_screen == [] and 2 in report.made
    assert folder.clip(2, "title").is_file() and not folder.clip(2, "screen").exists()
    assert not any(call[0].name.endswith("-screen.mp4") for call in parts["recorder"].calls)  # nothing recorded
    assert maker.shot(2).kind == "title"  # saved, so "use the screen for line 2" can swap it back
    assert edited == [folder] and result.seconds == 30.0


async def test_build_short_keeps_a_screen_line_already_recorded(tmp_path):
    path = tmp_path / "shorts" / "2026-10-27-tidy"
    (path / "visuals").mkdir(parents=True)
    (path / "script.md").write_text(SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    folder = ShortFolder(path)
    folder.clip(2, "screen").write_bytes(b"CLEAN")
    maker, _ = make(folder)
    skill = YoutubeVisualsSkill()
    skill.maker_for = lambda f: maker

    async def edit(f):
        return EditResult(f.path / VIDEO, 30.0, 7, True)

    skill.edit = edit
    await skill.build_short(folder)
    assert maker.shot(2).kind == "screen"


# ---------------------------------------------------------------- the approval covers the video


def test_remaking_the_video_voids_the_approval(tmp_path):
    folder = approved_short(tmp_path)
    before = fingerprint(folder)
    (folder.path / VIDEO).write_bytes(b"\x01" * 2000)
    assert fingerprint(folder) != before
    assert not Review(folder).approved()


# ---------------------------------------------------------------- a yes in the queue


def upload_skill(root, http=None, token=None, opened=None):
    async def fake_token():
        if isinstance(token, Exception):
            raise token
        return TOKEN

    skill = YoutubeUploadSkill(root=root, http=http or FakeHttp(), token=fake_token, clock=lambda: NOW)
    skill.setup(SkillContext())
    skill.startfile = None if opened is None else opened.append
    return skill


async def say_yes(tmp_path, monkeypatch, upload, folder_name, trigger="voice", wait=True):
    """The autopilot reads out "upload the new Short" and Dilshan says "yes, upload it"."""
    skill, ctx = make_skill(tmp_path, monkeypatch)
    ctx.assistant.skills = [skill, upload]
    skill.oks.ask("upload", "the new Short, clipboard", OK_REF + folder_name)
    await skill.run(ctx, ("ok", "list"))
    turn = SkillContext(settings=ctx.settings, assistant=ctx.assistant, notifier=ctx.notifier,
                        speaker=SimpleNamespace(trigger=trigger))
    said = await skill.run(turn, ("ok", "yes"))
    if wait and upload._job is not None:
        await upload._job
    return skill, ctx, said


async def test_a_yes_before_the_review_opens_the_video_and_leaves_the_upload_to_dilshan(tmp_path, monkeypatch):
    folder = make_short(tmp_path, "2026-10-28-clipboard")
    (folder.path / VIDEO).write_bytes(b"\x00" * 1000)
    http, opened = FakeHttp(), []
    upload = upload_skill(tmp_path, http, opened=opened)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    try:
        assert said == SAID_REVIEW_FIRST
        assert opened == [str(folder.path / VIDEO)] and http.calls == []
        assert skill.oks.waiting() == []  # "upload the Short" takes it from here, with its own yes
    finally:
        await skill.close()


async def test_without_a_player_it_says_to_review_first(tmp_path, monkeypatch):
    folder = make_short(tmp_path, "2026-10-28-clipboard")
    upload = upload_skill(tmp_path)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said == SAID_REVIEW_NEXT


async def test_a_yes_after_the_review_uploads_private_in_the_background(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    http = FakeHttp()
    upload = upload_skill(tmp_path, http)
    skill, ctx, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    try:
        assert said == SAID_UPLOADING  # the yes returns at once; the upload is #852's background job
        slot = datetime(2026, 10, 28, 18, 0, tzinfo=TZ)
        assert ctx.notifier.sent[-1][0] == SAID_DONE.format(when=spoken_when(slot, NOW))
        assert http.calls[0][3]["status"]["privacyStatus"] == "private"
        assert (folder.path / UPLOADED).is_file() and skill.oks.waiting() == []
        assert skill.oks.ask("upload", "the new Short, clipboard", OK_REF + folder.path.name) is False  # done
    finally:
        await skill.close()


async def test_a_yes_from_the_phone_never_uploads_and_the_item_keeps_waiting(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    http = FakeHttp()
    upload = upload_skill(tmp_path, http)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name, trigger="remote")
    try:
        assert said == SAID_AT_THE_PC and http.calls == [] and len(skill.oks.waiting()) == 1
        assert AutopilotSkill.needs_speaker is True and YoutubeUploadSkill.needs_speaker is True
    finally:
        await skill.close()


async def test_other_items_still_only_approve(tmp_path, monkeypatch):
    skill, ctx = make_skill(tmp_path, monkeypatch)
    ctx.assistant.skills = [skill, upload_skill(tmp_path)]
    try:
        skill.oks.ask("send", "2 buyer reply drafts", "buyer-drafts:1")
        await skill.run(ctx, ("ok", "list"))
        assert (await skill.run(ctx, ("ok", "yes"))).startswith("Approved.")
        assert [i.status for i in skill.oks.items] == ["dropped"]  # nothing finishes it later: it leaves now (#834)
    finally:
        await skill.close()


async def test_not_connected_is_said_by_the_note(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    upload = upload_skill(tmp_path, token=NotConnected("no sign-in"))
    skill, ctx, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said == SAID_UPLOADING and ctx.notifier.sent[-1][0] == SAID_NOT_CONNECTED
    assert not (folder.path / UPLOADED).exists()


async def test_a_failed_upload_is_said_by_the_note_and_can_be_finished_by_voice(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    upload = upload_skill(tmp_path, FakeHttp(start=500))
    skill, ctx, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert ctx.notifier.sent[-1][0].startswith("The upload didn't go through")
    assert not (folder.path / UPLOADED).exists()


@pytest.mark.parametrize("name", ["2026-01-01-gone", "../outside", ".hidden"])
async def test_a_missing_or_odd_short_is_gone(tmp_path, monkeypatch, name):
    upload = upload_skill(tmp_path)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, name)
    await skill.close()
    assert said == SAID_GONE


async def test_an_uploaded_short_says_so(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    (folder.path / UPLOADED).write_text("{}", encoding="utf-8")
    upload = upload_skill(tmp_path)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said == SAID_UP_ALREADY


async def test_a_video_newer_than_the_approval_asks_for_a_fresh_review(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    later = (folder.path / "review.json").stat().st_mtime + 60
    os.utime(folder.path / VIDEO, (later, later))
    http = FakeHttp()
    upload = upload_skill(tmp_path, http)
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said == SAID_REVIEW_NEXT and http.calls == []  # the video is part of what was approved


async def test_a_start_that_fails_keeps_the_item_waiting(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    upload = upload_skill(tmp_path)
    busy = asyncio.get_running_loop().create_future()
    upload._job = asyncio.ensure_future(busy)  # another upload is still running
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name, wait=False)
    try:
        assert said.startswith(SAID_ALREADY) and len(skill.oks.waiting()) == 1
    finally:
        busy.cancel()
        await skill.close()


async def test_an_error_while_starting_keeps_the_item_waiting(tmp_path, monkeypatch):
    folder = approved_short(tmp_path)
    upload = upload_skill(tmp_path)

    async def broken(ctx, ref):
        raise RuntimeError("boom")

    upload.ok_approved = broken
    skill, _, said = await say_yes(tmp_path, monkeypatch, upload, folder.path.name)
    await skill.close()
    assert said.startswith(SAID_NOT_STARTED) and len(skill.oks.waiting()) == 1
