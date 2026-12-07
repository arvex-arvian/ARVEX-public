"""What the banner skill says, and the words it listens for (moved out of `youtube_banners.py`, #1751)."""

from __future__ import annotations

import re

SAID_NO_PHOTOS = "There are no photos in the family folder, data private family, so I made no banners."
SAID_MAKING = "Making the channel banners now. I'll tell you when they're on the preview page."
SAID_ALREADY_MAKING = "I'm already making them. I'll tell you when they're ready."
SAID_READY = ("Channel banners are ready: {n} options each for {names}. Pick one at the PC, for example "
              "'use banner B for Byte'.")
SAID_MAKE_FAILED = "I couldn't make the banners: {why}."
SAID_NONE_YET = "There are no banners yet. Say 'make the channel banners'."
SAID_SHOWN = "The banners are on the preview page."
SAID_OPEN_IT = "Open {url} in the browser on this PC to see them."
SAID_UNKNOWN = "I run Nova, Byte and Revo."
SAID_NO_OPTION = "There's no banner {letter} for {name} yet. Say 'make the channel banners'."
SAID_NO_ID = "I don't know {name}'s channel id yet. Put it in YOUTUBE_CHANNEL_ID_{key} in the .env file."
SAID_ASK = ("This puts the family photo on {name} publicly and replaces its banner with banner {letter}. "
            "Change it?")
SAID_CHANGING = "Changing {name}'s banner now. I'll tell you when it's done."
SAID_BUSY = "I'm still changing a banner. I'll tell you when it's done."
SAID_NOT_NOW = "Okay, no banner changed."
SAID_DONE = "{name}'s banner is now banner {letter}."
SAID_FAILED = "{name}'s banner didn't change: {why}."
SAID_NOT_CONNECTED = ("{name}'s banner didn't change: YouTube isn't connected for this. Say 'connect YouTube', "
                      "and tick all four boxes.")
SAID_AT_THE_PC = "Do that at the PC, please."
ASK_SECONDS = 120.0  # a yes later than this changes nothing
CANCEL_SECONDS = 15.0  # a bare "cancel" this soon after the question was dropped is still for it

_LETTERS = {"a": "A", "eh": "A", "b": "B", "be": "B", "bee": "B", "c": "C", "see": "C", "sea": "C"}
_BANNERS = r"(?:the )?(?:youtube )?(?:channel )?banners"
_MAKE = re.compile(rf"(?:make|create|draw|do) (?:me )?{_BANNERS}(?: for (?:the|my|all) channels)?")
_SHOW = re.compile(rf"(?:show|open) (?:me )?{_BANNERS}|let me see {_BANNERS}")
_USE = re.compile(r"(?:use|pick|choose|set) (?:banner|option) (?P<letter>[a-z]+)(?: banner)? (?:for|on) "
                  r"(?P<name>[a-z]+)(?: channel)?")
_CANCEL = re.compile(r"cancel|never mind|cancel (?:the |that )?banners?(?: change)?")
_CANCEL_ALWAYS = re.compile(r"cancel (?:the |that )?banners?(?: change)?")
