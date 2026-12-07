"""The system prompt every brain is graded with (#26): the backup brain's persona and its JSON tool block.

The tool registry here is schema-only: each local tool's class name and `input_schema`, so the prompt and the
grader see the same tools ARVEX offers a local brain, and no tool is ever built or run. The user's name is a fixed
invented one, so runs repeat and nothing comes from the owner's config.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..brain.local import BACKUP_PROMPT, BACKUP_TOOLS_PROMPT
from ..local_persona import local_prompt
from ..local_tools import tool_block
from ..reply_length import NORMAL
from ..tools.about import AboutArvexTool
from ..tools.controls import SetFaceTool, SetVoiceTool, SleepTool
from ..tools.lists import ListsTool
from ..tools.policy import ToolPolicy
from ..tools.weather import WeatherTool

USER_NAME = "Sam"  # invented: never the owner's name
_TOOL_CLASSES = (WeatherTool, ListsTool, SetFaceTool, SetVoiceTool, SleepTool, AboutArvexTool)


@dataclass(frozen=True)
class SchemaOnly:
    """A tool's name and schema, with no `run`: enough for `tool_block` and `local_tools.validate`."""

    name: str
    input_schema: dict


class SchemaRegistry:
    """The local tools by name, schema only."""

    def __init__(self) -> None:
        self._tools = {cls.name: SchemaOnly(cls.name, cls.input_schema) for cls in _TOOL_CLASSES}

    def get(self, name: str) -> SchemaOnly | None:
        return self._tools.get(name)


REGISTRY = SchemaRegistry()
POLICY = ToolPolicy()  # every tool switched on, as in a default install


def system_for(no_tools: bool = False) -> str:
    """The backup brain's system prompt with the tool block, or the no-tools one."""
    if no_tools:
        return local_prompt(BACKUP_PROMPT, USER_NAME, NORMAL)
    return local_prompt(BACKUP_TOOLS_PROMPT, USER_NAME, NORMAL) + "\n\n" + tool_block(REGISTRY, POLICY)
