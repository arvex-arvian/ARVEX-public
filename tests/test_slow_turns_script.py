"""scripts/slow_turns.py: the slow spoken turns in ARVEX's log, labelled phantom or real (#2004)."""

from __future__ import annotations

import logging
import time

from arvex.assistant_parts.types import TurnTiming
from arvex.console import LOG_FORMAT
from arvex.slowness import SpeedLog
from scripts.slow_turns import main, read_lines, slow_turns

HEARD = "{t} INFO     arvex.assistant: Heard: speech 1.8 s, mic peak 0.40, mic average 0.05, room 0.010, " \
        "confidence 0.91, model small.en"
ECHO = "{t} INFO     arvex.assistant: ignored ARVEX's own voice (text)"
STRANGER = "{t} INFO     arvex.speakergate: ignored an unknown voice (score 0.21)"
SLOW = "{t} INFO     arvex.slowness: Slow reply (9.1 s): The AI service took 7.6 s to start answering: a slow " \
       "network or a busy service. The laptop's CPU was 93% busy, which slows everything."
TURN = "{t} INFO     arvex.assistant: Turn timing (from the end of your pause): text 1.0 s, reply 8.6 s, voice " \
       "9.1 s, router 12 ms, kind chat, claude 7.1 s, calls 1"
QUICK = "{t} INFO     arvex.assistant: Turn timing (from the end of your pause): text 0.8 s, reply 1.5 s, voice 2.0 s"
TYPED = "{t} INFO     arvex.assistant: Turn timing (from your typed message): text -, reply 9.0 s, voice 9.5 s"


def at(clock: str) -> str:
    return f"2026-11-24 {clock},000"


def test_a_slow_turn_with_fresh_speech_is_real_with_its_steps_cpu_and_reason():
    (turn,) = slow_turns([HEARD.format(t=at("13:16:00")), SLOW.format(t=at("13:16:08")), TURN.format(t=at("13:16:08"))])
    assert turn.label == "real" and turn.kind == "voice"
    assert turn.steps == {"stt": 1.0, "brain": 7.6, "voice": 0.5} and turn.slowest == "brain"
    assert (turn.claude, turn.cpu, turn.why_slow) == ("7.1", "93%", "brain")


def test_a_turn_with_no_heard_line_since_the_last_turn_is_phantom():
    lines = [HEARD.format(t=at("13:15:00")), QUICK.format(t=at("13:15:02")), TURN.format(t=at("13:17:00"))]
    (turn,) = slow_turns(lines)
    assert turn.label == "phantom" and turn.cpu == "-" and turn.why_slow == "-"


def test_speech_that_was_ignored_as_arvexs_own_voice_does_not_count_as_fresh():
    (turn,) = slow_turns([HEARD.format(t=at("13:18:00")), ECHO.format(t=at("13:18:01")), TURN.format(t=at("13:18:30"))])
    assert turn.label == "phantom"


def test_speech_the_speaker_gate_ignored_as_an_unknown_voice_does_not_count_as_fresh():
    lines = [HEARD.format(t=at("13:18:40")), STRANGER.format(t=at("13:18:41")), TURN.format(t=at("13:18:50"))]
    (turn,) = slow_turns(lines)
    assert turn.label == "phantom"


def test_a_turn_slow_in_voice_and_text_gets_the_bug_watchers_voice_label():
    both = TURN.format(t=at("13:19:30")).replace("text 1.0 s", "text 3.5 s")
    (turn,) = slow_turns([HEARD.format(t=at("13:19:20")), both])
    assert turn.kind == "voice"


def test_the_reply_step_is_named_skill_without_claude_and_reply_in_lines_too_old_to_tell():
    skill = TURN.format(t=at("13:19:50")).replace(", kind chat, claude 7.1 s, calls 1", "")
    old = TURN.format(t=at("13:19:55")).replace(", router 12 ms, kind chat, claude 7.1 s, calls 1", "")
    slow_skill = SLOW.format(t=at("13:19:50")).replace("The AI service took", "The timer command took")
    skill_turn, old_turn = slow_turns([slow_skill, skill, old])
    assert (skill_turn.slowest, skill_turn.why_slow, skill_turn.claude) == ("skill", "skill", "-")
    assert old_turn.slowest == "reply"


def test_a_typed_turn_is_never_listed_but_uses_up_the_heard_line():
    lines = [HEARD.format(t=at("13:19:00")), TYPED.format(t=at("13:19:09")), TURN.format(t=at("13:19:40"))]
    assert [t.label for t in slow_turns(lines)] == ["phantom"]


def test_quick_turns_and_other_lines_are_left_out_and_a_slow_text_step_is_named():
    text_slow = TURN.format(t=at("13:20:05")).replace("text 1.0 s, reply 8.6 s, voice 9.1 s",
                                                     "text 3.4 s, reply 4.0 s, voice 4.6 s")
    lines = ["  a traceback line", HEARD.format(t=at("13:20:00")), QUICK.format(t=at("13:20:02")),
             HEARD.format(t=at("13:20:04")), text_slow]
    (turn,) = slow_turns(lines)
    assert turn.kind == "text" and turn.slowest == "stt" and turn.label == "real"


def test_an_older_slow_reply_line_is_not_taken_for_this_turns_reason():
    lines = [SLOW.format(t=at("13:21:00")), HEARD.format(t=at("13:21:10")), TURN.format(t=at("13:21:20"))]
    (turn,) = slow_turns(lines)
    assert (turn.cpu, turn.why_slow) == ("-", "-")


def test_reads_the_lines_arvex_really_writes(caplog):
    caplog.set_level(logging.INFO)
    speed = SpeedLog(cpu=lambda: 20.0)
    now = time.monotonic()
    timing = TurnTiming(now - 9.0, now - 8.0, speed=speed, calls=lambda: [6.5], kind=lambda: "chat")
    timing.first_words = now - 0.4
    timing.log_voice()
    fmt = logging.Formatter(LOG_FORMAT)
    lines = [HEARD.format(t=at("13:22:00"))] + [fmt.format(r) for r in caplog.records]
    (turn,) = slow_turns(lines)
    assert turn.kind == "voice" and turn.slowest == "brain" and turn.claude == "6.5"
    assert (turn.cpu, turn.why_slow, turn.label) == ("<85%", "brain", "real")


def test_rotated_files_are_read_oldest_first_and_the_window_is_kept(tmp_path, capsys):
    log = tmp_path / "arvex.log"
    (tmp_path / "arvex.log.1").write_text(HEARD.format(t=at("13:16:00")) + "\n" + TURN.format(t=at("13:16:08")) + "\n",
                                          encoding="utf-8")
    log.write_text(TURN.format(t=at("13:30:00")) + "\n", encoding="utf-8")
    assert [line[11:19] for line in read_lines(log)] == ["13:16:00", "13:16:08", "13:30:00"]
    assert main(["--log", str(log), "--day", "2026-11-24", "--start", "13:16", "--end", "13:24"]) == 0
    out = capsys.readouterr().out
    assert "13:16:08" in out and "13:30:00" not in out and "1 slow spoken turns: 0 phantom, 1 real." in out


def test_a_missing_log_says_so_instead_of_an_empty_list(tmp_path, capsys):
    assert main(["--log", str(tmp_path / "arvex.log")]) == 1
    assert "rotated away" in capsys.readouterr().err
