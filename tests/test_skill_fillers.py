"""The shared filler stripper knows every one-word way Whisper spells "ARVEX" (#763)."""

import pytest

from arvex.skills import strip_fillers
from arvex.skills.accent import AccentSkill
from arvex.skills.coin import CoinSkill
from arvex.skills.phone import PhoneSkill
from arvex.skills.presence import PresenceSkill
from arvex.skills.reminders import snooze_minutes
from arvex.skills.timers import parse_command
from arvex.wake import DEFAULT_ALIASES

NAMES = [a for a in DEFAULT_ALIASES if " " not in a]

PHRASES = {
    "coin": ("flip a coin", lambda t: CoinSkill().match(t)),
    "presence": ("am I away?", lambda t: PresenceSkill().match(t)),
    "phone": ("pair my phone", lambda t: PhoneSkill().match(t)),
    "accent": ("how well do you hear me?", lambda t: AccentSkill().match(t)),
    "timers": ("cancel the pasta timer", parse_command),
    "reminders": ("snooze for ten minutes", snooze_minutes),
}


def test_every_single_word_alias_is_a_name():
    assert {"arvex", "arbex", "harvex", "arvax", "aravex"} <= set(NAMES)


@pytest.mark.parametrize("skill", sorted(PHRASES))
@pytest.mark.parametrize("name", NAMES)
def test_each_alias_gets_the_same_local_match(skill, name):
    phrase, match = PHRASES[skill]
    expected = match(f"Arvex, {phrase}")
    assert expected is not None
    assert match(f"{name.capitalize()}, {phrase}") == expected


@pytest.mark.parametrize("name", NAMES)
def test_alias_alone_is_stripped(name):
    assert strip_fillers(f"Hey {name}, please!") == ""


def test_two_word_aliases_keep_ordinary_words():
    assert strip_fillers("Flip a coin or not, are you our helper?") == "flip a coin or not are you our helper"
    assert CoinSkill().match("flip a coin or not") is None


def test_extra_words_are_whole_words_only():
    assert strip_fillers("Tell me now, sir", ("tell me", "now", "sir")) == ""
    assert strip_fillers("nowhere sirloin", ("now", "sir")) == "nowhere sirloin"
    assert strip_fillers("harvest arvexing") == "harvest arvexing"


def test_longer_extra_wins_over_its_part():
    assert strip_fillers("am I away right now", ("now", "right now")) == "am i away"
