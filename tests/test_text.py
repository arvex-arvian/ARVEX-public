from arvex.text import CodeFenceFilter, SentenceChunker, clean_for_speech


def test_clean_for_speech_strips_markdown():
    text = "## Plan\n- **Bold** item with `code`\n- [a link](http://x.y)\n\n```py\nprint(1)\n```\nDone."
    assert clean_for_speech(text) == "Plan Bold item with code a link Done."


def test_chunker_yields_sentences_as_they_complete():
    chunker = SentenceChunker(min_chars=10)
    out = []
    for piece in ["Good eve", "ning, sir. The weather ", "looks fine today! And", " more"]:
        out += chunker.feed(piece)
    assert out == ["Good evening, sir.", "The weather looks fine today!"]
    assert chunker.flush() == ["And more"]
    assert chunker.flush() == []


def test_chunker_merges_short_fragments():
    chunker = SentenceChunker(min_chars=20)
    assert chunker.feed("Right. Here is what I found. ") == ["Right. Here is what I found."]


def test_chunker_does_not_split_abbreviations_or_decimals():
    chunker = SentenceChunker(min_chars=5)
    out = chunker.feed("Dr. Smith measured 3.5 metres, e.g. quite tall. Next one. ")
    assert out == ["Dr. Smith measured 3.5 metres, e.g. quite tall.", "Next one."]


def test_code_fence_filter_drops_blocks_split_across_deltas():
    fences = CodeFenceFilter()
    deltas = ["Here you go. `", "``python\nx = 1. y = 2\n", "``", "` That is all. Use `pip` now."]
    text = "".join(fences.feed(d) for d in deltas) + fences.flush()
    assert text == "Here you go.  That is all. Use `pip` now."


def test_code_fence_filter_drops_an_unclosed_block():
    fences = CodeFenceFilter()
    assert fences.feed("Sure. ```bash\nrm -rf") == "Sure. "
    assert fences.flush() == ""
    assert not fences.inside


def test_first_chunk_can_end_at_a_clause_so_the_voice_starts_sooner():
    chunker = SentenceChunker(first_clause_words=6)
    out = []
    for piece in ["The weather in Colombo today is warm, around 31 ", "degrees, with rain later. Bring an umbrella. "]:
        out += chunker.feed(piece)
    assert out == ["The weather in Colombo today is warm,", "around 31 degrees, with rain later."]
    assert chunker.flush() == ["Bring an umbrella."]


def test_first_clause_keeps_a_short_opening_sentence_with_it():
    chunker = SentenceChunker(first_clause_words=6)
    out = chunker.feed("Certainly, sir. The weather in Colombo today is warm, around 31 degrees. ")
    assert out == ["Certainly, sir. The weather in Colombo today is warm,"]
    assert chunker.flush() == ["around 31 degrees."]


def test_short_clauses_and_later_clauses_wait_for_the_sentence():
    chunker = SentenceChunker(first_clause_words=6)
    assert chunker.feed("Yes, sir, ") == []  # too few words to speak on their own
    assert chunker.feed("I have set the timer for ten minutes. Then, when it rings, ") == [
        "Yes, sir, I have set the timer for ten minutes."]
    assert chunker.flush() == ["Then, when it rings,"]
