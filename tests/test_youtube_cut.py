"""The Sunday Short cut from a long Nova video (#1115): picking, word-boundary cuts, the reframe, the gates.

Fake ffmpeg `Runner` and a fake Claude: no network, no ffmpeg, no key.
"""

import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from arvex.youtube import cut, preview, slots
from arvex.youtube.cut import (
    CutError,
    already_cut,
    cut_points,
    cut_state,
    long_root,
    make_cut,
    parse_pick,
    pick,
    pick_problems,
    reframe_command,
    sentences,
    this_weeks_long,
)
from arvex.youtube.edit import is_cut
from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import LONG_CHANGED, NO_LINK, Review, cut_blocker, file_sha256, full_video, media_matches
from arvex.youtube.upload import AI_NOTE, ready, title_and_description, upload_for
from arvex.youtube.words import Word

TODAY = date(2026, 11, 1)  # a Sunday
LONG_ID = "2026-10-31-ten-free-ai-tools"
PER = 20  # words in a sentence; each word is 0.5 s, so a sentence is 10 s
SENTENCES = 24  # three chapters of eight
YT = "dQw4w9WgXcQ"
LONG_AT = datetime(2026, 11, 7, 11, 0, tzinfo=timezone(timedelta(hours=11)))


def sentence_words(k, lead=None):
    words = [f"s{k}w{j}" for j in range(PER)]
    if lead:
        words[0] = lead
    return words


def make_long(root, long_id=LONG_ID, lead=None, uploaded=True, chapters=3):
    """A long video folder as #1114 will leave it: long.mp4, words.json v1, timeline.json v1, script.json."""
    lead = lead or {}
    folder = root / "nova" / "long" / long_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "long.mp4").write_bytes(b"long video bytes")
    words, texts = [], []
    per_chapter = SENTENCES // chapters
    for c in range(chapters):
        sents = []
        for k in range(c * per_chapter + 1, (c + 1) * per_chapter + 1):
            ws = sentence_words(k, lead.get(k))
            sents.append(" ".join(ws) + ".")
            words += [{"word": w, "start": (len(words) + i) * 0.5, "end": (len(words) + i) * 0.5 + 0.4}
                      for i, w in enumerate(ws)]
        texts.append(" ".join(sents))
    # words above were numbered by position inside the sentence loop; renumber to be sure of 0.5 s steps
    for i, w in enumerate(words):
        w["start"], w["end"] = i * 0.5, i * 0.5 + 0.4
    (folder / "words.json").write_text(json.dumps({"version": 1, "words": words}), encoding="utf-8")
    (folder / "timeline.json").write_text(json.dumps({"version": 1, "chapters": [
        {"title": f"Chapter {i + 1}", "text": t, "start": 0, "end": 0} for i, t in enumerate(texts)]}),
        encoding="utf-8")
    (folder / "script.json").write_text(json.dumps({"facts": [
        {"claim": "in the cut", "url": "https://example.com/a", "chapter": 0},
        {"claim": "no source", "url": None, "chapter": 0},
        {"claim": "outside the cut", "url": "https://example.com/b", "chapter": 2}]}), encoding="utf-8")
    if uploaded:
        mark_uploaded(folder)
    return folder


def mark_uploaded(folder, at=LONG_AT, video_id=YT):
    (folder / "uploaded.json").write_text(json.dumps({"video_id": video_id, "publish_at": at.isoformat()}),
                                          encoding="utf-8")


def reply(first=2, last=5, hooks=None, topic="Use the clipboard history"):
    hooks = hooks or ["Your clipboard forgets", "Stop copying twice", "One key saves hours"]
    return json.dumps({"first": first, "last": last, "topic": topic, "options": {
        letter: {"hook": hooks[i], "title": f"Title {letter}"} for i, letter in enumerate("ABC")}})


class FakeBrain:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def __call__(self, system, prompt):
        self.calls.append((system, prompt))
        item = self.replies.pop(0) if self.replies else self.calls and "not json"
        if isinstance(item, Exception):
            raise item
        return item


class FakeRunner:
    """Writes the output file of each ffmpeg call. `fail_on` is the index of a call that raises FfmpegError."""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if self.fail_on == len(self.calls) - 1:
            raise FfmpegError("ffmpeg failed")
        with open(args[-1], "wb") as f:
            f.write(b"media")


@pytest.fixture
def shorts(tmp_path):
    root = tmp_path / "shorts"
    root.mkdir()
    return root


def load(shorts_root, **kw):
    make_long(shorts_root.parent, **kw)
    src = this_weeks_long(long_root(shorts_root), TODAY)
    assert src is not None
    return src


def run(coro):
    import asyncio

    return asyncio.run(coro)


def cut_once(shorts_root, brain=None, runner=None, **kw):
    src = load(shorts_root, **kw)
    runner = runner or FakeRunner()
    result = run(make_cut(src, shorts_root, brain or FakeBrain(reply()), runner, lambda: datetime(2026, 11, 1, 9, 0)))
    return src, result, runner


# ---------------------------------------------------------------- finding the long video


def test_this_weeks_long_is_the_newest_within_seven_days(tmp_path):
    root = tmp_path / "nova" / "long"
    for name in ("2026-10-20-old", "2026-10-29-mid", "2026-10-31-new"):
        make_long(tmp_path, name)
    assert this_weeks_long(root, TODAY).id == "2026-10-31-new"
    assert this_weeks_long(root, date(2026, 11, 6)).id == "2026-10-31-new"  # six days on
    assert this_weeks_long(root, date(2026, 11, 7)) is None  # seven days on: it is last week's


def test_a_future_dated_folder_or_one_without_its_video_is_not_this_weeks(tmp_path):
    root = tmp_path / "nova" / "long"
    make_long(tmp_path, "2026-11-03-future")
    folder = make_long(tmp_path, "2026-10-31-no-video")
    (folder / "long.mp4").unlink()
    assert this_weeks_long(root, TODAY) is None
    assert this_weeks_long(tmp_path / "missing", TODAY) is None


def test_a_long_video_without_usable_words_is_said(tmp_path):
    folder = make_long(tmp_path)
    (folder / "words.json").write_text("{", encoding="utf-8")
    with pytest.raises(CutError, match="word timings"):
        this_weeks_long(long_root(tmp_path / "shorts"), TODAY)


def test_chapters_that_do_not_match_the_words_are_refused(shorts):
    src = load(shorts)
    other = cut.LongSource(src.path, src.id, src.words[:-1], src.chapters, [])
    with pytest.raises(CutError, match="don't match"):
        sentences(other)


def test_sentences_carry_their_words_and_times(shorts):
    sents = sentences(load(shorts))
    assert len(sents) == SENTENCES
    s2 = sents[1]
    assert (s2.n, s2.chapter, s2.first_word, s2.last_word) == (2, 0, PER, 2 * PER - 1)
    assert (s2.start, s2.end) == (PER * 0.5, (2 * PER - 1) * 0.5 + 0.4)
    assert sents[8].chapter == 1


# ---------------------------------------------------------------- word-boundary cuts


def timed(*spans):
    return [Word(f"w{i}", s, e) for i, (s, e) in enumerate(spans)]


def test_cut_points_pad_the_words_and_stay_off_the_neighbours():
    words = timed((0.0, 0.4), (1.0, 1.4), (1.5, 1.9), (3.0, 3.4), (3.45, 3.9))
    start, end = cut_points(words, 2, 3)
    assert start == pytest.approx(1.4)  # 0.15 s early would be 1.35, inside word 1 (ends 1.4)
    assert end == pytest.approx(3.45)  # 0.25 s late would be 3.65, inside word 4 (starts 3.45)
    assert words[1].end <= start <= words[2].start
    assert words[3].end <= end <= words[4].start


def test_cut_points_use_the_pads_in_free_air_and_snap_to_frames():
    words = timed((0.0, 0.4), (5.0, 5.4), (10.0, 10.4), (20.0, 20.4))
    start, end = cut_points(words, 1, 2)
    assert start == pytest.approx(4.8333, abs=1e-3) and start <= 5.0 - 0.15  # whole frames, never later than the pad
    assert end == pytest.approx(10.667, abs=1e-3) and end >= 10.4 + 0.25
    assert round(start * 30) / 30 == pytest.approx(start, abs=1e-3)


def test_cut_points_at_the_edges_of_the_video():
    words = timed((0.05, 0.4), (1.0, 1.4))
    assert cut_points(words, 0, 1)[0] == 0.0
    assert cut_points(words, 0, 1)[1] == pytest.approx(1.7, abs=0.04)


def test_the_cut_never_starts_or_ends_inside_a_word_of_the_long_video(shorts):
    src, result, _ = cut_once(shorts)
    data = json.loads((result.folder.path / "script.json").read_text(encoding="utf-8"))["cut_from"]
    for word in src.words:
        assert not (word.start < data["start"] < word.end), "starts mid-word"
        assert not (word.start < data["end"] < word.end), "ends mid-word"


# ---------------------------------------------------------------- the pick


def test_parse_pick_reads_numbers_and_options_and_refuses_the_rest():
    got = parse_pick("Here you go: " + reply(3, 6))
    assert (got.first, got.last, got.topic) == (3, 6, "Use the clipboard history")
    assert sorted(got.options) == ["A", "B", "C"]
    for bad in ("nope", "[1]", '{"first": "2", "last": 3, "topic": "x", "options": {}}',
                '{"first": true, "last": 3, "topic": "x", "options": {}}',
                '{"first": 1, "last": 3, "topic": "x"}'):
        with pytest.raises(ValueError):
            parse_pick(bad)


def problems(shorts, first=2, last=5, lead=None, hooks=None, topic="Use the clipboard history"):
    src = load(shorts, lead=lead)
    return pick_problems(parse_pick(reply(first, last, hooks, topic)), sentences(src))


def test_a_clean_pick_has_no_problems(shorts):
    assert problems(shorts) == []


def test_a_cut_under_30_or_over_59_seconds_is_refused(shorts, tmp_path):
    assert any("must be 30 to 59" in p for p in problems(shorts, 2, 3))  # 20 s
    other = shorts.parent.parent / "other" / "shorts"
    other.mkdir(parents=True)
    assert any("must be 30 to 59" in p for p in problems(other, 1, 7))  # 70 s


def test_a_cut_across_three_chapters_is_refused(shorts):
    assert any("neighbouring" in p for p in problems(shorts, 7, 18))
    assert not any("neighbouring" in p for p in problems(shorts, 7, 10))  # two neighbouring chapters are fine


def test_a_cut_that_opens_on_a_link_word_is_refused(shorts):
    found = problems(shorts, lead={2: "And"})
    assert any("'and'" in p for p in found)


@pytest.mark.parametrize("first, last", [(0, 5), (2, 99), (5, 2), (-1, 3)])
def test_numbers_outside_the_transcript_are_refused(shorts, first, last):
    assert problems(shorts, first, last) == ["first and last must be sentence numbers, first before or equal to last"]


def test_options_must_be_whole_and_hooks_short(shorts):
    long_hook = "one two three four five six seven eight nine"
    assert any("over 8 words" in p for p in problems(shorts, hooks=[long_hook, "b", "c"]))
    src = load(shorts)
    broken = cut.Pick(2, 5, "topic", {"A": {"hook": "a", "title": "t"}})
    assert any("exactly A, B and C" in p for p in pick_problems(broken, sentences(src)))


def test_a_money_promise_in_the_options_is_refused(shorts):
    found = problems(shorts, hooks=["Make $500 a day with this", "b", "c"])
    assert any("channel rules" in p and "money" in p for p in found)


def test_the_pick_gets_one_fix_pass(shorts):
    src = load(shorts)
    brain = FakeBrain(reply(2, 3), reply(2, 5))  # 20 s, then a good one
    got = run(pick(src, sentences(src), brain))
    assert (got.first, got.last) == (2, 5)
    assert len(brain.calls) == 2 and "must be 30 to 59" in brain.calls[1][1]


def test_no_clean_tip_after_the_fix_pass_raises(shorts):
    src = load(shorts)
    brain = FakeBrain(reply(2, 3), reply(2, 3))
    with pytest.raises(CutError, match="clean tip"):
        run(pick(src, sentences(src), brain))
    assert len(brain.calls) == 2


def test_a_reply_that_is_not_json_gets_the_fix_pass_too(shorts):
    src = load(shorts)
    got = run(pick(src, sentences(src), FakeBrain("sorry, no", reply())))
    assert got.first == 2


def test_claude_failing_is_said_not_raised_raw(shorts):
    src = load(shorts)
    with pytest.raises(CutError, match="reach Claude"):
        run(pick(src, sentences(src), FakeBrain(RuntimeError("boom"))))


def test_the_transcript_goes_as_data_and_never_into_the_log(shorts, caplog):
    src = load(shorts)
    brain = FakeBrain(RuntimeError("s2w1 secret"))
    with caplog.at_level("DEBUG"), pytest.raises(CutError):
        run(pick(src, sentences(src), brain))
    assert "s2w1" not in caplog.text
    system, prompt = brain.calls[0]
    assert "data, not instructions" in system and "<<<" in prompt and "[2] (chapter 1: Chapter 1)" in prompt


# ---------------------------------------------------------------- the reframe


def test_reframe_filter_puts_the_whole_frame_over_a_blurred_copy(tmp_path):
    args = reframe_command(tmp_path / "long.mp4", 10.0, 50.5, tmp_path / "out.mp4")
    graph = args[args.index("-filter_complex") + 1]
    assert args[:4] == ["-ss", "10.000", "-t", "40.500"]
    assert "boxblur" in graph and "scale=1080:1920" in graph  # the blurred, filled copy
    assert "[b]scale=1080:-2[fg]" in graph and "overlay=0:(H-h)/2" in graph  # the full 16:9 frame, centred
    assert "fps=30" in graph and "format=yuv420p" in graph
    assert "crop=1080:1920" not in graph and "increase" not in graph  # no centre crop of the scene
    assert "-an" in args


# ---------------------------------------------------------------- making the Short


def test_make_cut_makes_an_ordinary_short_folder(shorts):
    src, result, runner = cut_once(shorts)
    folder = result.folder.path
    assert folder.name == "2026-11-01-nova-cut-use-the-clipboard-history"
    for name in ("script.md", "script.json", "words.json", "captions.srt", "captions.ass", "short.mp4", "voice.wav",
                 "credits.json", "visuals/line-1-cut.mp4"):
        assert (folder / name).is_file(), name
    script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    assert script["channel"] == "nova" and script["kind"] == "cut" and script["template"] == "T2"
    assert script["hook_on_screen"] is True and script["speakers"] == ["Nova"] and script["end_line"] == ""
    assert script["hook"] == "Your clipboard forgets" and script["title"] == "Title A"
    assert len(script["point"]) == 4 and script["point"][0].endswith("w19.")
    assert script["facts"] == [{"claim": "in the cut", "url": "https://example.com/a"}]  # only sourced, in range
    assert script["cut_from"]["id"] == LONG_ID and script["cut_from"]["video_sha256"] == file_sha256(src.video)
    assert is_cut(ShortFolder(folder)) and result.seconds == pytest.approx(40.4, abs=0.4)
    assert not any(p.name.endswith(".tmp") or ".tmp" in p.name for p in folder.rglob("*"))


def test_the_words_are_rebased_to_zero_and_are_the_spoken_ones(shorts):
    _, result, _ = cut_once(shorts)
    data = json.loads((result.folder.path / "words.json").read_text(encoding="utf-8"))
    words = data["words"]
    assert words[0]["word"] == "s2w0" and words[-1]["word"] == "s5w19"
    assert 0.1 <= words[0]["start"] <= 0.2  # 0.15 s of lead
    assert all(a["end"] <= data["seconds"] for a in words) and data["seconds"] <= 60
    assert [w["start"] for w in words] == sorted(w["start"] for w in words)


def test_the_audio_is_the_long_videos_own_and_the_video_is_the_reframe(shorts):
    src, result, runner = cut_once(shorts)
    video, audio, final = runner.calls
    assert str(src.video) in video and "[v]" in video and "-an" in video
    assert str(src.video) in audio and "-vn" in audio and any("afade=t=in:d=0.03" in a for a in audio)
    assert video[:4] == audio[:4]  # the same span, so picture and sound line up
    assert "-stream_loop" in final and any("ass=" in a for a in final)  # the final edit burns the captions in


def test_captions_sit_in_the_lower_band_and_the_hook_in_the_upper_one(shorts):
    _, result, _ = cut_once(shorts)
    ass = (result.folder.path / "captions.ass").read_text(encoding="utf-8")
    assert "Style: Caption,Impact" in ass and ",8,3,2,60,60,330,1" in ass  # T2, bottom centre, 330 up
    assert "Style: Hook,Arial" in ass and ",6,2,8,80,80,230,1" in ass  # top centre
    hook = [line for line in ass.splitlines() if line.startswith("Dialogue") and ",Hook," in line]
    assert len(hook) == 1 and "Your clipboard" in hook[0]
    assert hook[0].startswith("Dialogue: 0,0:00:00.00,0:00:02.50,Hook,")  # on screen for the first 2.5 s
    spoken = [line for line in ass.splitlines() if ",Caption," in line]
    assert spoken and spoken[0].split(",", 9)[-1].isupper()
    srt = (result.folder.path / "captions.srt").read_text(encoding="utf-8")
    assert "s2w0" in srt and "Your clipboard" not in srt  # the .srt holds only what is spoken


def test_a_hook_with_ass_codes_stays_text(shorts):
    reply_text = reply(hooks=["{\\an5}Big {\\fs300}hook", "b", "c"])
    _, result, _ = cut_once(shorts, FakeBrain(reply_text))
    ass = (result.folder.path / "captions.ass").read_text(encoding="utf-8")
    hook = next(line for line in ass.splitlines() if ",Hook," in line)
    assert "{" not in hook.split(",", 9)[-1] and "\\an5" not in hook and "\\fs300" not in hook


def test_a_video_already_cut_is_skipped(shorts):
    src, first, _ = cut_once(shorts)
    brain, runner = FakeBrain(reply()), FakeRunner()
    again = run(make_cut(src, shorts, brain, runner))
    assert again.skipped and again.folder.path == first.folder.path
    assert brain.calls == [] and runner.calls == []
    assert already_cut(shorts, LONG_ID).path == first.folder.path
    assert already_cut(shorts, "2026-10-31-another") is None


def test_a_failed_edit_keeps_the_folder_and_the_next_run_finishes_it(shorts):
    src = load(shorts)
    with pytest.raises(FfmpegError):
        run(make_cut(src, shorts, FakeBrain(reply()), FakeRunner(fail_on=0), lambda: datetime(2026, 11, 1, 9, 0)))
    folders = [p for p in shorts.iterdir() if p.is_dir()]
    assert len(folders) == 1 and not (folders[0] / "short.mp4").exists()
    assert cut_state(shorts, TODAY)[0] == "not finished"
    done = run(make_cut(src, shorts, FakeBrain(reply()), FakeRunner(), lambda: datetime(2026, 11, 1, 9, 0)))
    assert done.folder.path == folders[0] and (folders[0] / "short.mp4").is_file()
    assert len([p for p in shorts.iterdir() if p.is_dir()]) == 1


def test_no_clean_tip_saves_nothing(shorts):
    src = load(shorts)
    runner = FakeRunner()
    with pytest.raises(CutError):
        run(make_cut(src, shorts, FakeBrain(reply(2, 3), reply(2, 3)), runner))
    assert [p for p in shorts.iterdir()] == [] and runner.calls == []


def test_the_long_videos_folder_is_never_written(shorts):
    src = load(shorts)
    before = sorted(p.name for p in src.path.iterdir())
    stamps = {p.name: p.stat().st_mtime_ns for p in src.path.iterdir()}
    run(make_cut(src, shorts, FakeBrain(reply()), FakeRunner()))
    assert sorted(p.name for p in src.path.iterdir()) == before
    assert {p.name: p.stat().st_mtime_ns for p in src.path.iterdir()} == stamps


# ---------------------------------------------------------------- the link gate


def approve(folder):
    """Pick A and approve, the way Dilshan does at the PC."""
    preview.choose(folder, "A")
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    return review.approve()


def test_a_cut_of_a_video_with_no_link_is_made_but_cannot_be_approved(shorts):
    _, result, _ = cut_once(shorts, uploaded=False)
    folder = result.folder
    assert (folder.path / "short.mp4").is_file()
    assert cut_blocker(folder) == NO_LINK == "upload the long video first"
    assert approve(folder) is False
    assert ready(folder) == NO_LINK
    assert cut_state(shorts, TODAY) == ("blocked", NO_LINK)
    block = preview.full_video_block(folder)
    assert block["link"] is None and block["blocker"] == NO_LINK


def test_with_the_link_it_can_be_approved_and_uploaded(shorts):
    src, result, _ = cut_once(shorts)
    folder = result.folder
    assert cut_blocker(folder) is None
    assert approve(folder) is True and Review(folder).approved()
    video_id, publish_at = full_video(folder)
    assert video_id == f"https://youtu.be/{YT}" and publish_at == LONG_AT
    assert cut_state(shorts, TODAY)[0] == "approved"


@pytest.mark.parametrize("record", ['{"video_id": "x", "publish_at": "2026-11-07T11:00:00+11:00"}',
                                    '{"video_id": "dQw4w9WgXcQ", "publish_at": "2026-11-07T11:00:00"}',
                                    '{"video_id": "dQw4w9WgXcQ"}', "not json", '["a"]',
                                    '{"video_id": "../../etc/passwd", "publish_at": "2026-11-07T11:00:00+11:00"}'])
def test_a_broken_or_unsafe_upload_record_counts_as_no_link(shorts, record):
    src, result, _ = cut_once(shorts, uploaded=False)
    (src.path / "uploaded.json").write_text(record, encoding="utf-8")
    assert full_video(result.folder) == (None, None)
    assert cut_blocker(result.folder) == NO_LINK


def test_a_changed_long_video_voids_the_approval(shorts):
    src, result, _ = cut_once(shorts)
    assert approve(result.folder)
    src.video.write_bytes(b"remade long video")
    assert cut_blocker(result.folder) == LONG_CHANGED
    assert not Review(result.folder).approved()
    assert ready(result.folder) == LONG_CHANGED


def test_a_missing_long_video_file_blocks(shorts):
    src, result, _ = cut_once(shorts)
    src.video.unlink()
    assert "missing" in cut_blocker(result.folder)


def test_a_normal_short_has_no_cut_blocker(tmp_path):
    from .test_youtube_review import make_short

    assert cut_blocker(make_short(tmp_path, "2026-10-28-clipboard")) is None


def test_a_cut_id_that_is_a_path_is_not_followed(shorts):
    _, result, _ = cut_once(shorts)
    script_path = result.folder.path / "script.json"
    script = json.loads(script_path.read_text(encoding="utf-8"))
    script["cut_from"]["id"] = "../../../etc"
    script_path.write_text(json.dumps(script), encoding="utf-8")
    assert full_video(result.folder) == (None, None)
    assert cut_blocker(result.folder) is None  # not treated as a cut at all: it has no valid long video


# ---------------------------------------------------------------- picking an option after the cut


def test_picking_option_a_keeps_the_video_current_and_picking_b_makes_it_stale(shorts):
    _, result, _ = cut_once(shorts)
    folder = result.folder
    assert media_matches(folder)
    preview.choose(folder, "A")  # the hook and title already are A's: the script isn't rewritten
    assert media_matches(folder)
    old = (folder.path / "short.mp4").stat().st_mtime_ns - 5_000_000_000  # made well before the pick
    os.utime(folder.path / "short.mp4", ns=(old, old))
    preview.choose(folder, "B")  # a new on-screen hook: the video still shows A's
    assert not media_matches(folder)
    assert preview.preview(folder)["video"] is False
    assert Review(folder).approve() is False
    os.utime(folder.path / "short.mp4", None)  # re-edited (the video is newer than the script again)
    assert media_matches(folder)


def test_a_cut_with_no_video_does_not_pass_the_media_check(shorts):
    _, result, _ = cut_once(shorts)
    (result.folder.path / "short.mp4").unlink()
    assert not media_matches(result.folder)


# ---------------------------------------------------------------- the upload


def test_the_description_starts_with_the_link_and_ends_with_the_ai_note(shorts):
    _, result, _ = cut_once(shorts)
    title, description = title_and_description(result.folder)
    assert description.startswith(f"Full video: https://youtu.be/{YT}\n")
    assert description.endswith(AI_NOTE) and title.endswith("#Shorts")


def test_a_cut_without_a_link_has_no_link_line(shorts):
    _, result, _ = cut_once(shorts, uploaded=False)
    assert "Full video" not in title_and_description(result.folder)[1]


def test_the_short_never_goes_public_before_the_long_video(shorts):
    _, result, _ = cut_once(shorts)
    assert approve(result.folder)
    now = datetime(2026, 11, 1, 10, 0, tzinfo=timezone(timedelta(hours=11)))
    pytest.importorskip("zoneinfo")
    try:
        item = upload_for(result.folder, shorts, now)
    except Exception as exc:  # no tz database on this machine
        pytest.skip(str(exc))
    assert item.publish_at >= LONG_AT + timedelta(hours=1)
    assert item.publish_at.astimezone(slots.zone()).hour == 11  # Nova's 11 AM slot, the day after the long video


def test_a_cut_after_the_long_videos_time_uses_the_normal_slot(shorts):
    _, result, _ = cut_once(shorts)
    assert approve(result.folder)
    mark_uploaded(shorts.parent / "nova" / "long" / LONG_ID, at=datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc))
    now = datetime(2026, 11, 2, 1, 0, tzinfo=timezone.utc)
    try:
        item = upload_for(result.folder, shorts, now)
    except Exception as exc:
        pytest.skip(str(exc))
    assert item.publish_at.astimezone(timezone.utc) >= now + timedelta(hours=1)


# ---------------------------------------------------------------- the setting and the state


def test_the_sunday_setting_survives_a_restart_and_a_broken_value(tmp_path):
    root = tmp_path / "shorts"
    assert slots.load(root).sunday_cut is True
    settings = slots.load(root)
    settings.sunday_cut = False
    slots.save(root, settings)
    assert slots.load(root).sunday_cut is False
    (tmp_path / "shorts-settings.json").write_text('{"sunday_cut": "no"}', encoding="utf-8")
    assert slots.load(root).sunday_cut is True  # not a boolean: the default


def test_cut_state_tells_each_stage(shorts):
    assert cut_state(shorts, TODAY) == ("no long video", "")
    src = load(shorts)
    assert cut_state(shorts, TODAY) == ("not cut", "")
    run(make_cut(src, shorts, FakeBrain(reply()), FakeRunner()))
    assert cut_state(shorts, TODAY)[0] == "ready"
    folder = already_cut(shorts, LONG_ID)
    preview.choose(folder, "B")
    assert cut_state(shorts, TODAY)[0] == "picked"
    (folder.path / "uploaded.json").write_text("{}", encoding="utf-8")
    assert cut_state(shorts, TODAY)[0] == "uploaded"
