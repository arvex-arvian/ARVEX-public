"""#39: updating and removing local models against a fake Ollama, and Ollama not running."""

import pytest

from arvex.skills import _local_models_api as api

from .local_models_fakes import GB, backup, dead_base, finished, make, ollama, ollama_down, tags  # noqa: F401

DOWN = "Ollama isn't running on this PC; start it, or see docs/LOCAL_BRAIN.md to install it."


async def test_update_unchanged(ollama):  # noqa: F811
    skill, ctx, notifier = make(backup("qwen2.5:3b"))
    assert await skill.run(ctx, ("update",)) == "Checking for a newer qwen 2.5 3b. I'll tell you when it's done."
    await finished(skill)
    assert ollama.pulled == ["qwen2.5:3b"] and notifier.lines == ["qwen 2.5 3b is already the newest copy."]


async def test_update_changed(ollama):  # noqa: F811
    ollama.after_pull = tags(("qwen2.5:3b", 1.9, "bbb"))
    skill, ctx, notifier = make(backup("qwen2.5:3b"))
    await skill.run(ctx, ("update",))
    await finished(skill)
    assert notifier.lines == ["qwen 2.5 3b is updated."]


async def test_update_checks_the_disk_for_the_installed_size(ollama):  # noqa: F811
    ollama.free = int(3 * GB)  # 1.9 + 2 GB headroom doesn't fit
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    assert "so I didn't start" in await skill.run(ctx, ("update",))
    assert ollama.pulled == []


@pytest.mark.parametrize("brain", [None, backup(can_hold=False)])
async def test_update_needs_an_ollama_backup_on_this_pc(ollama, brain):  # noqa: F811
    skill, ctx, _ = make(brain)
    assert await skill.run(ctx, ("update",)) == "There's no Ollama backup brain on this PC to update."
    assert ollama.pulled == []


async def test_update_of_a_model_not_downloaded(ollama):  # noqa: F811
    skill, ctx, _ = make(backup("qwen2.5:7b"))
    assert "isn't downloaded yet" in await skill.run(ctx, ("update",))
    assert ollama.pulled == []


async def test_remove_asks_then_deletes_on_yes(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:3b", 1.9, "a"), ("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    assert await skill.run(ctx, ("remove", "qwen 2 5 7b")) == "Remove qwen 2.5 7b? Say yes to confirm."
    assert ollama.deleted == []
    question = skill.take_question()
    assert question.line == "" and skill.take_question() is None
    assert await question.answer(True) == "Removed qwen 2.5 7b, 4.7 GB freed."
    assert ollama.deleted == ["qwen2.5:7b"]


async def test_a_cancelled_remove_keeps_the_model(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:3b", 1.9, "a"), ("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    assert await skill.take_question().answer(False) == "OK, I kept it."
    assert ollama.deleted == []


async def test_a_turn_between_the_remove_and_the_yes_keeps_the_model(ollama):  # noqa: F811
    # asked from the phone, or cut off: the question was never taken, and the next turn is about something else
    ollama.models = tags(("qwen2.5:3b", 1.9, "a"), ("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    skill.on_turn()  # "what's on my calendar"
    assert skill.take_question() is None and skill._removing is None
    assert ollama.deleted == []


async def test_a_fresh_remove_still_asks_after_on_turn(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make()
    skill.on_turn()  # on_turn runs before run() in the same turn
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    assert await skill.take_question().answer(True) == "Removed qwen 2.5 7b, 4.7 GB freed."


async def test_the_remove_question_isnt_taken_when_arvex_asked_something_else(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make()
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    assert skill.take_question(busy=True) is None
    assert skill.take_question() is None and ollama.deleted == []


async def test_a_500_from_ollama_is_not_called_down(ollama):  # noqa: F811
    ollama.tags_status = 500
    skill, ctx, _ = make()
    assert await skill.run(ctx, ("list",)) == "Ollama said: Ollama answered 500."


async def test_an_unexpected_download_failure_still_says_one_line(ollama, monkeypatch):  # noqa: F811
    async def broken(name):
        raise RuntimeError("boom")
        yield {}

    monkeypatch.setattr(api, "pull", broken)
    skill, ctx, notifier = make()
    skill._start(ctx, "qwen2.5:7b", None)
    await finished(skill)
    assert notifier.lines == ["The download of qwen 2.5 7b stopped."]


async def test_the_backup_brains_model_is_never_removed(ollama):  # noqa: F811
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    assert await skill.run(ctx, ("remove", "qwen 2 5 3b")) == "That's my backup brain, so I won't remove it."
    assert skill.take_question() is None


async def test_removing_a_model_it_doesnt_have(ollama):  # noqa: F811
    skill, ctx, _ = make()
    assert await skill.run(ctx, ("remove", "mistral")) == "I don't have mistral."
    assert skill.take_question() is None


async def test_a_remove_ollama_refuses_says_why(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:7b", 4.7, "b"))
    ollama.delete_status = 404
    skill, ctx, _ = make()
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    assert await skill.take_question().answer(True) == "I couldn't remove qwen 2.5 7b: model not found."


@pytest.mark.parametrize("request_", [("list",), ("pull", "qwen2.5:7b"), ("update",), ("remove", "qwen 2 5 7b")])
async def test_ollama_not_running_is_one_clear_line(ollama_down, request_):  # noqa: F811
    skill, ctx, notifier = make(backup())
    assert await skill.run(ctx, request_) == DOWN
    assert skill._pull is None and skill.take_question() is None


async def test_ollama_stopping_before_the_yes(ollama, monkeypatch):  # noqa: F811
    ollama.models = tags(("qwen2.5:7b", 4.7, "b"))
    skill, ctx, _ = make()
    await skill.run(ctx, ("remove", "qwen 2 5 7b"))
    monkeypatch.setattr(api, "BASE", dead_base())
    assert await skill.take_question().answer(True) == DOWN


async def test_ollama_down_mid_download_is_said(ollama_down):  # noqa: F811
    skill, ctx, notifier = make()
    skill._start(ctx, "qwen2.5:7b", None)
    await finished(skill)
    assert notifier.lines == ["The download of qwen 2.5 7b failed: Ollama isn't running."]


def test_only_this_pc():
    assert api.BASE == "http://127.0.0.1:11434"
