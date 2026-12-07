"""The plain messages the backend sends the face, split out of `arvex/hub.py` (#1731).

`UIHub` gets these methods from `HubSends`; each one sets what it keeps and sends one message with
`broadcast` (from `HubClients`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable


class HubSends:
    """Notes sign, guide card, level, transcript, sources, web search, face design, pause and errors."""

    notes: dict | None
    guide: dict | None
    paused: bool
    broadcast: Callable[[dict], Awaitable[None]]

    async def set_notes(self, active: bool, paused: bool = False, started_at: float = 0.0,
                        elapsed_s: float = 0.0) -> None:
        """Show or clear the "Taking notes" sign. ``started_at`` is epoch seconds; ``elapsed_s`` leaves out pauses."""
        self.notes = {"active": True, "paused": paused, "started_at": round(started_at, 3),
                      "elapsed_s": round(elapsed_s, 3)} if active else None
        await self.broadcast({"type": "notes", **(self.notes or {"active": False})})

    async def show_guide(self, card: dict | None) -> None:
        """Show a guided session's card (line to read, progress, result), or take it away with None."""
        self.guide = dict(card) if card else None
        await self.broadcast({"type": "guide", **(self.guide or {"hide": True})})

    async def send_level(self, level: float) -> None:
        await self.broadcast({"type": "level", "value": round(float(level), 3)})

    async def send_transcript(self, role: str, text: str, final: bool = True) -> None:
        await self.broadcast({"type": "transcript", "role": role, "text": text, "final": final})

    async def send_sources(self, items: list[dict]) -> None:
        """Tell the face which sites the answer came from (title and site, at most 5)."""
        clean = [{"title": str(i.get("title", "")), "site": str(i.get("site", ""))} for i in items[:5]]
        await self.broadcast({"type": "sources", "items": clean})

    async def send_websearch(self, enabled: bool) -> None:
        await self.broadcast({"type": "websearch", "enabled": enabled})

    async def set_face(self, design: str) -> None:
        """Show another face design: a design's name, or "next" for the next one."""
        await self.broadcast({"type": "face", "face": design})

    async def set_paused(self, paused: bool) -> None:
        self.paused = paused
        await self.broadcast({"type": "paused", "paused": paused})

    async def send_error(self, message: str) -> None:
        await self.broadcast({"type": "error", "message": message})
