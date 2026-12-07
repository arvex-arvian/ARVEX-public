"""about_arvex: ARVEX looks up details about itself in the files bundled with it. Read only, offline."""

from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

from .base import Tool, ToolContext, ToolResult
from .explain import DEPTHS, NOT_YET, CodeIndex, explain

ROOT = Path(__file__).resolve().parents[2]
MAX_CHARS = 1500
TOPICS = ("settings", "changelog", "roadmap", "docs", "code", "explain")
NOTHING = "Nothing found about that in my own files."


class AboutArvexTool(Tool):
    name = "about_arvex"
    description = ("Look up details about yourself, ARVEX: your live settings, your changelog, your roadmap, "
                   "your docs (search by keyword) or a summary of your own code modules. Use it when asked "
                   "about yourself and the live settings block doesn't answer it. Never invent features. "
                   "Topic explain: find the part of your own code that does something (query: what Dilshan "
                   "asked about; depth: overview or deeper). Explain it to a beginner in two or three plain "
                   "spoken sentences and name the file once. Never read code, function names, signatures, "
                   "symbols or paths aloud. For 'go deeper', call again with depth deeper on the same file.")
    input_schema = {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "enum": list(TOPICS)},
            "query": {"type": "string", "description": "Keywords for docs or explain, or a version for changelog"},
            "depth": {"type": "string", "enum": list(DEPTHS), "description": "For explain: overview or deeper"},
        },
        "required": ["topic"],
    }
    untrusted = False  # only ARVEX's own bundled files

    def __init__(self, state=None, root: Path = ROOT) -> None:
        self.state = state
        self.root = root
        self._index = CodeIndex(root)

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        topic = str(args.get("topic", ""))
        query = str(args.get("query", "") or "")
        depth = str(args.get("depth", "") or "overview")
        text = await asyncio.to_thread(self._look_up, topic, query, depth)
        return ToolResult(text or NOTHING)

    def _look_up(self, topic: str, query: str, depth: str = "overview") -> str:
        if topic == "settings":
            return "\n".join(self.state.lines()) if self.state is not None else ""
        if topic == "changelog":
            return self._changelog(query)
        if topic == "roadmap":
            return _read(self.root / "docs" / "ROADMAP.md")[:MAX_CHARS]
        if topic == "docs":
            return self._search_docs(query)
        if topic == "code":
            return code_summary(self.root / "arvex")[:MAX_CHARS]
        if topic == "explain":
            return explain(self._index, query, depth) if query.strip() else NOT_YET
        return ""

    def _changelog(self, version: str) -> str:
        text = _read(self.root / "CHANGELOG.md")
        sections = re.split(r"(?m)^## ", text)[1:]
        version = version.strip().lstrip("v")
        for section in sections:
            if not version or section.startswith((f"[{version}]", f"[{version}.")):
                return "## " + section[:MAX_CHARS]
        return ""

    def _search_docs(self, query: str) -> str:
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
        if not words:
            return ""
        files = [self.root / "README.md", *sorted((self.root / "docs").glob("*.md"))]
        hits: list[tuple[int, int, str]] = []
        for path in files:
            for para in re.split(r"\n\s*\n", _read(path)):
                low = para.lower()
                # More of the asked words first, then more hits: a long table full of "password"
                # must not push a paragraph about the "wake word" out of the top three
                matched = sum(1 for w in words if w in low)
                if matched:
                    count = sum(low.count(w) for w in words)
                    flat = " ".join(para.split())
                    # Start near the whole query, else its first word found, so a long table still shows it
                    found = [i for i in (flat.lower().find(w) for w in [" ".join(words), *words]) if i >= 0]
                    start = max(0, found[0] - 100) if found else 0
                    hits.append((matched, count, f"{path.name}: {flat[start:start + 400]}"))
        hits.sort(key=lambda h: (-h[0], -h[1]))
        return "\n".join(text for _, _, text in hits[:3])[:MAX_CHARS]


def code_summary(package: Path) -> str:
    """One line per module of ARVEX's code, from its docstring. No source is included."""
    lines = []
    for path in sorted(package.glob("*.py")):
        try:
            doc = ast.get_docstring(ast.parse(_read(path))) or ""
        except SyntaxError:
            doc = ""
        if doc and path.stem != "__init__":
            lines.append(f"{path.stem}: {doc.splitlines()[0]}")
    return "\n".join(lines)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""
