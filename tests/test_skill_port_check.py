""""What's using your ports?" (#1097): answered locally from fake holders, never with a command line."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from arvex import ports
from arvex.ports import ARVEX, FOREIGN, SELF, STARTER, Holder
from arvex.skills import SkillContext
from arvex.skills.port_check import PortCheckSkill

SKILL = PortCheckSkill()


@pytest.mark.parametrize("text", [
    "ARVEX, what's using your ports?", "what is using your ports", "whats on your ports", "who's using your ports?",
    "what's using ARVEX's ports", "check your ports please", "are your ports free?",
    "which programs are using the ports",
])
def test_it_hears_the_question(text):
    assert SKILL.match(text) == "ports"


@pytest.mark.parametrize("text", [
    "what's using my CPU", "what are ports", "open the ports page", "what's using your ports and why is it slow today",
    "how do I forward ports on my router",
])
def test_it_leaves_other_questions_to_claude(text):
    assert SKILL.match(text) is None


def test_it_names_each_port_and_who_holds_it(monkeypatch):
    monkeypatch.delenv("ARVEX_PHONE_PORT", raising=False)
    monkeypatch.setenv("ARVEX_STARTER_PORT", "8777")
    held = {8765: Holder(1, "python.exe", "", SELF), 8766: Holder(42, "node.exe", "node --token ***", FOREIGN),
            8777: Holder(31, "pythonw.exe", "", STARTER)}
    monkeypatch.setattr(ports, "holder", lambda port: held.get(port))
    line = asyncio.run(SKILL.run(SkillContext(settings=SimpleNamespace(port=8765)), "ports"))
    assert line == ("Face port 8765: me. Phone port 8766: another program, node.exe. "
                    "Starter port 8777: the starter.")
    assert "--token" not in line


def test_free_ports_another_arvex_and_an_unnamed_program(monkeypatch):
    monkeypatch.delenv("ARVEX_PHONE_PORT", raising=False)
    monkeypatch.delenv("ARVEX_STARTER_PORT", raising=False)
    held = {8765: Holder(7, "python.exe", "", ARVEX), 8767: Holder(9, "", "", FOREIGN)}
    monkeypatch.setattr(ports, "holder", lambda port: held.get(port))
    line = asyncio.run(SKILL.run(SkillContext(), "ports"))
    assert line == ("Face port 8765: another ARVEX, process 7. Phone port 8766: free. "
                    "Starter port 8767: another program, process 9.")
