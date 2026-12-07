"""The Shorts skill's spoken-request patterns and word lists, moved out of `shorts.py` (#1745); `shorts.py` imports
them back."""

from __future__ import annotations

import re

_NUMBER_WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]
_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_WRITE = re.compile(r"write (?:me )?a (?:youtube )?shorts? (?:about|on) (?P<topic>.+)")
_SHORTER_SCRIPT = re.compile(r"make the script shorter")
_SHORTER_IT = re.compile(r"make it shorter")
_READ = re.compile(r"read (?:me )?(?:the )?script(?: back)?")
_VOICE = re.compile(r"(?:make|record|do) (?:the |a )?voice ?over(?: for (?:the |this )?(?:short|script))?"
                    r"|voice (?:the )?(?:short|script)")
_MAKE = re.compile(r"make (?:a|an) (?P<channel>\w+) shorts? (?:about|on) (?P<topic>.+)")
# "write a dialogue short about X with Byte", "write a dialogue short byte versus a hacker about X",
# "make a revo dialogue short about X", "... about X in template T6 / in the dialogue style" (#1108)
_DIALOGUE = re.compile(r"(?:write|make) (?:me )?an? (?:(?P<who>\w+) )?dialogue shorts?"
                       r"(?: (?P<cast>\w+) (?:versus|vs|and) an? \w+)? (?:about|on) (?P<topic>.+)")
_DIALOGUE_TAIL = re.compile(r"(?P<topic>.+?)(?: with (?P<with>\w+))?"
                            r"(?: (?:in|using) (?:template (?:t ?6|six)|the (?:dialogue|two voice) style))?")
_DIALOGUE_CANCEL = frozenset({"cancel", "never mind", "nevermind", "forget it", "drop it"})
_WHICH_CHANNELS = re.compile(r"(?:which|what) channels do you (?:run|have)")
_WHEN_POST = re.compile(r"(?:when|what time) does (?P<channel>\w+) post")
# Words in a channel name's place that are not one: "make a YouTube Short about cats", "when does it post".
_NOT_A_CHANNEL = frozenset({
    "youtube", "new", "quick", "funny", "short", "shorts", "good", "little", "video", "fun", "cool", "great",
    "simple", "small", "big", "nice", "another", "real", "viral", "cute", "silly", "serious", "proper",
    "ai", "tech", "science", "tiktok", "instagram", "christmas", "holiday", "music", "news", "gaming", "cooking",
    "it", "that", "this", "he", "she", "they", "my", "our", "your", "the", "one",
})
_JARVIS = re.compile(r"jarvis", re.IGNORECASE)
_STYLES = re.compile(r"(?:which|what) (?:short )?(?:styles|templates) (?:do (?:we|you|i) have|are there)"
                     r"|list (?:the |our |your )?(?:short )?(?:styles|templates)")
_STYLE_CLEAR = re.compile(r"use the usual style|no template|drop the template|clear the template")
_USE = re.compile(r"(?:use|pick|switch to|choose|go with) (?:(?P<which>a template|the template)"
                  r"|template (?P<a>\w+(?: \w+)?)|the (?P<b>.+?) (?:template|style)|(?P<c>.+?) style)"
                  r"(?: for (?:the |my )?next short)?")
_STYLED_TOPIC = re.compile(r"(?P<topic>.+?) (?:in|using) (?:template (?P<a>\w+(?: \w+)?)"
                           r"|the (?P<b>.+?) (?:style|template)|(?P<c>.+?) style)")
_DEFAULT_SET = re.compile(r"(?:make|set) (?P<which>.+?) (?:the |as )?(?:default|usual)(?: template| style)?"
                          r" (?:for|on) (?P<channel>\w+)|go back to (?P<back>.+?) for (?P<channel2>\w+)")
_TEMPLATE_OF = re.compile(r"(?:what|which) (?:template|style) does (?P<channel>\w+) use")
