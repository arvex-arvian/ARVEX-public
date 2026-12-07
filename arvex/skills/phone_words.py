"""What the iPhone app skill listens for and the lines it says (pairing, toolbars, alerts, quick actions).

Moved out of `phone.py` (#1750), which re-exports the public names.
"""

from __future__ import annotations

import re

from . import strip_fillers

_EXTRA = ("can you", "could you", "will you", "would you", "now")
_PHONE = r"(?:my |the |a |new |an )*(?:phone|iphone|mobile)"
_PAIR = re.compile(rf"(?:pair|connect|link|add) {_PHONE}|(?:{_PHONE} )?pairing code")
_TOOLBARS = r"(?:the |my |phone )*(?:tool ?bars?|controls|buttons|menu)"
_OPEN_TOOLBARS = re.compile(rf"(?:open|show|bring back|display) {_TOOLBARS}(?: on (?:my |the )?{_PHONE})?")
_CLOSE_TOOLBARS = re.compile(rf"(?:close|hide|remove) {_TOOLBARS}(?: on (?:my |the )?{_PHONE})?")
_ALERTS = rf"(?:the |my )*{_PHONE} (?:alerts?|notifications?)"
_TEST_ALERT = re.compile(rf"send (?:me )?a test (?:alert|notification) to {_PHONE}")
_ALERTS_OFF = re.compile(rf"(?:turn {_ALERTS} off|turn off {_ALERTS}|(?:stop|disable|mute) {_ALERTS})")
_ALERTS_ON = re.compile(rf"(?:turn {_ALERTS} on|turn on {_ALERTS}|(?:start|enable|resume) {_ALERTS})")
NO_ALERTS_YET = "No phone has alerts turned on yet."
ALERTS_ARE_OFF = "Phone alerts are off."
TEST_TEXT = "Test alert"  # never sent: the push says only that ARVEX has an update
PUSH_SAID = {"sent": "Test alert sent.", "dry_run": "Dry run: nothing was sent.",
             "held": "Quiet hours are on, so I'll send it when they end.",
             "limited": "That's the hourly limit for phone alerts.",
             "not_configured": NO_ALERTS_YET, "failed": "I couldn't reach your phone."}
_CONNECTED = re.compile(rf"(?:is|are) {_PHONE}s? (?:connected|online|paired|linked)(?: to)?")
_QUICK = r"(?:the |my )*quick actions?"
_OPEN_QUICK = re.compile(rf"(?:open|show|bring up) {_QUICK}(?: on (?:my |the )?{_PHONE})?")
_CLOSE_QUICK = re.compile(rf"(?:close|hide) {_QUICK}(?: on (?:my |the )?{_PHONE})?")
# The phone's hands-free mic (#1970). Never "stop listening (for your name)" or "go quiet": the PC's wake word.
_HANDS_FREE = r"(?:the )?hands ?free(?: mode)?"
_ON_PHONE = rf"(?: on (?:my |the )?{_PHONE})?"
_HANDS_FREE_ON = re.compile(rf"(?:turn on {_HANDS_FREE}|turn {_HANDS_FREE} on|{_HANDS_FREE} on|start {_HANDS_FREE})"
                            rf"{_ON_PHONE}")
_HANDS_FREE_OFF = re.compile(rf"(?:turn off {_HANDS_FREE}|turn {_HANDS_FREE} off|{_HANDS_FREE} off"
                             rf"|stop {_HANDS_FREE}){_ON_PHONE}")
HANDS_FREE_SAID = {True: "Hands-free is on. Say ARVEX when you need me, and keep the app open.",
                   False: "Hands-free is off. Tap Talk when you need me."}
HANDS_FREE_AT_PC = "Hands-free is a phone setting. Say it to the phone, or tap Hands-free there."
_COUNTS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]
PAIR_AT_PC = "Pair a new phone at the PC: say \"pair my phone\" there."
_FORGET =re.compile(rf"(?:forget|unpair|remove|disconnect) (?:all )?(?:my |the )*(?:phones|iphones|{_PHONE}s?)")


def _plain(text: str) -> str:
    return strip_fillers(text, _EXTRA)


def phones_line(paired: int, online: int) -> str:
    """The answer to "is my phone connected?" from two counts, e.g. "One phone paired, and it's online." """
    if paired == 0:
        return "No phone is paired."
    count = _COUNTS[paired] if paired < len(_COUNTS) else str(paired)
    head = f"{count} phone{'' if paired == 1 else 's'} paired"
    if online == 0:
        return f"{head}, but it isn't online right now." if paired == 1 else f"{head}, but none are online right now."
    if paired == 1:
        return f"{head}, and it's online."
    if online >= paired:
        return f"{head}, and all are online."
    return f"{head}, and {_COUNTS[online].lower() if online < len(_COUNTS) else online} online now."


def spoken_code(code: str) -> str:
    """ "ABCD2345" as "A B C D, 2 3 4 5": easy to read on the face and clear when spoken."""
    half = len(code) // 2
    return f"{' '.join(code[:half])}, {' '.join(code[half:])}"


class PhoneWords:
    """What `PhoneSkill` takes from what was said."""

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _FORGET.fullmatch(t):
            return "forget"
        if _CONNECTED.fullmatch(t):
            return "connected"
        if _TEST_ALERT.fullmatch(t):
            return "push test"
        if _ALERTS_OFF.fullmatch(t):
            return "push off"
        if _ALERTS_ON.fullmatch(t):
            return "push on"
        if _PAIR.fullmatch(t):
            return "pair"
        if _OPEN_QUICK.fullmatch(t):
            return "quick on"
        if _CLOSE_QUICK.fullmatch(t):
            return "quick off"
        if _OPEN_TOOLBARS.fullmatch(t):
            return "toolbars on"
        if _CLOSE_TOOLBARS.fullmatch(t):
            return "toolbars off"
        if _HANDS_FREE_ON.fullmatch(t):
            return "hands_free on"
        if _HANDS_FREE_OFF.fullmatch(t):
            return "hands_free off"
        return None
