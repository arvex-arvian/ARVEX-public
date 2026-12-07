"""Where a raw-clips edit cuts (#2083): silences, fillers, never mid-word, the 60 s trim at a sentence end."""

import random

import pytest

from arvex.youtube.rawedit_commands import heard_words
from arvex.youtube.rawedit_cuts import MAX_GAP, Piece, is_filler, keep_spans, rebase, sentences, trim_to
from arvex.youtube.words import Word, script_words


def talk(*items, start=0.0, word=0.4, gap=0.1):
    """Words one after another; a number in `items` is extra silence in seconds."""
    out, t = [], start
    for item in items:
        if isinstance(item, (int, float)):
            t += item
            continue
        out.append(Word(item, round(t, 3), round(t + word, 3)))
        t += word + gap
    return out


def inside(w, p):
    return p.start <= w.start and w.end <= p.end


def overlaps(w, p):
    return w.start < p.end and p.start < w.end


def test_a_silence_longer_than_the_limit_is_cut():
    words = talk("Hello", "there.", 1.5, "Next", "one.")
    pieces = keep_spans(words, 10.0)
    assert len(pieces) == 2
    assert pieces[0].end < words[2].start - 0.6 and pieces[1].start > words[1].end + 0.6
    assert pieces[0].start == 0.0 and pieces[0].end >= words[1].end + 0.2


def test_a_pause_inside_the_limit_is_kept():
    words = talk("Hello", MAX_GAP - 0.15, "there.")
    assert len(keep_spans(words, 10.0)) == 1


@pytest.mark.parametrize("filler", ["um", "Um,", "uh", "erm...", "umm", "Uhh"])
def test_a_filler_is_cut_and_never_reaches_the_words(filler):
    words = talk("So", filler, "yes.")
    pieces = keep_spans(words, 10.0)
    assert len(pieces) == 2
    assert pieces[0].end <= words[1].start and pieces[1].start >= words[1].end
    assert [w.word for w in rebase(pieces)] == ["So", "yes"]


def test_words_that_only_sound_like_fillers_stay():
    assert not any(is_filler(Word(w, 0, 1)) for w in ("umbrella", "uhm-hm", "ermine", "a", "I"))


def test_no_speech_keeps_nothing():
    assert keep_spans([], 5.0) == []
    assert keep_spans(talk("um", "uh"), 5.0) == []


def test_a_cut_never_lands_inside_a_word():
    rng = random.Random(2083)
    vocab = ["we", "build", "um", "ARVEX", "uh", "today.", "then", "it", "works!"]
    words, t = [], 0.0
    for _ in range(400):
        t += rng.choice([0.0, 0.05, 0.3, 0.59, 0.61, 1.2, 2.0])
        length = rng.uniform(0.1, 0.7)
        words.append(Word(rng.choice(vocab), round(t, 3), round(t + length, 3)))
        t += length
    pieces = keep_spans(words, t + 1)
    for w in words:
        for p in pieces:
            if overlaps(w, p):
                assert inside(w, p), (w, p)
                assert not is_filler(w)
    assert all(a.end <= b.start for a, b in zip(pieces, pieces[1:], strict=False))


def test_the_pads_stop_at_the_clip_ends():
    words = talk("Hi.", start=0.05) + talk("Bye.", start=1.9)
    pieces = keep_spans(words, 2.3)
    assert pieces[0].start == 0.0 and pieces[-1].end == 2.3


def sentences_of(n, per=6, clip=0, start=0.0):
    """`n` sentences of `per` words, 0.5 s a word with no long pauses, as one clip's pieces."""
    items = [f"s{k}w{j}" + ("." if j == per - 1 else "") for k in range(n) for j in range(per)]
    return keep_spans(talk(*items, start=start), 1e6, clip)


def test_a_long_edit_ends_at_the_last_sentence_inside_60_seconds():
    pieces = sentences_of(30)  # 90 s of speech
    out = trim_to(pieces)
    assert sum(p.seconds for p in out) <= 60.0
    assert out[-1].words[-1].word.endswith(".")
    assert sum(p.seconds for p in out) > 55.0  # not a sentence early


def test_the_trim_works_across_clips():
    pieces = sentences_of(12, clip=0) + sentences_of(12, clip=1)  # 36 s each
    out = trim_to(pieces)
    assert [p.clip for p in out] == [0, 1]
    assert sum(p.seconds for p in out) <= 60.0 and out[-1].words[-1].word.endswith(".")


def test_with_no_sentence_end_the_trim_keeps_whole_words():
    pieces = keep_spans(talk(*[f"w{i}" for i in range(200)]), 1e6)
    out = trim_to(pieces)
    assert 59.0 < sum(p.seconds for p in out) <= 60.0
    last = out[-1].words[-1]
    assert out[-1].end >= last.end


def test_a_short_edit_is_not_trimmed():
    pieces = sentences_of(3)
    assert trim_to(pieces) == pieces


def test_nothing_fits_when_one_word_is_longer_than_the_limit():
    assert trim_to([Piece(0, 0.0, 70.0, (Word("long.", 0.0, 69.0),))]) == []


def test_whisper_words_become_single_tokens_with_sane_times():
    timed = [("Hello", 0.0, 0.4), ("...", 0.4, 0.5), ("Mr. Smith", 0.5, 1.0), ("odd", float("nan"), 1.2),
             ("back", 1.3, 1.1)]
    assert heard_words(timed) == [Word("Hello", 0.0, 0.4), Word("Mr.", 0.5, 1.0), Word("Smith", 0.5, 1.0),
                                  Word("back", 1.3, 1.3)]


def test_the_rebased_words_follow_the_output_and_match_the_lines():
    pieces = keep_spans(talk("Hello", "there.", 3.0, "um", "Second", "line", "here!"), 30.0)
    words = rebase(pieces)
    total = sum(p.seconds for p in pieces)
    assert words[0].start < 0.2 and all(a.end <= b.start for a, b in zip(words, words[1:], strict=False))
    assert words[-1].end <= total
    lines = sentences(pieces)
    assert lines == ["Hello there.", "Second line here!"]
    # the preview's "media matches" check reads the lines back as these exact words
    assert [w for line in lines for w in script_words(line)] == [w.word for w in words]
