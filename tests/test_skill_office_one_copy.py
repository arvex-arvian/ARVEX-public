"""The office voice skills share one `ci_red` and one `clean_title` (#1264).

A split that copies either function back into another file would let the copies drift: one could
count the approval gate as red again, or read a raw token aloud. These checks fail on any copy.
"""

import importlib
import inspect
import pkgutil

import arvex.skills
from arvex.skills import (
    _office_status_gitea,
    _office_status_lines,
    _office_status_text,
    _office_updates_collect,
    office_status,
    office_ticket_pr,
    office_tickets,
    office_tickets_lines,
)


def test_every_office_skill_uses_the_one_ci_red():
    for module in (_office_status_gitea, office_tickets, office_tickets_lines, office_ticket_pr):
        assert module.ci_red is _office_status_text.ci_red, module.__name__
    for module in (office_tickets_lines, office_ticket_pr):
        assert module.ci_newest is _office_status_text.ci_newest, module.__name__
    assert office_tickets_lines.CI_CHECK == _office_status_text.CI_CHECK


def test_every_office_skill_uses_the_one_clean_title():
    for module in (office_status, _office_status_lines, office_tickets, office_tickets_lines,
                   _office_updates_collect):
        assert module.clean_title is _office_status_text.clean_title, module.__name__


OWNED = ("ci_red", "ci_newest", "clean_title")


def _office_modules():
    names = [m.name for m in pkgutil.iter_modules(arvex.skills.__path__) if "office" in m.name]
    return [importlib.import_module(f"arvex.skills.{name}") for name in sorted(names)
            if name != "_office_status_text"]


def test_office_modules_are_found():
    found = {module.__name__.rsplit(".", 1)[1] for module in _office_modules()}
    assert {"office_status", "office_tickets", "office_ticket_pr", "_office_status_gitea"} <= found
    assert "_office_status_text" not in found


def test_no_office_file_defines_its_own_copy():
    for name in OWNED:
        assert inspect.getmodule(getattr(_office_status_text, name)) is _office_status_text
    for module in _office_modules():
        source = inspect.getsource(module)
        for name in OWNED:
            assert f"def {name}(" not in source, f"{module.__name__} defines its own {name}"
            if hasattr(module, name):  # also catches a copy made by assignment
                assert getattr(module, name) is getattr(_office_status_text, name), f"{module.__name__}.{name}"
