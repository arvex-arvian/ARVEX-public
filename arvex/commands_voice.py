# Voice commands: my voice or the normal one, the voice presets, and which voice is on.
# Part of arvex/commands.py (#1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS, _QUESTION_STARTS, _has
from .voices import PRESETS, VoicePreset

_DILSHAN = r"\b(dilshan|dilshans|dilshaan|delshan)\b"  # "change voice to Dilshan", "use Dilshan's voice"
# "Change the character's voice" is the AI character's voice (#933, skills/character_channel.py), never ARVEX's.
_CHARACTER = r"\b(characters?|bytes?|bites?|owls?)\b"  # "bite": how speech-to-text may hear "Byte"
# "use your own voice for Shorts" picks the Shorts voiceover voice (#1054), not ARVEX's live voice.
_SHORTS_VOICE = r"\b(shorts?|voiceover|voice over)\b"


def voice_command(text: str) -> str | None:
    """"clone" for "use my voice", "edge" for "use your normal voice", else None.

    Strict: it needs a switching word and "voice", so "what voice is this?" is left for Claude.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|now)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if not _has(t, "voice") or re.search(_CHARACTER, t) or re.search(_SHORTS_VOICE, t):
        return None
    # "change voice to ..." counts, but not a bare "change my voice", which may be about something else.
    switching = re.search(r"\b(use|switch to|speak in|talk in|go back to|back to|change to|voice to)\b", t)
    if switching and re.search(r"\b(your (normal|usual|own|default|old|regular) voice|normal voice|default voice"
                               r"|british voice|stock voice)\b", t):
        return "edge"
    if switching and re.search(r"\bmy (own )?voice\b", t):
        return "clone"
    if re.search(_DILSHAN, t) and re.search(r"\b(use|switch|speak in|talk in|change|set)\b", t):
        return "clone"
    return None


_PRESET_VERBS =("change", "switch", "swap", "use", "try", "next", "another", "different", "new", "pick")


def preset_command(text: str) -> str | None:
    """A preset key for "use the Heavy voice" / "switch to voice three", "next" for "change voice", else None.

    Strict like `face_command`: a short sentence, not a question, with "voice" and a switching word.
    "Use my voice" and "use your normal voice" belong to `voice_command`, so they give None here.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|now)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if not _has(t, "voice") or not any(_has(t, verb) for verb in _PRESET_VERBS) or re.search(
            _CHARACTER, t) or re.search(_SHORTS_VOICE, t):
        return None
    if re.search(r"\bmy (own )?voice\b|\b(normal|usual|default|regular|stock|british) voice\b", t) or re.search(
            _DILSHAN, t):
        return None
    named = [p.key for p in PRESETS if any(_has(t, w) for w in (p.key, p.name.lower(), *p.words))]
    if len(named) == 1:
        return named[0]
    return "next"


def preset_reply(preset: VoicePreset) -> str:
    """What ARVEX says, already in the new voice, after a preset change."""
    return f"Switching to the {preset.name} voice."


def voice_question(text: str) -> bool:
    """True for "which voice are you using?" / "what voice is this?": ARVEX names its voice itself."""
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you tell me|could you tell me|tell me)\b", " ", t)
    t = " ".join(t.split())
    return re.fullmatch(
        r"(which|what) voice (are you (using|speaking in|talking in|on)|is this|is that|do you use|"
        r"are you in|is active|is it)( right now| at the moment| now)?", t) is not None
