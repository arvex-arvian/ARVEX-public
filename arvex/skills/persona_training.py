"""How close ARVEX is to training its own persona model (#38), answered by voice from this PC alone.

"are you ready to train your persona?" counts the training set (`arvex.persona_check`, the same rule as
`scripts/train_persona.py --check`); "is your persona model installed?" asks Ollama's model list. No Claude call.
It never trains, downloads, converts or installs anything, and it never reads a chat aloud, only counts: asking it
to is refused here, before the local model manager could take "install the persona model" for a download.
Words and lines: `_persona_training_words.py`.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..persona_check import MIN_EXAMPLES, OUT_NAME, check_set
from ..training_files import training_dir
from . import Skill, SkillContext
from . import _local_models_api as api
from . import _local_models_words as model_words
from . import _persona_training_words as words

log = logging.getLogger(__name__)

READ_TIMEOUT = 1.5  # seconds: the answer is spoken within 2 s (#38)


class PersonaTrainingSkill(Skill):
    name = "persona_training"
    order = 95  # before local_models (100), whose "install <x> model" would take "install the persona model"

    def __init__(self) -> None:
        self.folder: Path | None = None

    def setup(self, ctx: SkillContext) -> bool:
        db_path = getattr(ctx.settings, "db_path", None)
        self.folder = training_dir(Path(db_path)) if db_path else None
        return True

    def match(self, text: str) -> str | None:
        return words.parse(text)

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request in words.REFUSALS:
            return words.REFUSALS[request]
        if request == "model":
            return await self._model()
        return await self._readiness()

    async def _readiness(self) -> str:
        if self.folder is None:
            return words.SAID_MISSING
        try:
            found = await asyncio.wait_for(asyncio.to_thread(check_set, self.folder), READ_TIMEOUT)
        except (OSError, ValueError, asyncio.TimeoutError) as exc:  # locked, unreadable, not UTF-8, or too slow
            log.warning("Persona training: couldn't read the training set (%s)", type(exc).__name__)
            return words.SAID_UNREADABLE
        if found.missing:
            return words.SAID_MISSING
        if found.damaged:
            return words.SAID_DAMAGED
        if found.train < MIN_EXAMPLES:
            return words.too_few_line(found.train, MIN_EXAMPLES - found.train)
        return words.ready_line(found.train)

    async def _model(self) -> str:
        try:
            models = await asyncio.wait_for(api.list_models(), READ_TIMEOUT)
        except (api.OllamaDown, asyncio.TimeoutError):
            return model_words.SAID_DOWN
        except api.OllamaError as exc:
            return f"Ollama said: {exc}."
        if any(m.name.split(":")[0] == OUT_NAME for m in models):
            return words.SAID_INSTALLED
        return words.SAID_NOT_INSTALLED
