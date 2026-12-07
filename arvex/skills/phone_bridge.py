"""The PC side of the iPhone app's Quick actions and Face ID approvals, and its speech recognition hook.

Moved out of `phone.py` (#1750), which re-exports every name.
"""

from __future__ import annotations

from ..phone_quick import FROM_PHONE, QuickOptions, QuickOutcome
from . import SkillContext
from .run_command import ALLOW_LIST, NAMES


class AssistantQuick:
    """The PC side of the phone's Quick actions (#115). The pickers list only the PC's own allow-lists: the
    installed apps, the commands that run without a question, and the ARVEX_PROJECTS names. A pick runs as
    one tool call through the assistant's `quick_action`, which is the brain's only tool path."""

    def __init__(self, ctx: SkillContext) -> None:
        self.ctx = ctx

    def _skill(self, name: str):
        return next((s for s in getattr(self.ctx.assistant, "skills", None) or [] if s.name == name), None)

    async def options(self) -> QuickOptions:
        apps_skill = self._skill("apps")
        catalog = getattr(getattr(apps_skill, "apps", None), "catalog", None)
        apps = sorted({a.name for a in (catalog.apps if catalog is not None else [])}, key=str.lower)
        commands = [{"id": key, "label": NAMES.get(key, key)} for key in ALLOW_LIST] if self._skill("run_command") \
            else []
        projects = list(getattr(self._skill("claude_code_jobs"), "projects", {}) or {})
        return QuickOptions(apps=apps, commands=commands, projects=projects)

    async def run(self, tool: str, args: dict) -> QuickOutcome | None:
        assistant = self.ctx.assistant
        if assistant is None or not hasattr(assistant, "quick_action"):
            return QuickOutcome("refused")
        outcome = await assistant.quick_action(tool, args, prefix=FROM_PHONE)
        if outcome is None:
            return None
        trusted = outcome.tool is not None and not outcome.tool.untrusted
        image = outcome.images[0].data if tool == "look_at_screen" and outcome.images else None
        return QuickOutcome(outcome.status, outcome.text, trusted, image)


class AssistantApprover:
    """The PC side of a Face ID approval (#14): the assistant decides whether the open question takes it."""

    def __init__(self, ctx: SkillContext) -> None:
        self.ctx = ctx

    def allowed(self) -> bool:
        check = getattr(self.ctx.assistant, "phone_approval_allowed", None)
        return bool(check()) if check is not None else False

    async def approve(self, confirm_id: str, phone_name: str) -> str:
        approve = getattr(self.ctx.assistant, "approve_from_phone", None)
        return approve(confirm_id, phone_name) if approve is not None else "refused"


def _transcriber(ctx: SkillContext):
    """The PC's own speech recognition, or None while it's off (typing-only mode, or still starting)."""
    model = getattr(ctx.assistant, "transcriber", None)
    return model.transcribe if model is not None else None
