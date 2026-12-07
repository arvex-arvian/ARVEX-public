"""The #1962 before/after table from fixture logs: old, Claude-only and full Turn timing lines, and no turns."""

from datetime import datetime

import pytest

from arvex.skills import reply_speed_table
from arvex.skills.reply_speed_table import NO_TURNS, main, read_rows, table

from .test_skill_reply_speed import TODAY, line, write

OLD = line(TODAY, text=1.5, reply=8.4, voice=9.0, at="11:31:14,000")  # before #1962
CLAUDE_ONLY = line(TODAY, text=0.4, reply=1.2, voice=1.8, at="11:40:00,000").replace(
    " s\n", " s, claude 0.9/1.4 s, calls 2\n")


def full(kind, text, reply, voice, at, router=3, calls="0.6 s, calls 1"):
    return line(TODAY, text=text, reply=reply, voice=voice, at=at).replace(
        " s\n", f" s, router {router} ms, kind {kind}, claude {calls}\n")


def prompt(n, at):
    return (f"{TODAY.isoformat()} {at} INFO  arvex.brain: Claude read 9000 tokens from the cache, wrote 0 to it, "
            f"12 new, prompt {n}\n")


def rows_of(tmp_path, lines, since=None):
    return read_rows(write(tmp_path, lines), since)


def test_all_three_line_shapes_are_read(tmp_path):
    rows = rows_of(tmp_path, [OLD, CLAUDE_ONLY, full("chat", 0.4, 1.0, 1.5, "11:50:00,000")])
    assert [(r.kind, r.router, r.calls) for r in rows] == [(None, None, None), (None, None, 2), ("chat", 3, 1)]
    assert [round(r.brain, 1) for r in rows] == [6.9, 0.8, 0.6]
    assert [r.voice for r in rows] == [9.0, 1.8, 1.5]


def test_prompt_sizes_join_their_turn_even_after_the_filler_spoke(tmp_path):
    lines = [
        prompt(9100, "12:00:00,500"), full("chat", 0.4, 1.0, 1.5, "12:00:01,000"),
        # a tool turn: the first call is logged before the voice (the filler), the second after it
        prompt(9200, "12:01:00,500"), full("tools", 0.4, 1.4, 1.9, "12:01:01,000", calls="0.9 s, calls 1"),
        prompt(9300, "12:01:03,000"),
        f"{TODAY.isoformat()} 12:01:04,000 INFO  arvex.assistant: Claude calls this turn: claude 0.9/1.4 s, calls 2\n",
        # a typed turn's call is not a spoken turn and its prompt belongs to nobody
        prompt(9999, "12:02:00,000"),
        f"{TODAY.isoformat()} 12:02:01,000 INFO  arvex.assistant: Turn timing (from your typed message): "
        "text -, reply 1.0 s, voice 1.4 s, kind chat, claude 0.7 s, calls 1\n",
        prompt(9400, "12:03:00,500"), full("chat", 0.4, 1.0, 1.5, "12:03:01,000"),
    ]
    rows = rows_of(tmp_path, lines)
    assert [(r.kind, r.calls, r.prompts) for r in rows] == [
        ("chat", 1, [9100]), ("tools", 2, [9200, 9300]), ("chat", 1, [9400])]


def test_the_table_splits_chat_and_tool_turns_and_judges_the_brain_target(tmp_path):
    lines = [OLD]
    for i, reply in enumerate((1.0, 1.2, 1.4, 1.5, 2.4)):  # chat brain 0.6, 0.8, 1.0, 1.1, 2.0
        lines += [prompt(9000 + i, f"12:0{i}:00,000"), full("chat", 0.4, reply, reply + 0.5, f"12:0{i}:01,000")]
    for i, reply in enumerate((2.4, 3.4, 2.9)):  # tool brain 2.0, 3.0, 2.5
        lines.append(full("tools", 0.4, reply, reply + 0.5, f"12:1{i}:01,000", router=10 + i * 10,
                          calls="0.9/1.4 s, calls 2"))
    shown = table(rows_of(tmp_path, lines))
    assert shown.splitlines()[2:5] == [
        "| chat | 5 | 1.0 s | 2.0 s | 1.9 s | 2.9 s | 3 ms | 1.0 | 9,002 |",
        "| tools | 3 | 2.5 s | 3.0 s | 3.4 s | 3.9 s | 20 ms | 2.0 | - |",
        "| all | 9 | 2.0 s | 6.9 s | 2.9 s | 9.0 s | 3 ms | 1.4 | 9,002 |",  # the old line counts here only
    ]
    assert shown.endswith("met (5 chat turns).")


def test_a_slow_worst_chat_turn_misses_the_target(tmp_path):
    shown = table(rows_of(tmp_path, [full("chat", 0.4, 1.0, 1.5, "12:00:01,000"),
                                     full("chat", 0.4, 3.4, 3.9, "12:01:01,000")]))
    assert shown.endswith("missed (2 chat turns).")


def test_only_old_lines_still_make_a_table_with_no_verdict(tmp_path):
    shown = table(rows_of(tmp_path, [OLD]))
    assert "| chat | 0 | - | - | - | - | - | - | - |" in shown
    assert shown.endswith("no chat turns to judge yet.")


def test_since_leaves_out_earlier_turns_and_their_prompts(tmp_path):
    lines = [prompt(23000, "11:31:13,000"), OLD,
             prompt(9000, "12:00:00,000"), full("chat", 0.4, 1.0, 1.5, "12:00:01,000")]
    rows = rows_of(tmp_path, lines, since=datetime.fromisoformat(f"{TODAY.isoformat()} 12:00"))
    assert [(r.kind, r.prompts) for r in rows] == [("chat", [9000])]


@pytest.mark.parametrize("content", [None, "", "2026-10-27 09:00:00,000 INFO  arvex: started\n"])
def test_no_turns_says_so(tmp_path, capsys, content):
    path = tmp_path / "arvex.log"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert main(["--log", str(path)]) == 0
    assert capsys.readouterr().out.strip() == NO_TURNS


def test_rotated_files_are_read_oldest_first_and_the_command_prints_the_table(tmp_path, capsys):
    write(tmp_path, [full("tools", 0.4, 2.4, 2.9, "10:00:01,000")], name="arvex.log.1")
    path = write(tmp_path, [full("chat", 0.4, 1.0, 1.5, "12:00:01,000")])
    assert [r.kind for r in read_rows(path)] == ["tools", "chat"]
    assert main(["--log", str(path), "--since", f"{TODAY.isoformat()} 11:00"]) == 0
    out = capsys.readouterr().out
    assert "| chat | 1 |" in out and "| tools | 0 |" in out


def test_a_since_with_a_time_zone_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["--log", str(tmp_path / "arvex.log"), "--since", "2026-12-01T18:00+01:00"])
    assert "since" in capsys.readouterr().err


def test_no_transcript_words_reach_the_table(tmp_path):
    words = f"{TODAY.isoformat()} 12:00:00,000 INFO  arvex.assistant: Heard: secret plans for the party\n"
    shown = table(rows_of(tmp_path, [words, full("chat", 0.4, 1.0, 1.5, "12:00:01,000")]))
    assert "secret" not in shown and "party" not in shown


def test_the_default_log_is_arvexs_own(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(reply_speed_table, "log_file", lambda: tmp_path / "arvex.log")
    assert main([]) == 0
    assert capsys.readouterr().out.strip() == NO_TURNS
