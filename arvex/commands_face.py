# Face and screenshot commands, and what ARVEX says after them (part of arvex/commands.py, #1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS, _QUESTION_STARTS, _has

# Words that name each face design. "contour" is the reference figure.
FACE_NAMES = {
    "contour": ("contour", "normal", "default", "original", "usual", "first", "old"),
    "lifelike": ("lifelike", "life like", "realistic", "real", "particle", "human"),
    "hologram": ("hologram", "holographic", "holo"),
    "jarvis": ("jarvis", "wireframe", "wire frame", "hud", "mesh"),
}
# Names that are clearly a face design even without the word "face".
_DISTINCT = ("contour", "lifelike", "life like", "hologram", "holographic", "jarvis", "wireframe", "wire frame")
_VERBS = ("change", "switch", "swap", "use", "show", "turn", "go back", "try", "next", "another", "different")
# Other words people use for the face ("change the image, I mean the outer").
# Only as "your/the/a different ... image", never "a picture of a cat".
_LOOSE_FACE_WORDS = ("image", "picture", "appearance", "outer", "skin", "style", "design")  # "theme": #1239
_LOOSE_FACE = re.compile(r"\b(your|the|different|new|another|other)\s+(\w+\s+)?(" + "|".join(_LOOSE_FACE_WORDS)
                         + r")\b(?!\s+(of|for|in|on)\b)")

SPOKEN_FACE = {"contour": "my normal face", "lifelike": "the lifelike face", "hologram": "the hologram face",
               "jarvis": "the wireframe face"}


def face_command(text: str) -> str | None:
    """The face design a spoken request asks for, "next" for any other face, or None if it isn't one.

    "Change your face" and "next face" give "next"; "switch to hologram" and
    "use the Jarvis face" name a design. Questions that mention faces return None.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower())
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)  # the wake word, if it was heard
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if not any(_has(t, verb) for verb in _VERBS):
        return None
    named = [name for name, words in FACE_NAMES.items() if any(_has(t, w) for w in words)]
    # "look" only counts as "your look" or "a new look", so "next, look at this" isn't a command.
    your_look = re.search(r"\b(your|new|different|another) look\b", t) is not None
    about_face = (_has(t, "face") or _has(t, "avatar") or your_look or _LOOSE_FACE.search(t) is not None
                  or any(_has(t, w) for w in _DISTINCT))
    if not about_face:
        return None
    if len(named) == 1:
        return named[0]
    return "next"


_SAVE_ON = re.compile(r"\b(save|keep|start saving|start keeping)\b.*\b(screenshots|my screenshot)\b")
_SAVE_OFF = re.compile(r"\b(stop|never|don t|do not|no more|quit)\b.*\b(saving|keeping|save|keep)\b.*\bscreenshots?\b")
_SAVE_ASK = re.compile(r"^(are|do) you (saving|keeping|save|keep) (my |the )?screenshots?$")


def screenshot_command(text: str) -> str | None:
    """"on", "off" or "ask" for a spoken request about saving screenshots, or None if it isn't one."""
    t = re.sub(r"[^\w\s]", " ", text.lower())
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if _SAVE_ASK.match(t):
        return "ask"
    if t.startswith(_QUESTION_STARTS):
        return None
    if _SAVE_OFF.search(t):
        return "off"
    if _SAVE_ON.search(t):
        return "on"
    return None


def screenshot_reply(action: str, saving: bool) -> str:
    """What ARVEX says after a screenshot-saving request. `saving` is the setting once it has been applied."""
    if action == "ask":
        return "Yes, to the screenshots folder." if saving else "No, I only look and forget."
    if saving:
        return ("Right, I'll save screenshots to the screenshots folder. "
                "Say stop saving screenshots to turn that off.")
    return "Done. I won't keep any screenshots."


def face_reply(design: str) -> str:
    """What ARVEX says when it changes its face."""
    if design == "next":
        return "Changing my face."
    return f"Switching to {SPOKEN_FACE[design]}."
