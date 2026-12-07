"""Accent check (#679): scoring, report, suggestions, --apply, recommendation. No mic, model or network."""

import datetime
import json
from types import SimpleNamespace

import numpy as np
import pytest

from arvex import accent
from arvex.accent import Clip, ModelRow, Result, Suggestions
from arvex.audio import SAMPLE_RATE


def errors(expected, heard):
    return accent.score(expected, heard)[0]


def test_contractions_count_as_the_same_words():
    assert errors("I'm ready", "I am ready") == 0
    assert errors("I've done it, I'll go", "I have done it I will go") == 0
    assert errors("Don't stop, it's fine", "do not stop it is fine") == 0


def test_numbers_and_times_are_digits():
    assert accent.normalise("Seven thirty p.m.") == ["7", "30", "pm"]
    assert errors("Remind me at 7:30 pm", "Remind me at seven thirty p.m.") == 0
    assert accent.normalise("twenty-five minutes") == ["25", "minutes"]
    assert accent.normalise("twenty five minutes") == ["25", "minutes"]
    assert accent.normalise("the 10 o'clock timer") == ["the", "10", "timer"]
    assert accent.normalise("1,000") == ["1000"]


def test_real_mishears_are_counted():
    assert errors("what does the fox say", "what does the fur say") == 1
    assert errors("turn the lights on", "turn the light on") == 1
    assert errors("one two three", "one three") == 1  # a missed word
    assert errors("one two", "one two three") == 1  # an extra word


def test_align_and_wer():
    pairs = accent.align(["a", "b", "c"], ["a", "x", "c", "d"])
    assert accent.wer(pairs) == (2, 3)
    assert accent.wer([]) == (0, 0)


class FakeTranscriber:
    """Answers from a script; load() can fail or fall back like WhisperTranscriber does."""

    def __init__(self, name, answers, fallback=None, fail_load=False):
        self.model_name, self.device = name, "cpu"
        self.vocabulary, self.fixups = ["x"], {"x": "y"}
        self._answers, self._fallback, self._fail = answers, fallback, fail_load
        self.seen = []

    def load(self):
        if self._fail:
            raise OSError("no network")
        if self._fallback:
            self.model_name = self._fallback

    async def transcribe(self, audio, hint=""):
        self.seen.append((bool(self.vocabulary), bool(self.fixups)))
        return self._answers(int(audio[0] * 1000), bool(self.vocabulary))


def clips(*lines):
    return [Clip(i, text, np.full(10, i / 1000, dtype=np.float32)) for i, text in enumerate(lines)]


async def test_run_check_scores_both_passes_and_times_only_decodes():
    ticks = iter(range(1000))
    lines = clips("open Chrome please", "what is the time")

    def answers(i, with_prompt):
        first = "open chrome please" if with_prompt else "open crow please"
        return [first, "what is the time"][i]

    made = {}

    def make(name):
        made[name] = FakeTranscriber(name, answers)
        return made[name]

    rows = await accent.run_check(lines, ["small.en"], make, ["ARVEX"], {"a": "b"}, clock=lambda: next(ticks))
    row = rows[0]
    assert row.loaded and row.model == "small.en"
    assert row.wer == pytest.approx(100 * 1 / 7)
    assert row.wer_prompt == 0
    assert row.sec == 1.0  # clock moves 1 per call pair, only the timed decodes
    # warm-up and pass A had no vocabulary or fix-ups; pass B had both, on the same instance
    assert made["small.en"].seen == [(False, False)] * 3 + [(True, True)] * 2


async def test_a_model_that_fell_back_is_marked_not_loaded():
    rows = await accent.run_check(clips("a b"), ["medium.en"],
                                  lambda n: FakeTranscriber(n, lambda i, p: "a b", fallback="base.en"), [], {})
    assert not rows[0].loaded and "base.en" in rows[0].note
    assert accent.recommend(rows) is None


async def test_a_failing_model_does_not_lose_the_others():
    def make(name):
        return FakeTranscriber(name, lambda i, p: "a b", fail_load=name == "medium.en")

    rows = await accent.run_check(clips("a b"), ["medium.en", "small.en"], make, [], {})
    assert [r.loaded for r in rows] == [False, True]


def row(model, wer_prompt, sec, loaded=True):
    return ModelRow(model, loaded=loaded, wer_prompt=wer_prompt, sec=sec)


def test_recommend_best_wer_among_fast_enough():
    rows = [row("small.en", 6, 0.5), row("medium.en", 3, 1.4), row("large-v3-turbo", 1, 2.5)]
    assert accent.recommend(rows) == "medium.en"


def test_recommend_tie_goes_to_the_faster_model():
    assert accent.recommend([row("medium.en", 4.0, 1.4), row("small.en", 4.9, 0.5)]) == "small.en"
    assert accent.recommend([row("medium.en", 4.0, 1.4), row("small.en", 5.2, 0.5)]) == "medium.en"


def test_recommend_none_when_all_too_slow_or_not_loaded():
    assert accent.recommend([row("a", 1, 2.0), row("b", 2, 3.0)]) is None
    assert accent.recommend([row("a", 1, 0.1, loaded=False)]) is None
    text = accent.recommendation_text(None)
    assert "keeping small.en" in text and "ARVEX_WHISPER_MODEL=small.en" in text


def results(*pairs):
    return [Result(e, h) for e, h in pairs]


def test_repeated_name_mishear_becomes_a_fixup_but_common_words_do_not():
    found = accent.suggest(results(
        ("ARVEX, open Chrome", "our vex open Chrome"),
        ("Hey ARVEX, what time is it", "hey our vex what time is it"),
        ("What does the fox say", "what does the fur say"),
        ("Where is the fox", "where is the fur"),
    ), [], {})
    assert found.fixups == [("our vex", "ARVEX")]
    assert ("fur", "fox", 2) in found.mishears


def test_a_single_mishear_is_not_enough_and_a_word_in_the_lines_is_never_fixed():
    once = accent.suggest(results(("ARVEX, open it", "arbex open it")), [], {})
    assert once.fixups == []
    # "light" is said in the lines, so turning it into a name would break normal speech
    said = accent.suggest(results(("Call Dilshan", "call light"), ("Ask Dilshan", "ask light"),
                                  ("Turn on the light", "turn on the light")), [], {})
    assert said.fixups == []


def test_known_fixups_are_not_suggested_again():
    runs = results(("ARVEX, go", "arbex go"), ("ARVEX, stop", "arbex stop"))
    assert accent.suggest(runs, [], {"arbex": "ARVEX"}).fixups == []
    assert accent.suggest(runs, [], {}).fixups == [("arbex", "ARVEX")]


def test_missed_name_becomes_vocabulary_only_if_new():
    runs = results(("Call Tailscale now", "call tail scale now"), ("Open Hisense", "open hi sense"))
    found = accent.suggest(runs, ["Tailscale"], {})
    assert found.vocabulary == []  # Tailscale is in the vocabulary, Hisense is built in
    assert accent.suggest(runs, [], {}).vocabulary == ["Tailscale"]
    heard_right = results(("Call Tailscale now", "call tailscale now"))
    assert accent.suggest(heard_right, [], {}).vocabulary == []


def ask_with(answer):
    asked = []
    return asked, lambda prompt: asked.append(prompt) or answer


def test_apply_yes_appends_only_new_lines(tmp_path):
    (tmp_path / "fixups.txt").write_text("acex => ARVEX", encoding="utf-8")  # no trailing newline
    (tmp_path / "vocabulary.txt").write_text("Tailscale\n", encoding="utf-8")
    suggestions = Suggestions(fixups=[("our vex", "ARVEX"), ("ACEX", "ARVEX")], vocabulary=["tailscale", "Sinhala"])
    asked, ask = ask_with("y")
    added = accent.apply(suggestions, tmp_path, ask, lambda _m: None)
    assert added == ["our vex => ARVEX", "Sinhala"]
    assert (tmp_path / "fixups.txt").read_text(encoding="utf-8") == "acex => ARVEX\nour vex => ARVEX\n"
    assert (tmp_path / "vocabulary.txt").read_text(encoding="utf-8") == "Tailscale\nSinhala\n"
    assert len(asked) == 1
    assert accent.apply(suggestions, tmp_path, ask, lambda _m: None) == []  # a second run adds nothing
    assert len(asked) == 1  # and doesn't even ask


def test_apply_no_changes_nothing(tmp_path):
    asked, ask = ask_with("")
    suggestions = Suggestions(fixups=[("a b", "ARVEX")], vocabulary=["Foo"])
    assert accent.apply(suggestions, tmp_path, ask, lambda _m: None) == []
    assert not (tmp_path / "fixups.txt").exists() and not (tmp_path / "vocabulary.txt").exists()
    assert len(asked) == 1


def sample_rows():
    return [ModelRow("small.en", device="cpu", wer=8.0, wer_prompt=5.7, sec=0.5,
                     results=[Result("what does the fox say", "what does the fur say")]),
            ModelRow("medium.en", loaded=False, note="didn't load (ARVEX would have used base.en)")]


def test_report_has_table_worst_lines_and_the_env_line():
    text = accent.render_report(sample_rows(), "small.en", Suggestions(), datetime.date(2026, 10, 26))
    assert "| small.en | cpu | 8.0% | 5.7% | 0.50 |" in text
    assert "didn't load" in text
    assert "1 wrong: \"what does the fox say\" heard as \"what does the fur say\"" in text
    assert "ARVEX_WHISPER_MODEL=small.en" in text


def test_write_report_makes_both_files(tmp_path):
    day = datetime.date(2026, 10, 26)
    path = accent.write_report(tmp_path / "accent", sample_rows(), "small.en", Suggestions(), day)
    data = json.loads((path.parent / "report.json").read_text(encoding="utf-8"))
    assert data["recommended"] == "small.en" and [r["model"] for r in data["rows"]] == ["small.en"]
    assert path.read_text(encoding="utf-8").startswith("# Accent check, 2026-10-26")


def settings_for(tmp_path, port=8765):
    return SimpleNamespace(db_path=tmp_path / "arvex.db", port=port, mic_device=None, whisper_device="cpu",
                           whisper_compute_type="int8", whisper_beam_size=1)


def test_save_and_load_clips_round_trip(tmp_path):
    audio = (np.sin(np.linspace(0, 200, SAMPLE_RATE)) * 0.5).astype(np.float32)
    accent.save_clip(tmp_path, 3, "Open Chrome", audio)
    (tmp_path / "04.wav").write_bytes(b"not a wav")  # a broken file is skipped, not fatal
    loaded = accent.load_clips(tmp_path)
    assert [(c.index, c.expected) for c in loaded] == [(3, "Open Chrome")]
    assert loaded[0].audio.size == audio.size


def test_lines_are_copied_on_first_run_and_are_short_commands(tmp_path):
    lines = accent.read_lines(tmp_path)
    assert (tmp_path / "lines.txt").is_file()
    assert 20 <= len(lines) <= 30 and all(len(line.split()) <= 12 for line in lines)
    for word in ("ARVEX", "Arvian", "Dilshan", "Melbourne", "Hisense", "Tailscale", "fox", "fur", "lights", "light"):
        assert any(word in line for line in lines), word
    (tmp_path / "lines.txt").write_text("my own line\n", encoding="utf-8")
    assert accent.read_lines(tmp_path) == ["my own line"]  # an edited copy wins


async def test_record_refuses_while_arvex_is_running(tmp_path):
    said = []
    code = await accent.record(settings_for(tmp_path), say=said.append, running=lambda port: port == 8765)
    assert code == 1 and "Close ARVEX first" in said[0]
    assert not (tmp_path / "accent").exists()


async def test_check_without_recordings_says_how_to_record(tmp_path):
    said = []
    assert await accent.check(settings_for(tmp_path), ["small.en"], False, say=said.append) == 1
    assert "record" in said[0]


async def test_check_end_to_end_with_a_fake_model(tmp_path):
    settings = settings_for(tmp_path)
    folder = accent.accent_folder(settings)
    for n, text in enumerate(["ARVEX, go", "ARVEX, stop"], start=1):
        accent.save_clip(folder, n, text, np.full(1600, n / 100, dtype=np.float32))
    said = []
    code = await accent.check(settings, ["small.en"], True, ask=lambda _p: "y", say=said.append,
                              make=lambda n: FakeTranscriber(n, lambda i, p: "arbex go" if i == 10 else "arbex stop"))
    assert code == 0
    assert (folder / "report.md").is_file()
    assert "arbex => ARVEX" in (tmp_path / "fixups.txt").read_text(encoding="utf-8")
    assert not (tmp_path / ".env").exists()
    assert "I'd stay on small.en" in accent.read_result(folder)
