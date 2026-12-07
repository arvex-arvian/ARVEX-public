"""Parsing spoken screen-look theme commands (#1239), and keeping them apart from the face commands."""

import pytest

from arvex.commands_face import face_command
from arvex.skills._theme_words import ThemeRequest, theme_command


@pytest.mark.parametrize(("text", "key"), [
    ("ARVEX, blue and green theme", "blue-green"),
    ("blue and green theme", "blue-green"),
    ("Switch to the burgundy and gold theme.", "burgundy-gold"),
    ("use white and rose", "white-rose"),
    ("white and rose", "white-rose"),
    ("ARVEX, white and rose.", "white-rose"),  # a bare name on its own (the designer's dialogue 3)
    ("white rose", "white-rose"),
    ("green and blue theme please", "blue-green"),
    ("put on the blue & purple theme", "blue-purple"),
    ("maroon and gold theme", "burgundy-gold"),
    ("can you switch to blue-purple", "blue-purple"),
    ("blue and green colours", "blue-green"),
])
def test_a_theme_by_name_or_alias(text, key):
    assert theme_command(text) == ThemeRequest("set", key)


@pytest.mark.parametrize("text", ["theme off", "Default theme", "normal theme", "normal colours",
                                  "turn the theme off", "switch to the default theme", "back to your normal colours",
                                  "no theme", "go back to the normal colors"])
def test_theme_off(text):
    assert theme_command(text) == ThemeRequest("off")


@pytest.mark.parametrize("text", ["list themes", "List your themes", "what themes do you have?",
                                  "which themes have you got", "change your theme", "change the theme",
                                  "change your colours", "tell me the themes"])
def test_list_themes(text):
    assert theme_command(text) == ThemeRequest("list")


@pytest.mark.parametrize("text", ["next theme", "Next theme.", "another theme", "switch to the next theme",
                                  "a different theme"])
def test_next_theme(text):
    assert theme_command(text) == ThemeRequest("next")


@pytest.mark.parametrize(("text", "said"), [
    ("pink theme", "pink"),
    ("red and black theme", "red and black"),
    ("switch to the dark theme", "dark"),
    ("switch to the neon cyber punk glow theme", ""),  # never read a longer name back
    ("use a new theme", ""),
])
def test_an_unknown_theme(text, said):
    assert theme_command(text) == ThemeRequest("unknown", said=said)


@pytest.mark.parametrize("text", [
    "I like the blue and green theme", "is the theme nice?", "what's a theme?",
    "the white and rose theme is too bright", "which theme are you on?", "does the theme change the lights?",
    "make yourself blue", "blue",
    "change your face", "next face", "change your look", "different style", "lights off", "party scene",
    "change the opening theme", "turn off the theme music", "use chrome", "set a timer for ten minutes", "",
    "theme", "blue and green and red", "switch to the blue and green theme and then tell me a long story about it",
])
def test_not_a_theme_command(text):
    assert theme_command(text) is None


@pytest.mark.parametrize("text", ["change your theme", "change the theme", "switch your theme", "next theme",
                                  "blue and green theme", "switch to the default theme", "use white and rose",
                                  "switch to the normal theme"])
def test_theme_sentences_no_longer_change_the_face(text):
    assert face_command(text) is None


@pytest.mark.parametrize(("text", "design"), [("change your face", "next"), ("next face", "next"),
                                              ("different style", "next"), ("change your look", "next"),
                                              ("switch to the hologram face", "hologram")])
def test_face_sentences_still_change_the_face(text, design):
    assert face_command(text) == design
    assert theme_command(text) is None
