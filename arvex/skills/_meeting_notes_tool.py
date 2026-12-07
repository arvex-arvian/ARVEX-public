"""Saved meeting notes: the delete handle the STRONG confirmer asks with. Split from meeting_notes.py (#1748)."""

from __future__ import annotations

from ..tools import Tier, Tool, ToolContext, ToolResult


class _DeleteNotes(Tool):
    """Only a handle for the assistant's STRONG confirmer (#48): never returned from tools(), so Claude can't
    call it, and never run. The question is the fixed line in ``args["line"]``."""

    name = "delete_meeting_notes"
    description = "Delete saved meeting notes."
    tier = Tier.STRONG
    irreversible = True

    def describe(self, args: dict) -> str | None:
        return str(args.get("line") or "")

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise RuntimeError("only used to ask")


_DELETE_TOOL = _DeleteNotes()
_DELETES = ("delete", "delete_all", "delete_old")
