"""Explain ARVEX's own code (#776): a keyword index over arvex/**/*.py, read with ast. No function bodies."""

from __future__ import annotations

import ast
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

MAX_EXPLAIN_CHARS = 3000
DEPTHS = ("overview", "deeper")
NOTHING_FOUND = "I couldn't find that in my own code. Could you put it another way?"
REFUSED = "I can't look in there."
NOT_YET = "I don't have that part yet."
INSTRUCTION = ("For you only, do not read aloud. Say the file as: {spoken}. Explain in plain words for a "
               "beginner in {sentences} sentences, no code, no function names, no symbols, no paths. "
               "{follow}")
FOLLOW = {
    "overview": "End with \"Shall I go deeper?\" only if you haven't asked already.",
    "deeper": ("Cover the two to four main parts by their job, not their name, and don't repeat the overview. "
               "If you already went deeper on this file, say \"That's about as far as I can take it out loud. "
               "The rest is the code itself.\""),
}
SKIP_DIRS = {"vault", "__pycache__"}
# Words that say what the question is, not which part of the code it is about.
STOP = {"how", "does", "did", "work", "works", "the", "explain", "what", "you", "your", "code", "where",
        "show", "tell", "about", "and", "for", "with", "that", "this", "can", "are", "his", "her", "its",
        "arvex", "pick", "file", "deeper", "deep", "go", "me", "do", "in", "of", "is", "it", "to", "a"}
_REFUSE = re.compile(
    r"\.env|\bvault|\bsecrets?\b|\bpasswords?\b|\bcredentials?\b|\.\.|^\s*[/\\~]|\b[a-z]:[/\\]|"
    r"\b(?:data|logs?)[/\\]|\b(?:data|logs?) (?:folder|directory|dir)\b|"
    r"\.(?:env|json|txt|md|toml|ya?ml|ini|db|sqlite|log|key|pem|cfg|bat|ps1|js|html)\b", re.I)


@dataclass
class Entry:
    path: str  # relative to the repo root, forward slashes
    doc: str
    # (kind, name, signature, first doc line, first doc paragraph) for public top-level things and methods
    items: list[tuple[str, str, str, str, str]] = field(default_factory=list)
    words: dict[str, int] = field(default_factory=dict)


def refused(query: str) -> bool:
    return bool(_REFUSE.search(query))


def spoken_name(path: str) -> str:
    """How to say a file out loud: no underscores, no slashes, no full path."""
    parts = path.split("/")[1:]  # drop "arvex"
    stem = parts[-1][:-3]
    folder = parts[-2].replace("_", " ") if len(parts) > 1 else ""
    if stem == "__init__":
        return f"the {folder} folder"
    if "_" in stem:
        name = f"the {stem.replace('_', ' ')} file"
        return f"{name}, in the {folder} folder" if folder else name
    return f"{parts[-1]} in the {folder} folder" if folder else parts[-1]


class CodeIndex:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._entries: list[Entry] | None = None
        self._lock = threading.Lock()

    def entries(self) -> list[Entry]:
        # Built on first use and kept for the process lifetime: code edits show after a restart.
        with self._lock:
            if self._entries is None:
                self._entries = self._build()
            return self._entries

    def _build(self) -> list[Entry]:
        entries = []
        for rel, path in _python_files(str((self.root / "arvex").resolve())):
            try:
                with open(path, encoding="utf-8") as f:
                    tree = ast.parse(f.read())
            except (OSError, SyntaxError, ValueError):
                continue
            entries.append(_entry("arvex/" + rel, tree))
        return entries

    def search(self, query: str) -> list[tuple[int, Entry]]:
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in STOP]
        if not words:
            return []
        scored = []
        for entry in self.entries():
            score = sum(_score(entry, w) for w in words)
            if score:
                scored.append((score, entry))
        scored.sort(key=lambda s: (-s[0], s[1].path))
        return scored


def _python_files(package: str) -> list[tuple[str, str]]:
    """Every .py file under `package` as (posix path inside it, full path), sorted, without following a link.

    A symlinked (or, on Windows, junction) folder is never entered and a symlinked file is skipped, so nothing outside
    the package is read; SKIP_DIRS are left out. Plain string paths: per-file `Path.resolve()` and `relative_to()`
    cost about a second of the index build on Windows (#2083's CI, the 2 s goal in tests/test_explain.py)."""
    found = []
    for folder, dirs, files in os.walk(package, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not _is_link(os.path.join(folder, d))]
        rel_folder = os.path.relpath(folder, package).replace(os.sep, "/")
        for name in files:
            full = os.path.join(folder, name)
            if name.endswith(".py") and not os.path.islink(full):
                found.append((name if rel_folder == "." else f"{rel_folder}/{name}", full))
    found.sort(key=lambda item: item[1])
    return found


def _is_link(path: str) -> bool:
    """A symlink or a Windows junction. `os.path.isjunction` is 3.12+, so the real path is compared instead."""
    return os.path.islink(path) or os.path.normcase(os.path.realpath(path)) != os.path.normcase(path)


def explain(index: CodeIndex, query: str, depth: str) -> str:
    if refused(query):
        return REFUSED
    scored = index.search(query)
    if not scored:
        return NOTHING_FOUND
    depth = depth if depth in DEPTHS else "overview"
    top = scored[0]
    picks = [top[1]]
    if len(scored) > 1 and scored[1][0] * 2 >= top[0]:
        picks.append(scored[1][1])
    sentences = "two or three" if depth == "overview" else "up to four"
    spoken = spoken_name(picks[0].path)
    if len(picks) > 1:
        spoken += f" (mention {spoken_name(picks[1].path)} once, as the other place)"
    head = INSTRUCTION.format(spoken=spoken, sentences=sentences, follow=FOLLOW[depth])
    blocks = [_outline(picks[0], depth)]
    if len(picks) > 1:
        blocks.append(_outline(picks[1], "overview", limit=5))
    return (head + "\n" + "\n\n".join(blocks))[:MAX_EXPLAIN_CHARS]


def _add(words: dict[str, int], text: str, weight: int) -> None:
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        words[w] = words.get(w, 0) + weight


def _entry(path: str, tree: ast.Module) -> Entry:
    entry = Entry(path, ast.get_docstring(tree) or "")
    parts = path.split("/")[1:]
    _add(entry.words, parts[-1][:-3], 6)
    for folder in parts[:-1]:
        _add(entry.words, folder, 3)
    _add(entry.words, entry.doc, 2)
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    for node in tree.body:
        if isinstance(node, (*funcs, ast.ClassDef)) and not node.name.startswith("_"):
            entry.items.append(_item(node, ""))
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, funcs) and not sub.name.startswith("_"):
                        entry.items.append(_item(sub, node.name + "."))
    for _, name, _, _, para in entry.items:
        _add(entry.words, name, 3)
        _add(entry.words, para, 1)
    return entry


def _item(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, prefix: str) -> tuple[str, str, str, str, str]:
    doc = ast.get_docstring(node) or ""
    if isinstance(node, ast.ClassDef):
        kind, sig = "class", ""
    else:
        kind, sig = "function", "(" + ast.unparse(node.args) + ")"
    first = doc.splitlines()[0] if doc else ""
    return kind, prefix + node.name, sig, first, " ".join(doc.split("\n\n")[0].split())


def _score(entry: Entry, word: str) -> int:
    if word in entry.words:
        return entry.words[word]
    if word.endswith("s") and word[:-1] in entry.words:
        return entry.words[word[:-1]]
    return 0


def _outline(entry: Entry, depth: str, limit: int = 0) -> str:
    lines = [entry.path, entry.doc.split("\n\n")[0] if entry.doc else "(no description)"]
    deeper = depth == "deeper"
    items = entry.items if deeper else [i for i in entry.items if "." not in i[1]]
    for kind, name, sig, first, para in items[: limit or (14 if deeper else 8)]:
        text = para if deeper else first
        lines.append(f"- {kind} {name}{sig}: {text}" if text else f"- {kind} {name}{sig}")
    return "\n".join(lines)
