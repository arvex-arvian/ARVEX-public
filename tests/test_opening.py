import asyncio
import json

import pytest

from arvex.opening import SAID_ALREADY_OFF, SAID_OFF, OpeningSound, load_saved, opening_command
from arvex.server import WEB_DIR


@pytest.mark.parametrize("text, expected", [
    ("change opening music", "next"),
    ("OK Arvex, change the opening music", "next"),
    ("Arvex, switch your startup sound please", "next"),
    ("next opening sound", "next"),
    ("use a different intro music", "next"),
    ("use the collapse opening music", "collapse"),
    ("switch the opening music to abyss", "abyss"),
    ("change opening music to number 8", "collapse"),
    ("opening music seven", "abyss"),
    ("turn off the opening music", "off"),
    ("turn the startup sound off", "off"),
    ("mute the opening music", "off"),
    ("don't play opening music", "off"),
    ("turn the opening music back on", "on"),
    ("turn on the startup sound", "on"),
])
def test_opening_commands(text, expected):
    assert opening_command(text) == expected


@pytest.mark.parametrize("text", [
    "play some music",
    "change the song",
    "what is the opening music?",
    "which opening music are you using",
    "why is the startup sound so loud",
    "I love the opening of that film",
    "change your face",
    "change opening music and then tell me a long story about the sea and the stars please",
])
def test_other_speech_is_not_an_opening_command(text):
    assert opening_command(text) is None


def test_next_cycles_between_the_two_sounds_and_saves(tmp_path):
    saved = tmp_path / "opening.json"
    opening = OpeningSound(WEB_DIR / "sounds", "abyss", saved)
    assert opening.change("next") == "Opening music changed to Collapse."
    assert opening.change("next") == "Opening music changed to Abyss."
    assert opening.change("collapse") == "Opening music changed to Collapse."
    assert json.loads(saved.read_text()) == {"sound": "collapse", "enabled": True}
    assert OpeningSound(WEB_DIR / "sounds", "abyss", saved).sound == "collapse"  # survives a restart


def test_off_and_on_are_remembered(tmp_path):
    saved = tmp_path / "opening.json"
    opening = OpeningSound(WEB_DIR / "sounds", "abyss", saved)
    assert opening.change("off") == SAID_OFF
    assert opening.change("off") == SAID_ALREADY_OFF
    assert OpeningSound(WEB_DIR / "sounds", "abyss", saved).enabled is False
    assert opening.change("on") == "Opening music is back on. It's Abyss."
    assert opening.change("on") == "Opening music is already on. It's Abyss."
    assert OpeningSound(WEB_DIR / "sounds", "abyss", saved).enabled is True


def test_setting_off_starts_without_music_until_turned_on(tmp_path):
    opening = OpeningSound(WEB_DIR / "sounds", "off", tmp_path / "opening.json")
    assert opening.enabled is False
    assert asyncio.run(opening.audio()) is None
    opening.change("collapse")  # choosing a sound turns it on
    assert opening.enabled and opening.sound == "collapse"


@pytest.mark.parametrize("content", ["not json", "[1, 2]", '{"sound": "banjo", "enabled": "yes"}'])
def test_a_broken_saved_file_is_ignored(tmp_path, content):
    saved = tmp_path / "opening.json"
    saved.write_text(content)
    assert load_saved(saved) == {}
    opening = OpeningSound(WEB_DIR / "sounds", "collapse", saved)
    assert (opening.sound, opening.enabled) == ("collapse", True)


def test_a_failed_save_keeps_the_choice_for_this_run(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    opening = OpeningSound(WEB_DIR / "sounds", "abyss", blocker / "opening.json")  # parent is a file
    assert opening.change("next") == "Opening music changed to Collapse."
    assert opening.sound == "collapse"


async def test_audio_reads_the_shipped_mp3s():
    for sound in ("abyss", "collapse"):
        opening = OpeningSound(WEB_DIR / "sounds", sound)
        audio = await opening.audio()
        assert audio is not None and len(audio) > 10_000
        assert audio[:3] == b"ID3" or audio[0] == 0xFF  # an MP3 the face can decode


async def test_a_missing_sound_file_gives_none(tmp_path):
    assert await OpeningSound(tmp_path, "abyss").audio() is None
