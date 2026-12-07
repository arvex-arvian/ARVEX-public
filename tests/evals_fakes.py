"""A scripted brain for the evals tests (#26): no network, no key."""

from __future__ import annotations

from arvex.evals.cases import Case
from arvex.providers import ProviderError


class FakeBrain:
    """Replies from `script` by the question's text; a ProviderError or an Exception in the script is raised.
    A list reply is streamed piece by piece."""

    name = "Fake brain"
    model = "fake-1"

    def __init__(self, script: dict, kind: str = "local", ready: tuple[bool, str] = (True, "Fake is ready."),
                 api_key: str = "") -> None:
        self.script = script
        self.kind = kind
        self._ready = ready
        self._key = api_key
        self.asked: list[tuple[str, list[dict]]] = []
        self.can_hold = False

    @property
    def private_ok(self) -> bool:
        return True

    async def stream(self, system: str, messages: list[dict], max_tokens: int = 1024):
        self.asked.append((system, messages))
        reply = self.script.get(messages[-1]["content"], "")
        if isinstance(reply, BaseException):
            raise reply
        for piece in reply if isinstance(reply, list) else [reply]:
            yield piece

    async def check(self) -> tuple[bool, str]:
        return self._ready


def case(cid: str = "c1", category: str = "persona", say: str = "hello", **rules) -> Case:
    return Case(cid, category, say, rules or {"tool": "none"})


__all__ = ["FakeBrain", "ProviderError", "case"]
