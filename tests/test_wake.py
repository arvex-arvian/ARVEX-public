import pytest

from arvex.wake import WakeMatch, WakeWordMatcher


@pytest.fixture
def matcher():
    return WakeWordMatcher("arvex")


@pytest.mark.parametrize("heard", ["ARVEX", "Arvex.", "Hey Arvix", "our vex", "Harvex!", "okay, Arvex"])
def test_detects_common_transcriptions(matcher, heard):
    assert matcher.match(heard).detected


@pytest.mark.parametrize(
    "heard",
    [
        "", "hello there", "I was playing Apex Legends", "harvest moon", "what a vexing day",
        "Harvey, pass the salt", "Arvin is here", "Alex, come here", "Alexa play music", "hey", "hey Harvey",
        "what is the time arvex",
    ],
)
def test_ignores_other_speech(matcher, heard):
    assert not matcher.match(heard).detected


def test_returns_command_after_wake_word(matcher):
    match = matcher.match("Arvex, what's the time in London?")
    assert match.detected
    assert match.command == "what's the time in London"


def test_custom_wake_word():
    matcher = WakeWordMatcher("jarvis")
    assert matcher.match("Jarvis, lights on").command == "lights on"
    assert not matcher.match("arvex").detected


def test_wake_word_alone_has_no_command(matcher):
    match = matcher.match("Arvex.")
    assert match.detected and match.command == ""


def test_command_keeps_original_text_with_unicode(matcher):
    assert matcher.match("Arvex, play Beyoncé İstanbul mix").command == "play Beyoncé İstanbul mix"


@pytest.mark.parametrize("heard, near", [
    ("Harvest, what's the time?", True),
    ("What's the time, ARVEX?", True),
    ("Arvex, what's the time?", False),  # heard, so not a miss
    ("How are you?", False), ("Where are my keys?", False), ("Have you eaten?", False),
    ("I have a question", False), ("so what did you have for dinner", False), ("", False),
    ("Harvey, lights on", True),  # 83
    ("It's arrived", False), ("They've arrived", False),  # "arrived" 67: only x missing, but too far
    ("Travel plans", False),  # 67 against "aravex"
])
def test_near_miss_needs_the_wake_words_letters_not_only_a_score(matcher, heard, near):
    assert matcher.near_miss(heard, 70.0) is near


def test_near_miss_reuses_a_match_it_is_given(matcher):
    best = matcher.match("Harvest, what's the time?")
    assert matcher.near_miss("Harvest, what's the time?", 70.0, best)
    assert not matcher.near_miss("Harvest, what's the time?", 70.0, WakeMatch(False, score=10.0, heard="harvest"))


def test_near_miss_uses_a_custom_wake_word():
    matcher = WakeWordMatcher("jarvis")
    assert matcher.near_miss("Jervis, lights on", 70.0) and not matcher.near_miss("Are you there?", 70.0)


def test_custom_wake_word_is_normalised():
    assert WakeWordMatcher("Jarvis!").match("Jarvis, lights on").command == "lights on"
