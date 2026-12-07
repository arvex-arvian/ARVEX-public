"""Manage the local brain's Ollama models by voice (#39), with no Claude call and no Command Prompt.

"which local models do you have?", "download qwen 2.5 7b" (only the models in `ALLOWED`), "update the local
brain" (re-fetches the backup brain's model) and "remove qwen 2.5 7b" (asks first; never the backup brain's model).
A download runs in the background, one at a time, and its end is said once through the notifier. Words and
lines: `_local_models_words.py`; the Ollama client: `_local_models_api.py`. Setup: docs/LOCAL_BRAIN.md.
"""

from __future__ import annotations

import asyncio
import logging

from ..tools import Tier
from . import Question, Skill, SkillContext
from . import _local_models_api as api
from . import _local_models_words as words
from ._local_models_words import ALLOWED, HEADROOM_GB, canon, gb, said

log = logging.getLogger(__name__)


def _backup(ctx: SkillContext | None):
    return getattr(getattr(getattr(ctx, "assistant", None), "brain", None), "backup", None)


def _same(a: str, b: str) -> bool:
    return a.removesuffix(":latest") == b.removesuffix(":latest")


class LocalModelsSkill(Skill):
    name = "local_models"

    def __init__(self) -> None:
        self._pull: asyncio.Task | None = None
        self._pulling = ""  # the model being downloaded
        self._percent = 0
        self._question: Question | None = None
        self._removing: api.Model | None = None

    def match(self, text: str) -> tuple[str, ...] | None:
        return words.parse(text)

    def tier_for(self, request: object) -> Tier:
        return Tier.SAFE if isinstance(request, tuple) and request[0] in ("list", "refuse") else Tier.CONFIRM

    def on_turn(self) -> None:
        # a remove question is only for the very next answer: a turn in between (or one cut off) forgets it
        self._question = self._removing = None

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        if busy:  # ARVEX's own reply asked something else, so a "yes" now isn't for the remove
            self._removing = None
            return None
        return question

    async def close(self) -> None:
        if self._pull is not None and not self._pull.done():
            self._pull.cancel()  # Ollama picks up a partial download the next time
            await asyncio.gather(self._pull, return_exceptions=True)

    async def run(self, ctx: SkillContext, request: tuple[str, ...]) -> str:
        self._question = None
        kind = request[0]
        if kind == "refuse":
            return words.refuse_line()
        backup = _backup(ctx)
        backup_model = getattr(backup, "model", None) if getattr(backup, "kind", "") == "local" else None
        if kind in ("pull", "update") and (busy := self._busy()) is not None:
            return busy
        if kind == "update" and (backup is None or not getattr(backup, "can_hold", False)):
            return words.SAID_NO_BACKUP
        try:
            models = await api.list_models()
        except api.OllamaDown:
            return words.SAID_DOWN
        except api.OllamaError as exc:
            return f"Ollama said: {exc}."
        if kind == "list":
            installed = next((m.name for m in models if backup_model and _same(m.name, backup_model)), None)
            return words.list_line([(m.name, m.size) for m in models], installed)
        if kind == "remove":
            return self._ask_remove(request[1], models, backup_model)
        # an update re-fetches the owner-set backup model, which may be off ALLOWED on purpose; never a spoken name
        name = backup.model if kind == "update" else request[1]
        have = next((m for m in models if _same(m.name, name)), None)
        if kind == "update" and have is None:
            return f"The backup brain's model {said(name)} isn't downloaded yet, so there's nothing to update."
        need = have.size / 1e9 if have is not None else ALLOWED[name][0]
        if kind == "update" or have is None:  # a model already there only fetches what changed
            if (short := await self._no_room(need)) is not None:
                return short
        if (busy := self._busy()) is not None:  # one started (from the phone?) while we checked
            return busy
        self._start(ctx, name, have.digest if kind == "update" and have is not None else None)
        if kind == "update":
            return f"Checking for a newer {said(name)}. I'll tell you when it's done."
        if have is not None:
            return f"I already have {said(name)}, {gb(have.size)}; checking it's complete. I'll tell you when done."
        return f"Downloading {said(name)}, about {need:.1f} GB. I'll tell you when it's done."

    def _busy(self) -> str | None:
        """The line to say while a download runs, else None."""
        if self._pull is None or self._pull.done():
            return None
        return f"I'm already downloading {said(self._pulling)}, {self._percent}% so far."

    async def _no_room(self, need_gb: float) -> str | None:
        """The line to say if the disk can't take `need_gb` plus the headroom, else None."""
        try:
            free, drive = await asyncio.to_thread(api.free_bytes)
        except OSError:
            return words.SAID_NO_DISK_CHECK
        if free < (need_gb + HEADROOM_GB) * 1e9:
            return words.no_room_line(need_gb, free, drive)
        return None

    def _ask_remove(self, spoken: str, models: list[api.Model], backup_model: str | None) -> str:
        found = next((m for m in models if canon(m.name) == canon(spoken)), None)
        if found is None:
            return f"I don't have {spoken}."
        if backup_model and _same(found.name, backup_model):
            return words.SAID_IS_BACKUP
        if self._pull is not None and not self._pull.done() and _same(found.name, self._pulling):
            return f"I'm downloading {said(found.name)} right now, so I'll leave it."
        self._removing = found
        self._question = Question("", self._answer_remove)
        return f"Remove {said(found.name)}? Say yes to confirm."

    async def _answer_remove(self, yes: bool) -> str:
        model, self._removing = self._removing, None
        if not yes or model is None:
            return words.SAID_KEPT
        try:
            await api.delete(model.name)
        except api.OllamaDown:
            return words.SAID_DOWN
        except api.OllamaError as exc:
            return f"I couldn't remove {said(model.name)}: {exc}."
        log.info("Local models: removed %s", model.name)
        return f"Removed {said(model.name)}, {gb(model.size)} freed."

    def _start(self, ctx: SkillContext, name: str, digest: str | None) -> None:
        self._pulling, self._percent = name, 0
        self._pull = asyncio.create_task(self._download(ctx, name, digest), name="arvex-local-model-pull")
        self._pull.add_done_callback(_log_failure)

    async def _download(self, ctx: SkillContext, name: str, digest: str | None) -> None:
        """Fetch `name` and say one line at the end. `digest` is set for an update: the copy it replaces."""
        try:
            async for line in api.pull(name):
                total, done = line.get("total"), line.get("completed")
                if isinstance(total, int) and isinstance(done, int) and total > 0:
                    self._percent = min(100, done * 100 // total)
        except api.OllamaError as exc:
            log.warning("Local models: the download of %s failed (%s)", name, type(exc).__name__)
            said_line = f"The download of {said(name)} failed: {exc}."
        except Exception as exc:  # noqa: BLE001 - the one line at the end is still said
            log.error("Local models: the download of %s stopped (%s)", name, type(exc).__name__)
            said_line = f"The download of {said(name)} stopped."
        else:
            log.info("Local models: %s downloaded", name)
            said_line = f"{said(name)} is downloaded." if digest is None else await self._compare(name, digest)
        if ctx.notifier is not None:
            await ctx.notifier.notify(said_line)

    async def _compare(self, name: str, digest: str) -> str:
        """After an update: did the copy change?"""
        try:
            now = next((m.digest for m in await api.list_models() if _same(m.name, name)), "")
        except api.OllamaError:
            return f"{said(name)} is fetched again."
        return f"{said(name)} is already the newest copy." if now == digest else f"{said(name)} is updated."


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("Local models: the download stopped: %s", type(task.exception()).__name__)
