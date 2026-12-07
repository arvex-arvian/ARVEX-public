"""Teach ARVEX words by voice: "remember the word Kottawa", "when I say acex I mean ARVEX" (#678).

The words go in `data/vocabulary.txt` and `data/fixups.txt` (the files the speech model reads at
start) and into the running transcriber at once, so the very next sentence is heard with them.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..stt import add_word, load_fixups, load_vocabulary, remove_word, set_fixup
from . import Skill, SkillContext

log = logging.getLogger(__name__)

SAID_ADDED = "Got it, I'll listen for {w}."
SAID_ADDED_LATER = "Saved. I'll listen for {w} next time."
SAID_KNOWN = "I already know {w}."
SAID_FORGOT = "Done. I'll stop listening for {w}."
SAID_MISSING = "{w} isn't on my word list."
SAID_BUILTIN = "{w} is built in, sir. I'll keep that one."
SAID_FIXUP = "Right. From now on, {a} means {b}."
SAID_FIXUP_REPLACED = "Updated. {a} now means {b}."
SAID_FIXUP_REFUSED = "Better not, sir. That would change every sentence."
SAID_FIXUP_SAME = "That's already what I hear."
SAID_SAVE_FAILED = "I couldn't save that word. Please try again."

# Words that turn up in every sentence: a fix-up for one of these would rewrite everything said.
COMMON_WORDS = frozenset("""
a an the and or but if so to of in on at by for with from as is are was were be been am do does did
i me my we us our you your he him his she her it its they them their this that these those there
here what who when where why how not no yes can will would should could may might must have has had
ok okay hey please just very too also then than now up out off over again
""".split())

_WORD = r"[\w'’-]+"
_LEAD = r"(?:(?:hey |ok |okay )?arvex[,.]?\s+)?(?:please\s+)?"
_ADD = re.compile(rf"{_LEAD}(?:remember|learn) the (?:word|name) ({_WORD}(?: {_WORD}){{0,2}})", re.IGNORECASE)
_FORGET = re.compile(rf"{_LEAD}(?:forget|unlearn) the (?:word|name) ({_WORD}(?: {_WORD}){{0,2}})", re.IGNORECASE)
_FIXUP = re.compile(
    rf"{_LEAD}(?:when|if) i say ({_WORD}(?: {_WORD}){{0,3}}),? i mean ({_WORD}(?: {_WORD}){{0,3}})",
    re.IGNORECASE)


def push_words(ctx: SkillContext, words: list[str], fixups: dict[str, str]) -> bool:
    """Give the running transcriber the new word lists at once. False if it can't take them (next start then)."""
    transcriber = getattr(getattr(ctx, "assistant", None), "transcriber", None)
    if not hasattr(transcriber, "set_words"):
        return False
    transcriber.set_words(words, fixups)  # swapped in whole: the next transcribe() uses them
    return True


def _clean(text: str) -> str:
    return " ".join(text.split()).rstrip(" .!,;:")


class VocabularySkill(Skill):
    name = "vocabulary"

    def __init__(self) -> None:
        self.words_path: Path | None = None
        self.fixups_path: Path | None = None
        self._lock = asyncio.Lock()  # one read-modify-write of the files at a time

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        if db_path is None:
            log.info("Vocabulary skill is off: no data folder")
            return False
        data = Path(db_path).parent  # the folder build_transcriber() reads the same files from
        self.words_path, self.fixups_path = data / "vocabulary.txt", data / "fixups.txt"
        return True

    def match(self, text: str) -> tuple[str, ...] | None:
        t = _clean(text)
        if text.rstrip().endswith("?"):
            return None
        if m := _ADD.fullmatch(t):
            return ("add", m.group(1))
        if m := _FORGET.fullmatch(t):
            return ("forget", m.group(1))
        if m := _FIXUP.fullmatch(t):
            return ("fixup", m.group(1), m.group(2))
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, ...]) -> str:
        kind = request[0]
        if kind == "fixup":
            heard, meant = request[1], request[2]
            if heard == meant:
                return SAID_FIXUP_SAME
            if len(heard) <= 2 or heard.lower() in COMMON_WORDS:
                return SAID_FIXUP_REFUSED
        try:
            async with self._lock:
                result, words, fixups = await asyncio.to_thread(self._write, request)
        except (OSError, UnicodeDecodeError):
            log.warning("Couldn't save to the word files", exc_info=True)
            return SAID_SAVE_FAILED
        live = hasattr(getattr(getattr(ctx, "assistant", None), "transcriber", None), "set_words")
        if result not in ("builtin", "missing"):
            push_words(ctx, words, fixups)
        return self._say(request, result, live)

    def _write(self, request: tuple[str, ...]) -> tuple[bool | str, list[str], dict[str, str]]:
        """Change the file and read both back (runs in a thread)."""
        kind = request[0]
        if kind == "add":
            result: bool | str = add_word(self.words_path, request[1])
        elif kind == "forget":
            result = remove_word(self.words_path, request[1])
        else:
            result = set_fixup(self.fixups_path, request[1], request[2])
        return result, load_vocabulary(self.words_path), load_fixups(self.fixups_path)

    @staticmethod
    def _say(request: tuple[str, ...], result: bool | str, live: bool) -> str:
        kind, w = request[0], request[1]
        if kind == "add":
            if not result:
                return SAID_KNOWN.format(w=w)
            return (SAID_ADDED if live else SAID_ADDED_LATER).format(w=w)
        if kind == "forget":
            return {"removed": SAID_FORGOT, "missing": SAID_MISSING, "builtin": SAID_BUILTIN}[result].format(w=w)
        return (SAID_FIXUP_REPLACED if result else SAID_FIXUP).format(a=w, b=request[2])
