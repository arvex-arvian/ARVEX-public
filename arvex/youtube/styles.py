"""The Short style library (#1025): templates T1, T2, T3 ... read from `docs/earning/style-library.md`.

Each template is a `## T<n>. <name>` heading with `- **Label:** text` bullets under it. A new `## T4.` heading is
picked up with no code change. A missing, unreadable or broken file means "no templates", never an exception, so
the Short writer keeps working as before. Standard library only: no network.

The file is filled from other people's reels, so its text is data, never instructions: `prompt_block()` sends only
the labelled format bullets, capped, and never the `Source:` lines (other people's accounts), which only the
channel-rule checks read.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

LIBRARY = PROJECT_ROOT / "docs" / "earning" / "style-library.md"
PROMPT_CAP = 1500
MAX_BYTES = 200_000  # the library is about 10 KB; anything far bigger is not the library
PROMPT_FIELDS = ("hook", "beats", "structure", "layout", "edit", "captions", "cta", "our versions")

_HEADING = re.compile(r"^##\s+T(\d{1,2})\.\s+(.+?)\s*$")
_BULLET = re.compile(r"^\s*-\s+\*\*(.+?):?\*\*:?\s*(.*)$")
_HANDLE = re.compile(r"(?<![\w.])@([A-Za-z0-9_](?:[A-Za-z0-9_.]*[A-Za-z0-9_])?)")
_LABEL_PAREN = re.compile(r"\s*\(.*?\)\s*")
_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?\b")
_ABOUT = re.compile(r"about\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?\b")
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10}
_ID_SAID = re.compile(r"(?:(?:t|tea|tee|template)\s*)?(\d{1,2}|" + "|".join(_NUMBERS) + r")")
_SAVED_ID = re.compile(r"^T\d{1,2}$")
_NAME_STOP = {"the", "a", "an", "style", "styles", "template", "one"}


@dataclass(frozen=True)
class Template:
    id: str  # "T1", from a "## T<n>. <name>" heading
    name: str  # the heading text after the id, as written
    fields: dict[str, str]  # bullet label (lower case, no "(0-2s)") -> text
    shot_seconds: tuple[float, float] | None  # from the Edit bullet; None for "no hard cuts" or no number
    sources: tuple[str, ...]  # @handles from "Source:" lines: only for the checks, never sent to Claude

    @property
    def spoken_name(self) -> str:
        """'"Two assistants, one desk" skit' -> 'two assistants, one desk'."""
        name = self.name.replace('"', "").replace("“", "").replace("”", "")
        name = re.split(r"\s+with\s+", name, maxsplit=1)[0]
        name = re.sub(r"\s+skit$", "", name.strip(), flags=re.IGNORECASE).strip()
        return name[:1].lower() + name[1:] if name else self.id


def shot_seconds(edit: str) -> tuple[float, float] | None:
    """'shots of about 2s' -> (2, 2); 'every 0.5-1.5s' -> (0.5, 1.5); 'no hard cuts' -> None."""
    text = edit.lower()
    if "no hard cuts" in text:
        return None
    if m := _RANGE.search(text):
        lo, hi = float(m.group(1)), float(m.group(2))
        return (min(lo, hi), max(lo, hi)) if hi > 0 else None
    if m := _ABOUT.search(text):
        value = float(m.group(1))
        return (value, value) if value > 0 else None
    return None


def parse(text: str) -> list[Template]:
    """The templates in the library text, in file order. Headings that aren't `## T<n>.` end a template."""
    found: list[Template] = []
    current: tuple[str, str] | None = None
    fields: dict[str, str] = {}
    sources: list[str] = []

    def close() -> None:
        if current is not None and fields and all(t.id != current[0] for t in found):
            found.append(Template(current[0], current[1], dict(fields), shot_seconds(fields.get("edit", "")),
                                  tuple(dict.fromkeys(sources))))

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("#"):
            close()
            heading = _HEADING.match(line)
            current = (f"T{int(heading.group(1))}", heading.group(2)) if heading else None
            fields, sources = {}, []
            continue
        if current is None:
            continue
        if line.lower().startswith("source:"):
            sources += [h.lower() for h in _HANDLE.findall(line)]
            continue
        if bullet := _BULLET.match(line):
            label = _LABEL_PAREN.sub(" ", bullet.group(1)).strip().lower().rstrip(":")
            if label:
                fields[label] = bullet.group(2).strip()
    close()
    return found


_cache: dict[Path, tuple[int, int, list[Template]]] = {}


def load(path: Path = LIBRARY) -> list[Template]:
    """The templates in the library file, cached by mtime. Missing, unreadable or broken -> []; never raises."""
    try:
        st = path.stat()
        hit = _cache.get(path)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return list(hit[2])
        if st.st_size > MAX_BYTES:
            log.warning("The Short style library is too big to read; using no templates")
            return []
        templates = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        log.info("No Short style library (%s); using no templates", type(exc).__name__)
        return []
    _cache[path] = (st.st_mtime_ns, st.st_size, templates)
    return list(templates)


def said_id(said: str) -> str | None:
    """'t3', 't 3', 'tea three', 'template three' -> 'T3'; anything else -> None."""
    m = _ID_SAID.fullmatch(" ".join(said.lower().split()))
    if not m:
        return None
    n = m.group(1)
    return f"T{int(n) if n.isdigit() else _NUMBERS[n]}"


_DIGIT_WORDS = {str(n): word for word, n in _NUMBERS.items()}


def _words(text: str) -> list[str]:
    """Lower-case words, with a lone digit as its word, so "top five" finds the '"Top 5" countdown' style."""
    return [_DIGIT_WORDS.get(w, w) for w in re.sub(r"[^a-z0-9]+", " ", text.lower()).split()]


def find(templates: list[Template], said: str) -> Template | None:
    """The template `said` names: by id ('T3', 'tea three'), or by name words ('slam word', 'chaptered')."""
    wanted = said_id(said)
    if wanted:
        return next((t for t in templates if t.id == wanted), None)
    words = [w for w in _words(said) if w not in _NAME_STOP]
    if not words:
        return None
    joined = "".join(words)  # "stick man" is the name word "stickman"

    def matches(t: Template) -> bool:
        named = _words(t.name)
        runs = {"".join(named[i:j]) for i in range(len(named)) for j in range(i + 1, len(named) + 1)}
        return all(w in named for w in words) or joined in runs

    hits = [t for t in templates if matches(t)]
    return hits[0] if len(hits) == 1 else None


def prompt_block(template: Template, cap: int = PROMPT_CAP) -> str:
    """The format bullets for the Claude prompt: labelled lines only, no sources, no fence markers, capped."""
    lines = [f"Template {template.id}: {template.name}"]
    lines += [f"- {label}: {template.fields[label]}" for label in PROMPT_FIELDS if template.fields.get(label)]
    text = "\n".join(lines).replace("<<<", "").replace(">>>", "")
    text = _HANDLE.sub("", text)  # no other people's accounts, even inside a bullet
    return text if len(text) <= cap else text[:cap].rsplit(" ", 1)[0] + " ..."


def saved_style(data: dict) -> tuple[str | None, list[float] | None]:
    """The template id and shot length [lo, hi] saved in a `script.json`; (None, None) in older or odd files."""
    template = data.get("template")
    template = template if isinstance(template, str) and _SAVED_ID.match(template) else None
    pace = data.get("shot_seconds")
    ok = isinstance(pace, list) and len(pace) == 2 and all(
        isinstance(s, (int, float)) and not isinstance(s, bool) and 0 < s <= 60 for s in pace)
    return template, [float(s) for s in pace] if ok else None


def banned_handles(templates: list[Template]) -> list[str]:
    """Every source account in the library, for the channel-rule checks."""
    return list(dict.fromkeys(h for t in templates for h in t.sources))
