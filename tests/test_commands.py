import pytest

from arvex.commands import (
    face_command,
    face_reply,
    notes_source_command,
    sleep_command,
    wake_command,
    wake_up_command,
)


@pytest.mark.parametrize("text, source", [
    ("ARVEX, take notes from my mic only", "mic"),
    ("Notes from the mic only", "mic"),
    ("Use my mic only for meeting notes", "mic"),
    ("Meeting notes mic only", "mic"),
    ("Take notes from the microphone", "mic"),
    ("Take notes from PC sound only.", "pc"),
    ("Notes from the computer only", "pc"),
    ("Meeting notes PC sound only", "pc"),
    ("Use PC sound only for notes", "pc"),
    ("Take notes from system sound", "pc"),
    ("Take notes from both", "both"),
    ("Notes from mic and PC sound", "both"),
    ("Meeting notes both", "both"),
    ("Use both for meeting notes", "both"),
    ("Hey ARVEX, please take notes from my voice and the computer sound", "both"),
])
def test_notes_source_commands(text, source):
    assert notes_source_command(text) == source


@pytest.mark.parametrize("text", [
    "What does mic only mode do for meeting notes?",
    "Is PC sound only better for meeting notes?",
    "Why does the notes feature need both?",
    "My mic is broken.",
    "Take notes for the standup",
    "Take notes for the PC sound review",
    "Take notes from the PC sound review",
    "Take notes from both of the books I read before the very long meeting today",
    "Meeting notes",
    "Meeting notes please",
    "",
])
def test_other_requests_are_not_notes_source_commands(text):
    assert notes_source_command(text) is None


@pytest.mark.parametrize("text, design", [
    ("Change your face.", "next"),
    ("ARVEX, change your face please", "next"),
    ("Next face", "next"),
    ("Can you switch your look?", "next"),
    ("Try a different face", "next"),
    ("Switch to hologram.", "hologram"),
    ("Use the Jarvis face", "jarvis"),
    ("Show the lifelike face", "lifelike"),
    ("Go back to your normal face", "contour"),
    ("Switch to the wireframe", "jarvis"),
    ("Hey ARVEX, change to the realistic face", "lifelike"),
    ("Change the image, I mean the outer", "next"),
    ("Change avatar", "next"),
    ("Change your outer look", "next"),
    ("Show a different design", "next"),
    ("Change your appearance", "next"),
    ("Switch your skin to hologram", "hologram"),
])
def test_face_commands(text, design):
    assert face_command(text) == design


@pytest.mark.parametrize("text", [
    "What time is it?",
    "Why did you change your face?",
    "What does a hologram look like?",
    "Change the subject",
    "Show me the weather",
    "My face is sunburnt",
    "What face is this?",
    "Which image are you showing?",
    "Show me a picture of a cat",
    "Show me the picture of the beach",
    "Use a new style for my essay",
    "Next, look at my code",
    "Try to look at this file",
    "Can you tell me how to change a tyre on my car before the face of the storm hits tomorrow",
    "",
])
def test_other_requests_are_not_face_commands(text):
    assert face_command(text) is None


def test_face_reply():
    assert face_reply("next") == "Changing my face."
    assert face_reply("hologram") == "Switching to the hologram face."


@pytest.mark.parametrize("text, expected", [
    ("Stop listening for your name", "off"),
    ("ARVEX, go quiet.", "off"),
    ("Hey ARVEX, please go quiet", "off"),
    ("Could you stop listening for the wake word?", "off"),
    ("Listen for your name again", "on"),
    ("Please listen for your name again.", "on"),
    ("Start listening for your name", "on"),
    ("Listen for the wake word again", "on"),
])
def test_wake_commands(text, expected):
    assert wake_command(text) == expected


@pytest.mark.parametrize("text", [
    "stop", "stop listening", "go quiet in the meeting", "go quiet for an hour",
    "why did you stop listening", "what is your name", "can you listen for my name",
    "start the meeting notes", "stop listening for your name when the meeting starts and my phone rings",
    "",
])
def test_near_misses_are_not_wake_commands(text):
    assert wake_command(text) is None
@pytest.mark.parametrize("text", [
    "go to sleep", "OK Arvex, go to sleep.", "Arvex go to sleep now", "sleep", "sleep mode", "go to sleep mode",
    "goodnight Arvex", "good night", "take a rest", "time to sleep", "please go to sleep for a while",
])
def test_sleep_commands(text):
    assert sleep_command(text)


@pytest.mark.parametrize("text", [
    "I'm going to sleep", "how much sleep should I get", "remind me to go to sleep at 11",
    "my son won't go to sleep", "what is sleep mode", "sleep is important", "", "Arvex",
    "can you sleep", "are you able to rest", "Hi, rest", "nap", "do you sleep",
])
def test_other_speech_is_not_a_sleep_command(text):
    assert not sleep_command(text)


@pytest.mark.parametrize("text, expected", [
    ("wake up", True), ("Arvex, wake up!", True), ("are you there", True), ("I'm back", True),
    ("what's the time", False), ("wake me up at seven", False), ("", False),
])
def test_wake_up_command(text, expected):
    assert wake_up_command(text) is expected


@pytest.mark.parametrize("text", ["Arvex, open console", "open the console", "show console please",
                                  "Arvex, bring up the console", "console on", "open the terminal",
                                  "Turn on the console.", "turn the console on", "switch on the console",
                                  "launch the console", "show the console on screen four"])
def test_console_open(text):
    from arvex.commands import console_command

    assert console_command(text) == "open"


@pytest.mark.parametrize("text", ["hide the console", "Arvex close console", "minimise the console", "console off",
                                  "turn off the console", "turn the console off"])
def test_console_hide(text):
    from arvex.commands import console_command

    assert console_command(text) == "hide"


@pytest.mark.parametrize("text", ["what is a console", "open YouTube", "is the console open",
                                  "I bought a new games console", "open the console and tell me the weather"])
def test_not_console_commands(text):
    from arvex.commands import console_command

    assert console_command(text) is None
