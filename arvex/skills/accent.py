"""Accent calibration by voice (#679, #682).

"How well do you hear me" says how the last check went. "Learn my accent" is a guided session: ARVEX
shows ten lines on the face, you read them, and it says how many words it got right and offers to
learn the ones it missed. "Delete my accent recordings" removes the clips. Nothing here calls Claude:
what is read is scored on the Whisper model that is already running, saved under `data/accent/`
(git-ignored) and never added to the conversation or to memory.

The commands, spoken lines and shared helpers live in `accent_words.py` and the delete session in
`accent_delete.py` (#1752); they are imported back here, so `from arvex.skills.accent import X` still works.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..accent import (
    FALLBACK_MODEL,
    FOLDER,
    RECORD_TIMEOUT,
    Result,
    apply,
    new_suggestions,
    read_lines,
    read_result,
    save_clip,
    score,
    suggest,
    write_session,
)
from ..commands import is_stop_command
from ..stt import load_fixups, load_vocabulary, reload_words
from . import Heard, Session, SessionIO, Skill, SkillContext, strip_fillers  # noqa: F401
from .accent_delete import DeleteSession
from .accent_words import (  # noqa: F401
    _ASK,
    _DELETE,
    _EXTRA,
    _LEARN,
    _SKIP,
    _YES,
    ANSWER_SECONDS,
    LINES_PER_SESSION,
    MAX_SPOKEN_WORDS,
    RESULT_SECONDS,
    SAID_AGAIN,
    SAID_DELETED,
    SAID_INTRO,
    SAID_KEPT,
    SAID_NEXT,
    SAID_NO_LINES,
    SAID_NO_RECORDINGS,
    SAID_NOT_SAVED,
    SAID_SAVE_FAILED,
    SAID_SAVED,
    TITLE,
    _clips,
    _lines_word,
    _pick,
    _plain,
    _spoken_list,
)

log = logging.getLogger(__name__)


class LearnSession(Session):
    def __init__(self, folder: Path, data: Path, model: str, transcriber) -> None:
        self.folder, self.data, self.model, self.transcriber = folder, data, model, transcriber
        self.result_seconds = RESULT_SECONDS

    async def run(self, io: SessionIO) -> str:
        lines = await asyncio.to_thread(read_lines, self.folder)
        todo = _pick(self.folder, lines)
        if not todo:
            return SAID_NO_LINES
        results: list[Result] = []
        errors = words = saved = 0
        for step, (number, text) in enumerate(todo, start=1):
            card = {"title": TITLE, "text": text, "step": step, "total": len(todo), "result": None}
            await io.show(card)
            if not await io.say(SAID_INTRO if step == 1 else SAID_NEXT):
                # stopped before the summary: the clips already saved stay, but this session's scores are not written
                return f"Stopped. I saved {_lines_word(saved)}."
            heard = await self._read(io)
            if heard is None:  # stopped, or silent twice
                return f"I'll stop there. I saved {_lines_word(saved)}."
            if _plain(heard.text) in _SKIP:
                continue
            e, w = score(text, heard.text)
            try:
                await asyncio.to_thread(save_clip, self.folder, number, text, heard.audio)
            except OSError:
                log.warning("Couldn't save an accent clip", exc_info=True)
                return SAID_SAVE_FAILED
            saved += 1
            errors, words = errors + e, words + w
            results.append(Result(text, heard.text))
            await io.show({**card, "result": {"ok": e == 0, "heard": heard.text}})
            await asyncio.sleep(self.result_seconds)
        return await self._summary(io, results, errors, words, saved)

    async def _read(self, io: SessionIO) -> Heard | None:
        """What was read for this line: a skip, or words with their audio. None ends the session."""
        for attempt in (1, 2):
            heard = await io.listen(RECORD_TIMEOUT)
            if heard.stopped or is_stop_command(heard.text):
                return None
            if heard.text and (heard.audio is not None or _plain(heard.text) in _SKIP):
                return heard
            if attempt == 1 and not await io.say(SAID_AGAIN):  # nothing heard: ask once more
                return None
        return None

    async def _summary(self, io: SessionIO, results: list[Result], errors: int, words: int, saved: int) -> str:
        if not results:
            return f"That's all. I saved {_lines_word(saved)}."
        try:
            await asyncio.to_thread(write_session, self.folder, self.model, words, errors)
        except OSError:
            log.warning("Couldn't write the session summary", exc_info=True)
        said = f"I got {words - errors} of {words} words right."
        vocabulary = getattr(self.transcriber, "vocabulary", None)
        fixups = getattr(self.transcriber, "fixups", None)
        if vocabulary is None or fixups is None:
            vocabulary, fixups = load_vocabulary(self.data / "vocabulary.txt"), load_fixups(self.data / "fixups.txt")
        suggestions = suggest(results, list(vocabulary), dict(fixups))
        new_fix, new_words = new_suggestions(suggestions, self.data)
        names = list(new_words) + [m for h, m in suggestions.fixups if f"{h} => {m}" in new_fix and m not in new_words]
        if not names:
            return said
        await io.show({"title": TITLE, "summary": f"{words - errors} of {words} words", "words": names[:10],
                       "text": "", "step": None, "total": None, "result": None})
        if not await io.say(f"{said} I'd like to learn {_spoken_list(names)}. Shall I?"):
            return ""  # a stop during this line ends the session; the scores were already saved by write_session
        answer = await io.listen(ANSWER_SECONDS)
        if answer.stopped or _plain(answer.text) not in _YES:
            return SAID_NOT_SAVED
        try:
            await asyncio.to_thread(self._save, suggestions)
        except (OSError, UnicodeDecodeError):
            log.warning("Couldn't save the suggested words", exc_info=True)
            return SAID_SAVE_FAILED
        return SAID_SAVED

    def _save(self, suggestions) -> None:
        apply(suggestions, self.data, ask=lambda _: "y", say=lambda _: None)
        reload_words(self.data, self.transcriber)  # the next transcription uses them: no restart


class AccentSkill(Skill):
    name = "accent"

    def __init__(self) -> None:
        self.folder: Path | None = None
        self.model = FALLBACK_MODEL

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        self.folder = Path(db_path).parent / FOLDER if db_path else None
        self.model = getattr(ctx.settings, "whisper_model", None) or FALLBACK_MODEL
        return True

    def match(self, text: str) -> str | None:
        return "result" if _ASK.fullmatch(_plain(text)) else None

    def session(self, ctx: SkillContext, request: str) -> Session | None:
        if self.folder is None:
            return None
        plain = _plain(request)
        if _LEARN.fullmatch(plain):
            transcriber = getattr(getattr(ctx, "assistant", None), "transcriber", None)
            return LearnSession(self.folder, self.folder.parent, self.model, transcriber)
        if _DELETE.fullmatch(plain):
            return DeleteSession(self.folder)
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        return await asyncio.to_thread(read_result, self.folder, self.model)
