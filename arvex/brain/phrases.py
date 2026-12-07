"""Canned lines: refusals, tool phrases and the voice lock lines."""

from __future__ import annotations

import random

from ..tools.policy import ToolPolicy

REFUSAL_REPLY = "I'm afraid I can't help with that one."
# Phrase bank: short canned lines. Announcements, confirmations and results are written by the
# model from the tool result, so ARVEX can never claim more than a tool said.
TOOL_FILLERS = ("One moment.", "Just a moment.", "Working on it.", "Bear with me.")
TOOL_FAILURES = ("That didn't work, I'm afraid.", "I couldn't do that one.",
                 "That failed. Shall I try again?")
TOOL_DECLINED = ("Understood, I've left it alone.", "Very well, I'll leave it.")
TOOL_TIMEOUT = "No answer, so I've left it alone."
TOOL_BLOCKED = "I'm not allowed to do that."
BRIEF_NOTE = "[A phone Shortcut reads this answer out: reply in one or two short spoken sentences.] "
VOICE_LOCK_RESULT = "not allowed: voice lock. Do not retry. The user has already been told."
# Voice lock lines (#130). They refuse the action, never judge the person, and never mention scores.
VOICE_LOCK_NO_MATCH = {
    "actions": "I'll need {user_name} for that one. If that's you, press the hotkey and ask again.",
    "all": "I'll need {user_name}'s voice for that one.",
}
VOICE_LOCK_LOWER = "I'll need {user_name}'s voice to lower the lock."
VOICE_LOCK_TOO_SHORT = "That was too quick for me to check the voice. Say it again in a full sentence."
VOICE_LOCK_TOO_SHORT_HOTKEY = " Or press the hotkey."
VOICE_LOCK_NO_PRINT = ("There's no voiceprint saved yet, so I can't check voices. "
                       "Until there is, I'll stick to the safe things.")
VOICE_LOCK_CANT_CHECK = "Voice lock can't check voices right now, so I'll stick to the safe things."
VOICE_LOCK_CANT_CHECK_AGAIN = "Voice lock can't check voices, so I've left that alone."
VOICE_LOCK_NO_AUDIO = "In full voice lock I need to hear {user_name} say it."


def voice_lock_line(policy: ToolPolicy, speaker, user_name: str, lowering: bool = False) -> str:
    """What ARVEX says when voice lock refuses something. One fixed line, chosen by the verdict and the mode.

    A "can't check voices" notice replaces the refusal the first time in a run, and a shorter one follows.
    `lowering`: the refused thing was turning the lock down, which a hotkey press can't fix.
    """
    mode = policy.voice_lock if policy.voice_lock in VOICE_LOCK_NO_MATCH else "actions"
    verdict = getattr(speaker, "verdict", "unknown")
    reason = getattr(speaker, "reason", "no_audio")
    if verdict == "no_match" or (reason == "no_audio" and (lowering or mode == "actions")):
        line = VOICE_LOCK_LOWER if lowering else VOICE_LOCK_NO_MATCH[mode]
    elif reason == "too_short":
        line = VOICE_LOCK_TOO_SHORT
        if mode == "actions" and not lowering:
            line += VOICE_LOCK_TOO_SHORT_HOTKEY
    elif reason in ("no_voiceprint", "not_installed", "error", "timeout"):
        if policy.cant_check_told:
            line = VOICE_LOCK_CANT_CHECK_AGAIN
        else:
            policy.cant_check_told = True
            line = VOICE_LOCK_NO_PRINT if reason == "no_voiceprint" else VOICE_LOCK_CANT_CHECK
    else:  # no_audio: typed or remote text where the lock wants a voice
        line = VOICE_LOCK_NO_AUDIO
    return line.format(user_name=user_name)


def pick_phrase(options: tuple[str, ...], last: str | None = None) -> str:
    """A random phrase, never the same one twice in a row."""
    choices = [o for o in options if o != last] or list(options)
    return random.choice(choices)
