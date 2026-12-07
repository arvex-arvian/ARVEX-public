"""The reading set for voice training (#1065, step 1): scripted listens, no mic, no Claude, nothing uploaded."""

import json

import numpy as np
import pytest

from arvex.accent_record import save_clip
from arvex.audio import SAMPLE_RATE
from arvex.commands import is_stop_command, stop_command
from arvex.skills import Heard, SkillContext, discover, voice_samples
from arvex.skills.voice_samples import (
    LINES_SOURCE,
    MANIFEST,
    SAID_ALL_DONE,
    SAID_DELETED,
    SAID_KEPT,
    SAID_NO_LINES,
    SAID_NONE,
    SAID_SAVE_FAILED,
    DeleteSamplesSession,
    ReadingSession,
    VoiceSamplesSkill,
    delete_samples,
    pick,
    progress_line,
    read_set,
    recorded,
)
from arvex.tools.base import Tier

CLIP = np.full(SAMPLE_RATE, 0.1, dtype=np.float32)
LINES = [f"Line {n} from Kottawa to Melbourne" for n in range(1, 13)]


def read(text):
    return Heard(text, CLIP)


class FakeIO:
    def __init__(self, *heard, say_ok=True):
        self.heard, self.said, self.cards, self.say_ok = list(heard), [], [], say_ok

    async def say(self, line):
        self.said.append(line)
        return self.say_ok

    async def listen(self, timeout):
        return self.heard.pop(0) if self.heard else Heard()

    async def show(self, card):
        self.cards.append(card)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "set.txt"
    path.write_text("# a comment\n" + "\n".join(LINES) + "\n\n", encoding="utf-8")
    return path


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "data" / "voice-samples"


def test_the_shipped_set_has_100_lines_of_the_right_kinds():
    lines = read_set_from(LINES_SOURCE)
    assert len(lines) == 100 and len(set(lines)) == 100
    text = " ".join(lines)
    for word in ("ARVEX", "Kottawa", "Colombo", "Melbourne", "Ballarat", "Docker", "Whisper", "Dilshan"):
        assert word in text
    # numbers are spelt out, so the words match what is said (product names like ESP32 and PS5 are the exceptions)
    assert not any(ch.isdigit() for ch in text.replace("ESP32", "").replace("PS5", ""))


def test_no_shipped_line_is_a_kill_switch_stop_or_skip():
    # the session's listen turn acts on these instead of recording them, so such a line could never be saved
    for line in read_set_from(LINES_SOURCE):
        assert stop_command(line) is None and not is_stop_command(line), line
        assert voice_samples._plain(line) not in voice_samples._SKIP, line


def read_set_from(path):
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")]


async def test_a_session_records_ten_new_lines_with_a_manifest(folder, source):
    io = FakeIO(*[read(t) for t in LINES[:10]])
    line = await ReadingSession(folder, source).run(io)
    assert line == "Saved 10 lines. You've recorded 10 of 12."
    assert recorded(folder) == set(range(1, 11))
    assert (folder / "001.wav").exists() and (folder / "010.txt").read_text(encoding="utf-8") == LINES[9]
    assert not (folder / "01.wav").exists()
    rows = [json.loads(r) for r in (folder / MANIFEST).read_text(encoding="utf-8").splitlines()]
    assert [r["n"] for r in rows] == list(range(1, 11))
    assert rows[0] == {**rows[0], "text": LINES[0], "heard": LINES[0], "errors": 0, "seconds": 1.0}
    assert (folder / "lines.txt").exists() and io.cards[-1] is None


async def test_the_next_session_starts_where_the_last_one_stopped(folder, source):
    await ReadingSession(folder, source).run(FakeIO(*[read(t) for t in LINES[:10]]))
    io = FakeIO(read(LINES[10]), read("Line twelve from Kotawa"))
    assert await ReadingSession(folder, source).run(io) == "Saved 2 lines. You've recorded 12 of 12."
    assert [c["text"] for c in io.cards if c] == LINES[10:]
    last = json.loads((folder / MANIFEST).read_text(encoding="utf-8").splitlines()[-1])
    assert last["n"] == 12 and last["errors"] > 0  # the mishearing is kept for the "before" word error rate
    assert await ReadingSession(folder, source).run(FakeIO()) == SAID_ALL_DONE


async def test_skip_and_stop(folder, source):
    io = FakeIO(read(LINES[0]), Heard("skip"), Heard("", stopped=True))
    assert await ReadingSession(folder, source).run(io) == "Saved 1 line. You've recorded 1 of 12."
    assert recorded(folder) == {1}


async def test_nothing_heard_twice_ends_it_and_typed_words_are_not_saved(folder, source):
    io = FakeIO(Heard(), Heard())
    assert await ReadingSession(folder, source).run(io) == "Saved 0 lines. You've recorded 0 of 12."
    io = FakeIO(Heard("Line 1 typed"), Heard())  # typed text has no audio: never a training sample
    await ReadingSession(folder, source).run(io)
    assert recorded(folder) == set()


def test_pick_and_progress(folder, source):
    lines = read_set(folder, source)
    assert pick(folder, lines)[0] == (1, LINES[0]) and len(pick(folder, lines)) == 10
    assert progress_line(folder, 12) == SAID_NONE


async def test_delete_asks_first(folder, source):
    await ReadingSession(folder, source).run(FakeIO(read(LINES[0]), read(LINES[1]), Heard("", stopped=True)))
    assert await DeleteSamplesSession(folder).run(FakeIO(Heard("no"))) == SAID_KEPT
    assert recorded(folder) == {1, 2}
    io = FakeIO(Heard("yes"))
    assert await DeleteSamplesSession(folder).run(io) == SAID_DELETED
    assert "Delete all 2" in io.said[0]
    assert recorded(folder) == set() and not (folder / MANIFEST).exists() and (folder / "lines.txt").exists()


def test_delete_removes_leftover_and_half_written_files(folder, source):
    read_set(folder, source)
    save_clip(folder, 1, LINES[0], CLIP)  # an old two-digit name, as if a save went wrong part way
    save_clip(folder, 2, LINES[1], CLIP, width=3)
    (folder / ".tmp-abc123").write_bytes(b"half a clip")
    assert recorded(folder) == {1, 2}
    assert delete_samples(folder) == 2
    assert sorted(p.name for p in folder.iterdir()) == ["lines.txt"]


async def test_a_failed_save_stops_and_clears_the_card(folder, source, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(voice_samples, "save_sample", broken)
    io = FakeIO(read(LINES[0]))
    assert await ReadingSession(folder, source).run(io) == SAID_SAVE_FAILED
    assert io.cards[-1] is None and recorded(folder) == set()


async def test_an_unreadable_set_says_so(tmp_path, folder, source, monkeypatch):
    def broken(*args):
        raise OSError("locked")

    monkeypatch.setattr(voice_samples, "read_set", broken)
    io = FakeIO(read(LINES[0]))
    assert await ReadingSession(folder, source).run(io) == SAID_NO_LINES
    assert io.cards == [] and io.said == []
    skill = VoiceSamplesSkill(source)
    ctx = SkillContext(settings=type("S", (), {"db_path": tmp_path / "data" / "arvex.db"})())
    skill.setup(ctx)
    assert await skill.run(ctx, "progress") == SAID_NO_LINES


def test_the_skill_routes_its_phrases_and_records_only_for_the_owner(tmp_path, source):
    assert VoiceSamplesSkill in discover()
    skill = VoiceSamplesSkill(source)
    ctx = SkillContext(settings=type("S", (), {"db_path": tmp_path / "data" / "arvex.db"})())
    assert skill.setup(ctx)
    session = skill.session(ctx, "ARVEX, record my reading set")
    assert isinstance(session, ReadingSession) and session.tier is Tier.CONFIRM
    assert isinstance(skill.session(ctx, "delete my voice samples"), DeleteSamplesSession)
    assert skill.session(ctx, "what is my reading set") is None
    assert skill.match("how many lines have I recorded") == "progress"
    assert skill.match("record a song") is None


async def test_progress_by_voice(tmp_path, source):
    skill = VoiceSamplesSkill(source)
    ctx = SkillContext(settings=type("S", (), {"db_path": tmp_path / "data" / "arvex.db"})())
    skill.setup(ctx)
    assert await skill.run(ctx, "progress") == SAID_NONE
    await ReadingSession(skill.folder, source).run(FakeIO(read(LINES[0]), Heard("", stopped=True)))
    assert await skill.run(ctx, "progress") == "You've recorded 1 of 12 lines. 11 to go."
