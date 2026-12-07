"""Skills: voice commands and tools that each live in a file of their own, found automatically.

Most merge conflicts in ARVEX came from every new feature editing the same few lines: the
import list and the `if ...: return` chain in `Assistant._reply`, the `Assistant(...)` call and
the tool registrations in `main.py`. A skill touches none of them. To add one:

1. Create `arvex/skills/<name>.py` with a subclass of `Skill` (see `docs/design/skills.md`).
2. Read its own settings in `setup()` with `env_str`, `env_bool`, `env_int` or `env_float`, and
   list them in its own `config.d/` fragment, never in `.env.example` by hand (see
   `config.d/README.md` and "Adding a feature without clashes" in `docs/engineering-handbook.md`).
3. Give it `match()` and `run()` for a voice command ARVEX answers itself, `tools()` for tools
   Claude may call, or both. Put its tests in `tests/test_skill_<name>.py`.

ARVEX imports every module in this package at start, in name order, and asks each skill in
turn (lowest `order` first) whether it handles what was said. Built-in commands in
`assistant.py` always go first, and anything no skill takes goes to Claude.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import pkgutil
import re
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any

from ..config import _env_bool, _env_float, _env_int, _env_str
from ..tools import Tier, Tool  # noqa: F401 - re-exported, as before the split (#1750)
from ..wake import DEFAULT_ALIASES
from ._skill_types import (  # noqa: F401 - moved there (#1750); `from arvex.skills import X` keeps working
    Heard,
    Question,
    Session,
    SessionIO,
    Skill,
    SkillContext,
    Turn,
)

log = logging.getLogger(__name__)

env_bool, env_float, env_int, env_str = _env_bool, _env_float, _env_int, _env_str

# Every one-word way Whisper spells the name, plus "arvis". Two-word ones such as "or vex" are left
# out, so "or", "are" and "our" stay in the request (#763).
_NAMES = tuple(a for a in DEFAULT_ALIASES if " " not in a) + ("arvis",)
_FILLERS = _NAMES + ("hey", "please")


@lru_cache(maxsize=32)
def _filler_pattern(extra: tuple[str, ...]) -> re.Pattern[str]:
    words = sorted({*_FILLERS, *extra}, key=len, reverse=True)  # longest first: "right now" before "now"
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b")


def strip_fillers(text: str, extra: tuple[str, ...] = ()) -> str:
    """`text` lowercased, without punctuation, ARVEX's name, "hey", "please" or the `extra` words."""
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_filler_pattern(extra).sub(" ", t).split())


def discover(package: str = __name__) -> list[type[Skill]]:
    """Every Skill subclass defined in the modules of `package`, in module name order.

    A module that fails to import is logged and skipped, so one broken skill never stops ARVEX.
    """
    found: list[type[Skill]] = []
    pkg = importlib.import_module(package)
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception:
            log.exception("Skill module %s failed to load; skipped", info.name)
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, Skill) and cls is not Skill and cls.__module__ == module.__name__:
                if not cls.name:
                    cls.name = info.name
                found.append(cls)
    return found


def load_skills(ctx: SkillContext, package: str = __name__) -> list[Skill]:
    """Create and set up every skill found; the ones that are off or fail are left out."""
    skills: list[Skill] = []
    for cls in discover(package):
        try:
            skill = cls()
            if skill.setup(ctx):
                skills.append(skill)
            else:
                log.info("Skill %s is off", cls.name)
        except Exception:
            log.exception("Skill %s failed to start; skipped", cls.name)
    skills.sort(key=lambda s: (s.order, s.name))
    names = {}
    for skill in skills:
        if skill.name in names:
            log.warning("Two skills are named %r (%s and %s)", skill.name, names[skill.name], type(skill).__module__)
        names[skill.name] = type(skill).__module__
    if skills:
        log.info("Skills: %s", ", ".join(s.name for s in skills))
    return skills


def find_skill(skills: list[Skill], text: str) -> tuple[Skill, Any] | None:
    """The first skill that handles `text`, with its request. A skill that raises is skipped."""
    for skill in skills:
        try:
            request = skill.match(text)
        except Exception:
            log.exception("Skill %s failed to read a request; skipped", skill.name)
            continue
        if request is not None:
            return skill, request
    return None


def find_session(skills: list[Skill], ctx: SkillContext, text: str) -> Session | None:
    """The first guided session a skill offers for `text`. A skill that raises is skipped."""
    for skill in skills:
        try:
            found = skill.session(ctx, text)
        except Exception:
            log.exception("Skill %s failed to read a request; skipped", skill.name)
            continue
        if found is not None:
            return found
    return None


async def run_skill(skill: Skill, ctx: SkillContext, request: Any) -> AsyncIterator[str]:
    """The pieces ARVEX says for a skill's answer. A failure or a hang becomes one short spoken line."""
    try:
        result = await asyncio.wait_for(skill.run(ctx, request), skill.run_timeout or SKILL_TIMEOUT)
        if isinstance(result, str):
            yield result
            return
        pieces = result.__aiter__()
        while True:
            try:
                piece = await asyncio.wait_for(pieces.__anext__(), SKILL_TIMEOUT)
            except StopAsyncIteration:
                return
            yield piece
    except asyncio.TimeoutError:
        log.warning("Skill %s took longer than %.0f s", skill.name, SKILL_TIMEOUT)
        yield SKILL_FAILED
    except Exception:
        log.exception("Skill %s failed", skill.name)
        yield SKILL_FAILED


SKILL_FAILED = "That didn't work, I'm afraid."
SKILL_TIMEOUT = 30.0  # seconds for run(), and for each piece of a streamed answer
