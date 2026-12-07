"""The YouTube policy checklist is plain data and stays out of the live loop."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from arvex.youtube import policy
from arvex.youtube.policy import Check, PolicyItem

ROOT = Path(__file__).resolve().parent.parent


def test_checklist_loads() -> None:
    items = policy.checklist()
    assert items
    assert all(isinstance(entry, PolicyItem) for entry in items)


def test_ids_are_unique_snake_case() -> None:
    ids = [entry.id for entry in policy.checklist()]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", i) for i in ids)


def test_required_items_present() -> None:
    assert len(policy.REQUIRED_IDS) == 7  # content_rules joined in #1025
    assert policy.REQUIRED_IDS <= {entry.id for entry in policy.checklist()}


def test_every_item_is_auto_or_needs_owner_with_a_question() -> None:
    for entry in policy.checklist():
        assert entry.check in (Check.AUTO, Check.NEEDS_OWNER)
        assert entry.question.strip().endswith("?")
        assert entry.why.strip()


def test_check_values_are_the_plain_words() -> None:
    assert {c.value for c in Check} == {"auto", "needs_owner"}


def test_item_lookup_and_unknown_id() -> None:
    assert policy.item("real_value").check is Check.NEEDS_OWNER
    with pytest.raises(KeyError):
        policy.item("nope")


def test_core_does_not_import_youtube_yet() -> None:
    startup = [f"startup/{p.name}" for p in sorted((ROOT / "arvex" / "startup").glob("*.py"))]
    parts = [f"assistant_parts/{p.name}" for p in sorted((ROOT / "arvex" / "assistant_parts").glob("*.py"))]
    assert parts
    for name in ("assistant.py", "main.py", *startup, *parts):
        text = (ROOT / "arvex" / name).read_text(encoding="utf-8")
        assert "arvex.youtube" not in text
        assert not re.search(r"from\s+\.+youtube|from\s+(arvex|\.+)\s+import\s+youtube", text)
