"""Learn my accent and Delete my accent recordings (#682), with a scripted listen and no mic or Claude."""

import numpy as np
import pytest

from arvex.accent import SAMPLE_RATE, load_clips, save_clip
from arvex.skills import Heard, SkillContext
from arvex.skills.accent import AccentSkill, DeleteSession, LearnSession

LINES = [f"Line number {n} for Kottawa" for n in range(1, 13)]
CLIP = np.full(SAMPLE_RATE, 0.1, dtype=np.float32)


def read(text):
    return Heard(text, CLIP)


class FakeIO:
    def __init__(self, *heard, say_ok=True):
        self.heard = list(heard)
        self.said: list[str] = []
        self.cards: list[dict | None] = []
        self.timeouts: list[float] = []
        self.say_ok = say_ok

    async def say(self, line):
        self.said.append(line)
        return self.say_ok

    async def listen(self, timeout):
        self.timeouts.append(timeout)
        return self.heard.pop(0) if self.heard else Heard()

    async def show(self, card):
        self.cards.append(card)


class FakeTranscriber:
    def __init__(self):
        self.vocabulary, self.fixups, self.reloaded = [], {}, []

    def set_words(self, vocabulary, fixups):
        self.vocabulary, self.fixups = vocabulary, fixups


@pytest.fixture
def folders(tmp_path):
    data = tmp_path / "data"
    folder = data / "accent"
    folder.mkdir(parents=True)
    (folder / "lines.txt").write_text("\n".join(LINES), encoding="utf-8")
    return data, folder


def learn(folders, transcriber=None):
    data, folder = folders
    session = LearnSession(folder, data, "small.en", transcriber or FakeTranscriber())
    session.result_seconds = 0
    return session


async def test_full_run_saves_ten_clips_and_says_how_it_went(folders):
    data, folder = folders
    io = FakeIO(*[read(line) for line in LINES[:10]])
    closing = await learn(folders).run(io)
    assert [c.index for c in load_clips(folder)] == list(range(1, 11))
    assert closing.startswith("I got 50 of 50 words right")  # every word matched, so nothing to suggest
    assert "Shall I" not in closing and len(io.said) == 10
    assert io.said[0].endswith("Read this one.") and io.said[1] == "Read this one."
    steps = [c for c in io.cards if c and c.get("text") and c["result"] is None]
    assert [(c["step"], c["total"]) for c in steps] == [(n, 10) for n in range(1, 11)]
    assert {"ok": True, "heard": LINES[0]} in [c.get("result") for c in io.cards if c]
    assert (folder / "session.json").is_file()
    assert io.timeouts == [20.0] * 10


async def test_unrecorded_lines_come_first(folders):
    data, folder = folders
    for n in range(1, 4):
        save_clip(folder, n, LINES[n - 1], CLIP)
    io = FakeIO(Heard(stopped=True))
    await learn(folders).run(io)
    assert io.cards[0]["text"] == LINES[3]  # 01 to 03 are recorded, so line 4 is first


async def test_a_miss_shows_what_was_heard(folders):
    io = FakeIO(read("Line number 1 for kotter war"), Heard(stopped=True))
    await learn(folders).run(io)
    results = [c["result"] for c in io.cards if c and c.get("result")]
    assert results == [{"ok": False, "heard": "Line number 1 for kotter war"}]


async def test_stop_halfway_keeps_what_is_saved_and_says_how_many(folders):
    _, folder = folders
    io = FakeIO(read(LINES[0]), read(LINES[1]), read("that's enough"))
    closing = await learn(folders).run(io)
    assert closing == "I'll stop there. I saved 2 lines."
    assert len(load_clips(folder)) == 2
    assert not (folder / "session.json").exists()  # no summary for a stopped session


async def test_stop_hotkey_ends_it(folders):
    io = FakeIO(Heard(stopped=True))
    assert await learn(folders).run(io) == "I'll stop there. I saved 0 lines."


async def test_cut_in_while_reading_the_prompt_ends_it(folders):
    io = FakeIO(say_ok=False)
    assert await learn(folders).run(io) == "Stopped. I saved 0 lines."
    assert io.timeouts == []


async def test_skip_moves_on_without_saving(folders):
    _, folder = folders
    io = FakeIO(read("skip"), read(LINES[1]), Heard(stopped=True))
    await learn(folders).run(io)
    assert [c.index for c in load_clips(folder)] == [2]
    assert [c["step"] for c in io.cards if c and c.get("result") is None and c.get("text")] == [1, 2, 3]


async def test_silence_asks_once_more_then_ends(folders):
    _, folder = folders
    io = FakeIO(read(LINES[0]), Heard(), Heard())
    closing = await learn(folders).run(io)
    assert "I didn't catch that. Have another go." in io.said
    assert closing == "I'll stop there. I saved 1 line."
    assert len(load_clips(folder)) == 1
    assert io.timeouts == [20.0] * 3


async def test_silence_once_then_reading_carries_on(folders):
    _, folder = folders
    io = FakeIO(Heard(), read(LINES[0]), Heard(stopped=True))
    await learn(folders).run(io)
    assert len(load_clips(folder)) == 1


async def test_typed_text_is_not_a_reading(folders):
    _, folder = folders
    io = FakeIO(Heard("Line number 1 for Kottawa"), Heard(stopped=True))  # no audio
    await learn(folders).run(io)
    assert load_clips(folder) == []


async def test_a_new_clip_replaces_the_old_one(folders):
    _, folder = folders
    for n in range(1, 13):
        save_clip(folder, n, "old text", CLIP)
    await learn(folders).run(FakeIO(*[read(line) for line in LINES[:10]], Heard(stopped=True)))
    clips = load_clips(folder)
    assert len(clips) == 12 and clips[0].expected == LINES[0]  # the same files, overwritten, not extra


def mishear(n):
    return [read(f"Line number {i} for kotter war") for i in range(1, n + 1)]


async def test_yes_saves_the_words_and_the_next_transcription_uses_them(folders):
    data, _ = folders
    stt = FakeTranscriber()
    io = FakeIO(*mishear(10), read("yes please"))
    closing = await learn(folders, stt).run(io)
    assert closing == "Done. I'll spell them right from now on."
    assert "I'd like to learn Kottawa. Shall I?" in io.said[-1]
    assert io.timeouts[-1] == 8.0
    assert "Kottawa" in (data / "vocabulary.txt").read_text(encoding="utf-8")
    assert "Kottawa" in stt.vocabulary  # set_words was called: no restart needed
    assert io.cards[-1]["words"] == ["Kottawa"] and io.cards[-1]["summary"].endswith("words")


@pytest.mark.parametrize("answer", [read("no"), read("maybe later"), Heard(), Heard(stopped=True)])
async def test_anything_but_yes_saves_nothing(folders, answer):
    data, _ = folders
    stt = FakeTranscriber()
    io = FakeIO(*mishear(10), answer)
    closing = await learn(folders, stt).run(io)
    assert closing == "Right, I won't save them."
    assert not (data / "vocabulary.txt").exists() and stt.vocabulary == []


async def test_known_words_are_not_asked_about_again(folders):
    data, _ = folders
    (data / "vocabulary.txt").write_text("Kottawa\n", encoding="utf-8")
    (data / "fixups.txt").write_text("kotter war => Kottawa\n", encoding="utf-8")
    stt = FakeTranscriber()
    stt.vocabulary, stt.fixups = ["Kottawa"], {"kotter war": "Kottawa"}
    io = FakeIO(*mishear(10))
    closing = await learn(folders, stt).run(io)
    assert closing.startswith("I got") and "Shall I" not in closing and len(io.said) == 10


async def test_a_disk_error_ends_the_session_with_a_plain_line(folders, monkeypatch):
    def boom(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("arvex.skills.accent.save_clip", boom)
    io = FakeIO(read(LINES[0]))
    assert await learn(folders).run(io) == "I couldn't save your recordings, so I'll stop there."


async def test_no_lines_file_content_says_so(folders):
    _, folder = folders
    (folder / "lines.txt").write_text("# nothing\n", encoding="utf-8")
    assert await learn(folders).run(FakeIO()) == "I haven't got any lines to read."


# ---------------------------------------------------------------- delete

def recorded(folders, n=3):
    _, folder = folders
    for i in range(1, n + 1):
        save_clip(folder, i, LINES[i - 1], CLIP)
    for name in ("report.md", "report.json", "session.json"):
        (folder / name).write_text("{}", encoding="utf-8")
    return folder


async def test_delete_with_yes_removes_clips_and_reports_but_keeps_lines(folders):
    folder = recorded(folders)
    io = FakeIO(read("yes"))
    assert await DeleteSession(folder).run(io) == "Deleted."
    assert io.said == ["Delete all 3 accent recordings and their reports?"]
    assert sorted(p.name for p in folder.iterdir()) == ["lines.txt"]


async def test_delete_removes_clips_past_99_and_leaves_other_wavs(folders):
    _, folder = folders
    save_clip(folder, 100, "one hundredth line", CLIP)  # written as 100.wav, which the old 2-digit match missed
    (folder / "mine.wav").write_bytes(b"not a clip")  # a non-numbered file is not an accent clip
    assert await DeleteSession(folder).run(FakeIO(read("yes"))) == "Deleted."
    assert sorted(p.name for p in folder.iterdir()) == ["lines.txt", "mine.wav"]


@pytest.mark.parametrize("answer", [read("no"), Heard(), Heard(stopped=True), read("what")])
async def test_delete_without_yes_keeps_everything(folders, answer):
    folder = recorded(folders)
    before = sorted(p.name for p in folder.iterdir())
    assert await DeleteSession(folder).run(FakeIO(answer)) == "Kept them."
    assert sorted(p.name for p in folder.iterdir()) == before


async def test_delete_with_nothing_there_says_so_and_asks_nothing(folders):
    _, folder = folders
    io = FakeIO()
    assert await DeleteSession(folder).run(io) == "There aren't any accent recordings."
    assert io.said == [] and io.timeouts == []


# ---------------------------------------------------------------- matching and the report

def skill(folders):
    data, _ = folders
    s = AccentSkill()
    s.setup(SkillContext(settings=type("S", (), {"db_path": data / "arvex.db", "whisper_model": "small.en"})()))
    return s


@pytest.mark.parametrize("text", ["learn my accent", "ARVEX, learn my accent.", "Help you understand my accent",
                                  "calibrate my accent please"])
def test_learn_phrases(folders, text):
    assert isinstance(skill(folders).session(SkillContext(), text), LearnSession)


def test_delete_phrase_and_non_matches(folders):
    s = skill(folders)
    assert isinstance(s.session(SkillContext(), "delete my accent recordings"), DeleteSession)
    for text in ["learn my accent please explain", "what is an accent", "delete my files",
                 "how well do you hear me", ""]:
        assert s.session(SkillContext(), text) is None


def test_reload_words_reads_the_files_into_a_live_transcriber(folders):
    from arvex.stt import reload_words

    data, _ = folders
    (data / "vocabulary.txt").write_text("Kottawa\n", encoding="utf-8")
    stt = FakeTranscriber()
    assert reload_words(data, stt) is True and "Kottawa" in stt.vocabulary
    assert reload_words(data, object()) is False and reload_words(data, None) is False


def test_the_newer_of_session_and_report_wins(folders):
    import os

    from arvex.accent import read_result, write_session

    _, folder = folders
    (folder / "report.json").write_text(
        '{"date": "2026-10-01", "rows": [{"model": "small.en", "wer": 7, "wer_prompt": 5}], "recommended": null}',
        encoding="utf-8")
    assert read_result(folder, "small.en").startswith("Last check on")
    write_session(folder, "small.en", 50, 5)
    assert read_result(folder, "small.en").endswith("small.en got 90 words in 100 right.")
    os.utime(folder / "session.json", (1, 1))  # the command-line check is newer now
    assert read_result(folder, "small.en").startswith("Last check on")


async def test_how_well_do_you_hear_me_reflects_the_new_session(folders):
    data, folder = folders
    s = skill(folders)
    io = FakeIO(*mishear(10), read("no"))
    await learn(folders).run(io)
    answer = await s.run(SkillContext(), "result")
    assert answer.startswith("Last session on ") and "small.en got 60 words in 100 right" in answer
