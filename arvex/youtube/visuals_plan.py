"""Reading a Short's visuals plan: which source each shot-list line uses, and the report of a run. Split out of
`visuals.py` (#1767); `VisualsMaker` gets these methods from `VisualsPlanMixin`.
`from arvex.youtube.visuals import X` still works for every name here."""

from __future__ import annotations

from dataclasses import dataclass, field

from .shotlist import KINDS, Shot, parse

SOURCE_NAMES = {"screen": "the screen", "face": "the face", "title": "a title card", "stock": "stock"}


@dataclass
class Report:
    made: list[int] = field(default_factory=list)
    needs_screen: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # spoken, e.g. NO_STOCK_KEY
    total: int = 0
    stopped: str = ""  # spoken instead of the counts when the step couldn't start or failed as a whole (T5)


def say_numbers(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"Line {numbers[0]}"
    return "Lines " +", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"


class VisualsPlanMixin:
    """VisualsMaker methods that read the plan and pick a line's source."""

    # --- reading the plan -------------------------------------------------------------------------------

    def shots(self) -> list[Shot]:
        try:
            parsed = parse(self.folder.read_script())
        except (OSError, UnicodeDecodeError):
            return []
        out = []
        for shot in parsed:
            kind = self.overrides.kinds.get(shot.n)
            if kind is not None:
                shot = Shot(shot.n, shot.text, kind, query=shot.text if kind == "stock" else shot.query)
            out.append(shot)
        return out

    def shot(self, n: int) -> Shot | None:
        return next((s for s in self.shots() if s.n == n), None)

    def describe(self, n: int) -> str:
        shot = self.shot(n)
        if shot is None:
            return f"There's no line {n}."
        if shot.kind is None:
            return f"Line {n} has an unknown hint, so I haven't picked a source."
        source = SOURCE_NAMES[shot.kind]
        state = "" if self.folder.clip(n, shot.kind).is_file() else ", not made yet"
        if shot.kind == "screen" and state:
            state = ", not recorded yet"
        return f"Line {n} uses {source}{state}."

    def set_source(self, n: int, kind: str) -> str:
        if kind not in KINDS:
            return "I can use the screen, the face, a title card or stock."
        if self.shot(n) is None:
            return f"There's no line {n}."
        self.overrides.set(n, kind)
        return f"Line {n} will use {SOURCE_NAMES[kind]}."
