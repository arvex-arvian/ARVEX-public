"""The shape of a check result, shared by the builders."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class CheckReport:
    checks: list[Check] = field(default_factory=list)
    extra: dict = field(default_factory=dict)  # for example {"pdf": "skipped"}; never fails the report

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    @property
    def first_failure(self) -> str:
        return next((c.name for c in self.checks if not c.ok), "")

    def to_json(self) -> dict:
        return {"checks": [asdict(c) for c in self.checks], "ok": self.ok, **self.extra}
