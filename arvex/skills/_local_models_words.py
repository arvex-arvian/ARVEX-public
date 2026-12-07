"""The words of the local model manager (#39): what it hears, the download allowlist and what it says.

`parse()` does no I/O, so it is safe in `match()`. The skill itself is `local_models.py`.
"""

from __future__ import annotations

import re

from . import strip_fillers

# The only models "download <model>" fetches: name -> (download size in GB, how it is said). Fixed in code on
# purpose, with no setting to widen it (#39). Sizes from the Ollama library pages.
ALLOWED: dict[str, tuple[float, str]] = {
    "qwen2.5:3b": (1.9, "qwen 2.5 3b"),
    "qwen2.5:7b": (4.7, "qwen 2.5 7b"),
    "llama3.2:3b": (2.0, "llama 3.2 3b"),
}
HEADROOM_GB = 2.0  # free space left over after a download

DOCS = "docs/LOCAL_BRAIN.md"
SAID_DOWN = f"Ollama isn't running on this PC; start it, or see {DOCS} to install it."
SAID_NO_MODELS = "Ollama has no models yet."
SAID_KEPT = "OK, I kept it."
SAID_NO_BACKUP = "There's no Ollama backup brain on this PC to update."
SAID_NO_DISK_CHECK = "I couldn't check the free disk space, so I didn't start."
SAID_IS_BACKUP = "That's my backup brain, so I won't remove it."

# Whisper's spellings of the model families, mapped to Ollama's.
_FAMILIES = {"qwen": "qwen", "quen": "qwen", "kwen": "qwen", "llama": "llama", "lama": "llama",
             "mistral": "mistral", "gemma": "gemma", "phi": "phi", "deepseek": "deepseek"}
_FAMILY = "|".join(sorted(_FAMILIES, key=len, reverse=True))
_LOCAL = r"(?:the |your |my )?(?:local |ollama |offline )?"
_LIST = re.compile(rf"(?:which|what) {_LOCAL}models (?:do you have|have you got|are (?:there|installed))"
                   rf"|list {_LOCAL}models|show {_LOCAL}models")
_UPDATE = re.compile(r"update (?:the |your |my )?(?:local|backup|offline) (?:brain|model)")
_PULL = re.compile(r"(?:download|fetch|pull|install) (?:the )?(?P<pre>model )?(?P<name>.+?)(?P<post> model)?")
_REMOVE = re.compile(
    r"(?:remove|delete|uninstall) (?:the )?(?:local )?(?P<pre>model )?(?P<name>.+?)(?P<post> model)?")
_STARTS_WITH_FAMILY = re.compile(rf"(?:{_FAMILY})(?:\b|\d)")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", ""), ("can you", "could you", "for me", "now", "please"))


def canon(name: str) -> str:
    """A model name with spelling and spacing taken out: "Qwen 2.5, 7 billion" and "qwen2.5:7b" -> "qwen257b"."""
    t = re.sub(r"\bbillion\b", "b", name.lower().replace(":latest", ""))
    t = re.sub(rf"\b({_FAMILY})(?=\d|\b)", lambda m: _FAMILIES[m.group(1)], t)
    return re.sub(r"[^a-z0-9]", "", t)


_BY_CANON = {canon(name): name for name in ALLOWED}


def said(name: str) -> str:
    """How a model's name is spoken."""
    return ALLOWED[name][1] if name in ALLOWED else name.removesuffix(":latest").replace(":", " ")


def _looks_like_a_model(m: re.Match[str]) -> bool:
    """The name starts with a model family, or "model" is its first or last word. "pull up the model y specs" and
    "delete my lama photos" aren't about models, so they go on to Claude."""
    words = m.group("name").split()
    return bool(_STARTS_WITH_FAMILY.match(m.group("name")) or m.group("pre") or m.group("post")
                or "model" in (words[0], words[-1]))


def parse(text: str) -> tuple[str, ...] | None:
    """("list",), ("pull", name), ("refuse", spoken), ("update",), ("remove", spoken), or None."""
    t = _plain(text)
    if _LIST.fullmatch(t):
        return ("list",)
    if _UPDATE.fullmatch(t):
        return ("update",)
    if m := _PULL.fullmatch(t):
        spoken = m.group("name")
        if (name := _BY_CANON.get(canon(spoken))) is not None:
            return ("pull", name)
        # "download the report" is not a model and goes to Claude; "download mistral" is refused here
        return ("refuse", spoken) if _looks_like_a_model(m) else None
    if (m := _REMOVE.fullmatch(t)) and _looks_like_a_model(m):
        return ("remove", m.group("name"))
    return None


def gb(size: int | float) -> str:
    """Bytes as spoken gigabytes: "4.7 GB"."""
    return f"{size / 1e9:.1f} GB"


def join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def refuse_line() -> str:
    return f"I can only fetch these: {join([said(n) for n in ALLOWED])}."


def no_room_line(need_gb: float, free: int, drive: str) -> str:
    return f"That needs about {need_gb:.1f} GB and there's {gb(free)} free on {drive}, so I didn't start."


def list_line(models: list[tuple[str, int]], backup: str | None) -> str:
    if not models:
        return SAID_NO_MODELS
    parts = [f"{said(name)}, {gb(size)}" for name, size in models]
    line = f"I have {len(models)} local model{'s' if len(models) != 1 else ''}: {'; '.join(parts)}."
    if backup is not None:
        line += f" My backup brain is {said(backup)}."
    return line
