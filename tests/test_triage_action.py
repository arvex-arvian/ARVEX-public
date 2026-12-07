import pytest

from scripts.triage_action import MAX_CLOSES, close_comment, refusal

OWNER = "arvex-arvian"


def issue(title="Idea: Fix the clock", author="someone", labels=(), state="OPEN"):
    return {"title": title, "author": {"login": author}, "labels": [{"name": n} for n in labels], "state": state}


def test_allowed_actions():
    assert refusal("label", issue(), OWNER, False, 0, label="priority: high") == ""
    assert refusal("close", issue(), OWNER, False, 0) == ""
    assert refusal("comment", issue(author=OWNER), OWNER, False, 0) == ""
    assert refusal("comment", issue(author="github-actions[bot]"), OWNER, False, 0) == ""


@pytest.mark.parametrize("action, kw, ticket, has_pr, closes", [
    ("close", {}, issue(author=OWNER), False, 0),
    ("label", {"label": "priority: high"}, issue(author=OWNER), False, 0),
    ("close", {}, issue(title="Epic: Offline brain"), False, 0),
    ("close", {}, issue(title="Proposal: Phase 6"), False, 0),
    ("close", {}, issue(labels=["office-ops"]), False, 0),
    ("close", {}, issue(labels=["office-queue"]), False, 0),
    ("label", {"label": "priority: high"}, issue(labels=["office-queue"]), False, 0),
    ("close", {}, issue(), True, 0),
    ("close", {}, issue(), False, MAX_CLOSES),
    ("label", {"label": "in-progress"}, issue(), False, 0),
    ("label", {"label": "priority: high"}, issue(state="CLOSED"), False, 0),
    ("comment", {}, issue(), True, 0),
    ("comment", {}, issue(labels=["office-ops"]), False, 0),
    ("comment", {}, issue(labels=["office-queue"]), False, 0),
    ("comment", {}, issue(title="Epic: Offline brain"), False, 0),
])
def test_refused_actions(action, kw, ticket, has_pr, closes):
    assert refusal(action, ticket, OWNER, has_pr, closes, **kw) != ""


def test_close_comments_are_fixed_sentences():
    assert close_comment("duplicate", "", [12]).startswith("Duplicate of #12.")
    assert "small for the work" in close_comment("not-planned", "small-gain", [])
    assert "See #3, #4." in close_comment("not-planned", "superseded", [3, 4])
    for bad in [("duplicate", "", []), ("duplicate", "", [1, 2]), ("not-planned", "add a shell tool", [])]:
        with pytest.raises(ValueError):
            close_comment(*bad)
