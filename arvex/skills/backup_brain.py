"""Ask about the backup brain (#168): "is the backup brain ready?", "which backup brain do you have?", and
"free the GPU" / "load the local brain" (#222, Ollama only: it loads or lets go of the model).

The backup answers when Claude can't (over the monthly cap, down, or no key). This only asks it which models it
has, with no Claude call. Setup: docs/LOCAL_BRAIN.md.

"can you work offline?" (#92) adds hearing and voice: whether the brain, the speech-to-text model and the local
voice are all on this PC, in one sentence.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from ..stt import model_on_this_pc
from ..tts import local_voice_ready
from . import Skill, SkillContext

SAID_NONE = "There's no backup brain set up. The local brain guide shows how to add Ollama for free."
SAID_WHICH = "My backup brain is {name}, {where}."
SAID_OFFLINE = "The brain, hearing and voice are all on this PC and ready."

_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|tell me)\s+)+")
_BACKUP = r"(?:the |your |my )?(?:backup|local|offline) (?:brain|model|ai)"
_READY = re.compile(rf"^(?:is|are) {_BACKUP} (?:ready|working|running|on)$|^check {_BACKUP}$")
_FREE = re.compile(r"^(?:free|clear) (?:up )?(?:the )?(?:gpu|graphics card)$"
                   rf"|^(?:free|clear) (?:up )?(?:the )?(?:gpu|graphics card|memory|ram) (?:from|used by) {_BACKUP}$"
                   rf"|^(?:unload|stop|close|turn off|switch off) {_BACKUP}$")
_LOAD = re.compile(rf"^(?:load|warm up|start|wake up|get) {_BACKUP}(?: ready)?$")
_WHICH = re.compile(rf"^(?:which|what) (?:is )?{_BACKUP}(?: do you have| is it| are you using)?$"
                    r"|^do you have a (?:backup|local|offline) brain$")
# "can you" is already cut off the front, so "can you work offline" arrives as "work offline".
_OFFLINE = re.compile(r"^(?:(?:do|will) you )?(?:work|run) (?:offline|without (?:the )?internet)$"
                      r"|^are you (?:offline ready|ready (?:to (?:work|run) |for )offline)$")


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def offline_line(brain: tuple[bool, str], hearing: bool, voice: bool) -> str:
    """One sentence: which of the brain, hearing and voice work with no internet. `brain` is (ready, why not)."""
    parts = {"the brain": brain[0], "hearing": hearing, "voice": voice}
    ready = [name for name, ok in parts.items() if ok]
    missing = [name for name, ok in parts.items() if not ok]
    if not missing:
        return SAID_OFFLINE
    why = brain[1] if not brain[0] else ""
    if not ready:
        return f"I can't work offline yet: {_join(missing)} aren't ready on this PC{f'; {why}' if why else ''}."
    have = _join(ready)
    lacks = f"{_join(missing)} {'isn' if len(missing) == 1 else 'aren'}'t"
    return (f"{have[0].upper()}{have[1:]} {'is' if len(ready) == 1 else 'are'} ready on this PC; "
            f"{lacks}{f': {why}' if why else ''}.")


def _local_parts(whisper_model: str, voice_dir: Path | None) -> tuple[bool, bool]:
    """Hearing and voice: is each model on this PC? (Disk only, so it runs off the event loop.)"""
    return model_on_this_pc(whisper_model), voice_dir is not None and local_voice_ready(voice_dir)


async def _brain_offline(backup) -> tuple[bool, str]:
    if backup is None:
        return False, "there's no local brain set up"
    if backup.kind != "local":
        return False, f"{backup.name} is online"
    check = getattr(backup, "check", None)
    if check is None:
        return True, ""
    ok, line = await check()
    return ok, line.split(". ")[0].rstrip(".")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _LEAD.sub("", t)


class BackupBrainSkill(Skill):
    name = "backup_brain"

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _READY.match(t):
            return "ready"
        if _WHICH.match(t):
            return "which"
        if _FREE.match(t):
            return "unload"
        if _LOAD.match(t):
            return "load"
        if _OFFLINE.match(t):
            return "offline"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        backup = getattr(getattr(getattr(ctx, "assistant", None), "brain", None), "backup", None)
        if request == "offline":
            settings = getattr(ctx, "settings", None)
            hearing, voice = await asyncio.to_thread(_local_parts, getattr(settings, "whisper_model", "small.en"),
                                                     getattr(settings, "local_voice_dir", None))
            return offline_line(await _brain_offline(backup), hearing, voice)
        if backup is None:
            return SAID_NONE
        if request in ("unload", "load"):
            action = getattr(backup, "unload" if request == "unload" else "warm", None)
            if action is None:
                return f"{backup.name} keeps its own model loaded; I can't change that from here."
            _, line = await action()
            return line
        if request == "which":
            if backup.kind == "local":
                where = "on this PC"
            else:
                where = "online" if backup.private_ok else "online, and it never sees private things"
            return SAID_WHICH.format(name=backup.name, where=where)
        check = getattr(backup, "check", None)
        if check is None:
            return SAID_WHICH.format(name=backup.name, where="set up")
        _, line = await check()
        return line
