"""#219: the conversation sent to the backup brain fits its context, newest turns first."""

import pytest

from arvex import brain as brain_module
from arvex.brain import BACKUP_MAX_TOKENS, CHARS_PER_TOKEN, CONTEXT_ENV, MAX_TURN_CHARS, Brain, _context_chars

from .fakes import FakeClient
from .test_providers import FakeProvider


def brain_with(history, private_ok=True):
    brain = Brain(FakeClient([]), model="m", backup=FakeProvider("x", private_ok=private_ok))
    brain.history = history
    return brain


def turns(n, size=100):
    out = []
    for i in range(n):
        out.append({"role": "user", "content": f"q{i} " + "a" * size})
        out.append({"role": "assistant", "content": f"r{i} " + "b" * size})
    return out


def test_short_conversations_go_whole(monkeypatch):
    monkeypatch.delenv(CONTEXT_ENV, raising=False)
    messages = brain_with(turns(2))._backup_messages("and now?")
    assert len(messages) == 5 and messages[-1] == {"role": "user", "content": "and now?"}


def test_oldest_turns_are_dropped_to_fit(monkeypatch):
    monkeypatch.setenv(CONTEXT_ENV, "1024")  # 3072 chars, 1200 kept for the reply
    messages = brain_with(turns(6, size=500))._backup_messages("and now?", system="s" * 200)
    total = sum(len(m["content"]) for m in messages) + 200
    assert total <= _context_chars() - BACKUP_MAX_TOKENS * CHARS_PER_TOKEN
    assert messages[0]["role"] == "user" and messages[0]["content"].startswith("q")
    assert messages[-2]["content"].startswith("r5")  # the newest turn is kept


def test_one_long_answer_is_cut_not_everything_dropped(monkeypatch):
    monkeypatch.delenv(CONTEXT_ENV, raising=False)
    history = [{"role": "user", "content": "tell me a story"}, {"role": "assistant", "content": "z" * 5000}]
    messages = brain_with(history)._backup_messages("again?")
    assert len(messages[1]["content"]) <= MAX_TURN_CHARS + 4 and messages[1]["content"].endswith("...")


def test_a_huge_question_keeps_its_start(monkeypatch):
    monkeypatch.setenv(CONTEXT_ENV, "1024")
    messages = brain_with([])._backup_messages("w" * 20000)
    assert len(messages) == 1 and len(messages[0]["content"]) < 20000 and messages[0]["content"].endswith("...")


@pytest.mark.parametrize("raw, tokens", [("", 2048), ("8192", 8192), ("abc", 2048), ("100", 2048),
                                         ("999999", 2048)])
def test_context_setting(monkeypatch, raw, tokens):
    monkeypatch.setenv(CONTEXT_ENV, raw)
    assert _context_chars() == tokens * brain_module.CHARS_PER_TOKEN


def test_a_cloud_backup_still_gets_only_the_question():
    messages = brain_with(turns(2), private_ok=False)._backup_messages("and now?")
    assert messages == [{"role": "user", "content": "and now?"}]
