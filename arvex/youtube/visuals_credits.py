"""`credits.json` and the "Credits" block for every outside clip of a Short. Split out of `visuals.py` (#1767);
`VisualsMaker` gets these methods from `VisualsCreditsMixin`. `from arvex.youtube.visuals import X` still works for
every name here."""

from __future__ import annotations

import json

from .stock import StockClip


class VisualsCreditsMixin:
    """VisualsMaker methods that keep `credits.json` and `credits.md`."""

    # --- credits -----------------------------------------------------------------------------------------

    def _load_credits(self) -> dict[int, dict]:
        try:
            data = json.loads((self.folder.path / "credits.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {e["line"]: e for e in data if isinstance(e, dict) and isinstance(e.get("line"), int)} \
            if isinstance(data, list) else {}

    def _write_credits(self, lines: set[int]) -> None:
        entries = [e for n, e in sorted(self._credits.items()) if n in lines and self.folder.clip(n, "stock").is_file()]
        self._credits = {e["line"]: e for e in entries}
        (self.folder.path / "credits.json").write_text(json.dumps(entries, indent=2), encoding="utf-8")
        (self.folder.path / "credits.md").write_text(credits_block(entries), encoding="utf-8")


def credit_entry(n: int, clip: StockClip) -> dict:
    return {"line": n, "source": "pexels", "author": clip.author, "author_url": clip.author_url,
            "licence": clip.licence, "licence_url": clip.licence_url, "link": clip.link, "id": clip.id}


def credits_block(entries: list[dict]) -> str:
    """The "Credits" block for the description draft."""
    if not entries:
        return ""
    lines = ["Credits", ""]
    for e in entries:
        lines.append(f"Line {e['line']}: video by {e['author']} on Pexels ({e['licence']}) {e['link']}")
    return "\n".join(lines) + "\n"
