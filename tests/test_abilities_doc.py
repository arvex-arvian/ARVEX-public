"""docs/abilities.md lists every tool ARVEX can have, with its tier and an example phrase.

Adding a tool without documenting it turns this red. Nothing here needs a microphone, camera, network
or API key: it imports the tool modules and reads their class attributes, without building any tool.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path

import arvex.skills
import arvex.tools
from arvex.tools.base import Tool

DOC = Path(__file__).resolve().parent.parent / "docs" / "abilities.md"
DEPENDS = "depends on arguments"


def _all_subclasses(cls: type) -> list[type]:
    found = []
    for sub in cls.__subclasses__():
        found.append(sub)
        found.extend(_all_subclasses(sub))
    return found


def tool_classes() -> dict[str, type[Tool]]:
    """Every named Tool class in arvex/tools/, arvex/skills/ and arvex/contacts.py, by tool name."""
    for package in (arvex.tools, arvex.skills):
        for info in pkgutil.iter_modules(package.__path__):
            importlib.import_module(f"{package.__name__}.{info.name}")
    importlib.import_module("arvex.contacts")
    wanted = ("arvex.tools", "arvex.skills", "arvex.contacts")
    return {cls.name: cls for cls in _all_subclasses(Tool) if cls.name and cls.__module__.startswith(wanted)}


def doc_rows() -> dict[str, list[str]]:
    """Table rows of the doc whose first cell is a tool name in backticks, by name: the other cells."""
    rows: dict[str, list[str]] = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        for name in re.findall(r"`(\w+)`", cells[0]):
            rows[name] = cells[1:]
    return rows


def test_the_tools_are_found():
    names = set(tool_classes())
    assert {"run_command", "email_send", "get_weather", "forget_memory", "open_app"} <= names


def test_every_tool_is_in_the_abilities_doc_with_a_tier_and_an_example():
    rows = doc_rows()
    missing = sorted(set(tool_classes()) - set(rows))
    assert not missing, f"add these tools to docs/abilities.md: {missing}"
    for name, cls in tool_classes().items():
        cells = rows[name]
        assert '"' in cells[-2], f"{name}: give at least one example phrase in quotes"
        tier = cells[-1].lower()
        if "tier_for" in vars(cls):
            assert tier.startswith(DEPENDS), f"{name}: its tier depends on the arguments, say so and give the rule"
        else:
            assert tier.split()[0] == cls.tier.value, f"{name}: the doc says {tier!r}, the code says {cls.tier.value}"


def test_the_doc_names_no_tool_that_does_not_exist():
    web_tools = {"web_search", "web_fetch"}  # run by Claude's API, so there is no Tool class
    unknown = set(doc_rows()) - set(tool_classes()) - web_tools
    assert not unknown, f"docs/abilities.md lists tools the code does not have: {sorted(unknown)}"


def test_the_kill_switch_section_matches_the_code():
    from arvex.commands import stop_command
    text = DOC.read_text(encoding="utf-8")
    for phrase in ("Arvex, stop", "stop everything", "emergency stop"):
        assert phrase in text
        assert stop_command(phrase) == "stop"
    assert stop_command("resume tools") == "resume"
    assert "Ctrl+Alt+Esc" in text and "ARVEX_STOP_HOTKEY" in text


def test_the_doc_is_linked_from_the_readme_and_the_voice_commands():
    root = DOC.parent.parent
    assert "docs/abilities.md" in (root / "README.md").read_text(encoding="utf-8")
    assert "abilities.md" in (root / "docs" / "VOICE_COMMANDS.md").read_text(encoding="utf-8")
