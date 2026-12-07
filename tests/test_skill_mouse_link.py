from collections import namedtuple

import pytest

from arvex import mouse_link
from arvex.skills import SkillContext, discover
from arvex.skills.mouse_link import MouseLinkSkill

Addr = namedtuple("Addr", "ip port")
Conn = namedtuple("Conn", "status laddr raddr")


def conn(status="ESTABLISHED", local=50000, remote=15101):
    return Conn(status, Addr("192.168.1.5", local), Addr("192.168.1.6", remote))


# -- parsing: linked / not linked / port missing

def test_an_established_link_on_either_port_is_linked():
    assert mouse_link.parse_link([conn(remote=15101)]) == "linked"
    assert mouse_link.parse_link([conn(local=15100, remote=50001)]) == "linked"


def test_a_listening_or_closing_socket_is_not_a_link():
    assert mouse_link.parse_link([conn("LISTEN", 15100, 0), conn("TIME_WAIT", 50000, 15101)]) == "not linked"


def test_the_ports_missing_is_not_linked():
    assert mouse_link.parse_link([conn(local=50000, remote=443)]) == "not linked"
    assert mouse_link.parse_link([]) == "not linked"


def test_a_connection_without_a_remote_address_is_skipped():
    assert mouse_link.parse_link([Conn("ESTABLISHED", Addr("::1", 80), ())]) == "not linked"


# -- reading: a failed read is unknown, never down

def test_a_failed_read_is_unknown_not_down():
    def broken():
        raise PermissionError

    assert mouse_link.read_states(broken, pc="PRIVATE") == {"DILSHAN": "unknown", "PRIVATE": "unknown"}


def test_only_this_pc_is_read():
    assert mouse_link.read_states(lambda: "linked", pc="PRIVATE") == {"DILSHAN": "unknown", "PRIVATE": "linked"}


def test_an_unknown_pc_name_reads_nothing(monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "LAPTOP-X")
    called = []
    assert mouse_link.read_states(lambda: called.append(1) or "linked") == {"DILSHAN": "unknown", "PRIVATE": "unknown"}
    assert called == []


# -- the spoken answers

L, D, U = "linked", "not linked", "unknown"


@pytest.mark.parametrize("states, said", [
    ((L, L), "Mouse sharing is linked on both PCs."),
    ((L, D), "Mouse sharing is down on PRIVATE."),
    ((D, L), "Mouse sharing is down on DILSHAN."),
    ((D, D), "Mouse sharing is down on both PCs."),
    ((L, U), "Mouse sharing looks linked on DILSHAN, but I can't reach PRIVATE to check."),
    ((U, L), "Mouse sharing looks linked on PRIVATE, but I can't reach DILSHAN to check."),
    ((D, U), "Mouse sharing is down on DILSHAN, and I can't reach PRIVATE to check."),
    ((U, U), "I can't check the mouse link right now."),
])
def test_what_arvex_says(states, said):
    assert mouse_link.say(dict(zip(mouse_link.PCS, states, strict=True))) == said


# -- the skill

@pytest.fixture
def skill():
    return MouseLinkSkill()


@pytest.mark.parametrize("text", [
    "is the mouse linked", "Hey ARVEX, is the mouse connected?", "is the mouse sharing working",
    "is mouse sharing linked", "Is Mouse Without Borders working?", "is the shared mouse working",
    "Can you check the mouse link please?",
])
def test_the_phrases_that_ask(skill, text):
    assert skill.match(text) == "ask"


@pytest.mark.parametrize("text", [
    "what is Mouse Without Borders", "how do I link the mouse to the other PC", "my mouse is slow",
    "the mouse is broken", "turn off mouse sharing", "restart PowerToys",
    "is the mouse linked and also what's the weather", "how's the PC doing",
])
def test_the_phrases_that_do_not(skill, text):
    assert skill.match(text) is None


async def test_it_answers_from_this_pcs_reading(skill, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "DILSHAN")
    skill.read = lambda: "linked"
    assert await skill.run(SkillContext(), "ask") == (
        "Mouse sharing looks linked on DILSHAN, but I can't reach PRIVATE to check.")


def test_the_skill_is_discovered():
    assert MouseLinkSkill in discover()
