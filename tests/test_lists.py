import asyncio
from pathlib import Path

import pytest

from arvex.hub import UIHub
from arvex.lists import ListBook, ListError, list_key
from arvex.store import Store
from arvex.tools import ToolContext
from arvex.tools.lists import ListsTool


@pytest.fixture
def book(tmp_path: Path):
    with Store(tmp_path / "arvex.db") as store:
        yield ListBook(store)


def test_list_key_ignores_filler_case_and_punctuation() -> None:
    assert list_key("my Shopping list") == list_key("shopping") == "shopping"
    assert list_key("To-do") == list_key("to do list") == "todo"


def test_add_creates_list_and_skips_open_duplicates(book: ListBook) -> None:
    name, items, added = book.add("shopping list", ["milk", "Eggs"])
    assert name == "shopping"
    assert added == ["milk", "Eggs"]
    _, items, added = book.add("Shopping", ["MILK", "bread"])
    assert added == ["bread"]
    assert [i.text for i in items] == ["milk", "Eggs", "bread"]


def test_complete_matches_exact_then_unique_partial(book: ListBook) -> None:
    book.add("shopping", ["milk", "oat milk", "tea"])
    _, items, ticked = book.complete("shopping", "Milk")
    assert ticked == "milk"
    assert [(i.text, i.done) for i in items] == [("oat milk", False), ("tea", False), ("milk", True)]
    _, _, ticked = book.complete("shopping", "oat")
    assert ticked == "oat milk"


def test_complete_errors(book: ListBook) -> None:
    book.add("shopping", ["brown bread", "white bread"])
    with pytest.raises(ListError, match="Which one"):
        book.complete("shopping", "bread")
    with pytest.raises(ListError, match="can't see jam on the shopping list"):
        book.complete("shopping", "jam")
    with pytest.raises(ListError):
        book.complete("garden", "jam")


def test_several_lists_stay_separate_and_last_used_is_default(book: ListBook) -> None:
    book.add("shopping", ["milk"])
    book.add("to-do", ["call the dentist"])
    assert book.items("shopping")[1][0].text == "milk"
    assert [i.text for i in book.items("to do")[1]] == ["call the dentist"]  # read last
    assert book.names() == ["to-do", "shopping"]
    name, items, added = book.add(None, ["post the parcel"])
    assert (name, added) == ("to-do", ["post the parcel"])
    assert book.items()[0] == "to-do"
    assert [i.text for i in book.items("shopping")[1]] == ["milk"]
    assert book.items()[0] == "shopping"


def test_no_lists_and_no_name_asks_which(book: ListBook) -> None:
    with pytest.raises(ListError, match="Which list"):
        book.add(None, ["milk"])
    with pytest.raises(ListError):
        book.items()


def test_lists_survive_reopening(tmp_path: Path) -> None:
    path = tmp_path / "arvex.db"
    with Store(path) as store:
        ListBook(store).add("shopping", ["milk"])
    with Store(path) as store:
        assert [i.text for i in ListBook(store).items("shopping")[1]] == ["milk"]


def test_limits(book: ListBook) -> None:
    with pytest.raises(ListError):
        book.add("shopping", ["  "])
    _, items, added = book.add("shopping", ["x" * 500])
    assert len(items[0].text) == 120


def test_cap_counts_only_open_items_and_duplicates_skip_first(book: ListBook, monkeypatch) -> None:
    monkeypatch.setattr("arvex.lists.MAX_ITEMS_PER_LIST", 3)
    book.add("shopping", ["a", "b", "c"])
    with pytest.raises(ListError):
        book.add("shopping", ["d"])
    # Only duplicates: not "full", just nothing new.
    assert book.add("shopping", ["a"])[2] == []
    book.complete("shopping", "a")
    book.complete("shopping", "b")
    _, items, added = book.add("shopping", ["d", "e"])
    assert added == ["d", "e"]
    assert sum(1 for i in items if not i.done) == 3


def test_tool_database_calls_share_one_worker_thread(book: ListBook) -> None:
    import threading
    seen: set[int] = set()
    real = book.items

    def spy(name):
        seen.add(threading.get_ident())
        return real(name)

    book.add("shopping", ["milk"])
    book.items = spy  # type: ignore[method-assign]
    tool = ListsTool(book)
    run(tool, {"action": "show"})
    run(tool, {"action": "show"})
    assert len(seen) == 1


def run(tool: ListsTool, args: dict):
    return asyncio.run(tool.run(args, ToolContext()))


def test_tool_add_show_complete_and_pushes_to_face(book: ListBook) -> None:
    sent = []

    async def show(name, items, changed):
        sent.append((name, items, changed))

    tool = ListsTool(book, show)
    result = run(tool, {"action": "add", "list": "shopping", "items": ["milk"]})
    assert result.ok and "Added milk to the shopping list" in result.text
    assert sent[-1] == ("shopping", [{"text": "milk", "done": False}], "milk")
    result = run(tool, {"action": "complete", "item": "milk"})
    assert result.ok and "0 left" in result.text
    assert sent[-1] == ("shopping", [{"text": "milk", "done": True}], "milk")
    result = run(tool, {"action": "show", "list": "shopping"})
    assert "empty" in result.text and sent[-1][2] is None


def test_tool_reads_at_most_four_aloud(book: ListBook) -> None:
    tool = ListsTool(book)
    run(tool, {"action": "add", "list": "shopping", "items": list("abcdefg")})
    text = run(tool, {"action": "show"}).text
    assert text.startswith("7 open") and "a, b, c, d." in text and "e," not in text
    assert "rest are on screen" in text


def test_tool_reports_errors_without_raising(book: ListBook) -> None:
    tool = ListsTool(book)
    assert not run(tool, {"action": "complete", "item": "milk"}).ok
    assert not run(tool, {"action": "dance"}).ok
    assert not run(tool, {"action": "add", "items": "milk"}).ok


def test_tool_survives_a_broken_face(book: ListBook) -> None:
    async def show(name, items, changed):
        raise RuntimeError("no face")

    assert run(ListsTool(book, show), {"action": "add", "list": "a", "items": ["x"]}).ok


def test_tool_does_nothing_once_cancelled(book: ListBook) -> None:
    ctx = ToolContext()
    ctx.cancelled.set()
    result = asyncio.run(ListsTool(book).run({"action": "add", "list": "a", "items": ["x"]}, ctx))
    assert not result.ok and book.names() == []


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)


def test_hub_list_messages() -> None:
    async def go() -> list[dict]:
        hub = UIHub()
        ws = FakeWS()
        hub.clients.add(ws)
        await hub.send_list("shopping", [{"text": "milk", "done": False}], "milk")
        await hub.hide_list()
        return ws.sent

    assert asyncio.run(go()) == [
        {"type": "list", "name": "shopping", "items": [{"text": "milk", "done": False}], "changed": "milk"},
        {"type": "list", "hide": True},
    ]
