"""#39: the local model manager against a fake Ollama: list, download, update, remove, and every refusal."""

import asyncio

from arvex.skills import _local_models_api as api

from .local_models_fakes import GB, backup, finished, make, ollama, tags  # noqa: F401


async def _until(ready) -> None:
    while not ready():
        await asyncio.sleep(0.01)


async def test_list_names_sizes_and_the_backup_brain(ollama):  # noqa: F811
    ollama.models = tags(("qwen2.5:3b", 1.93, "a"), ("llama3.2:3b", 2.02, "b"))
    skill, ctx, _ = make(backup("qwen2.5:3b"))
    assert await skill.run(ctx, ("list",)) == \
        "I have 2 local models: llama 3.2 3b, 2.0 GB; qwen 2.5 3b, 1.9 GB. My backup brain is qwen 2.5 3b."


async def test_a_refused_model_downloads_nothing(ollama):  # noqa: F811
    skill, ctx, _ = make()
    assert (await skill.run(ctx, ("refuse", "mistral"))).startswith("I can only fetch these: qwen 2.5 3b")
    assert ollama.pulled == [] and skill._pull is None


async def test_a_download_says_the_size_runs_in_the_background_and_says_when_done(ollama):  # noqa: F811
    ollama.pull_gate = asyncio.Event()
    ollama.pull_lines = [{"status": "downloading", "total": 100, "completed": 40}, {"status": "success"}]
    skill, ctx, notifier = make()
    assert await skill.run(ctx, ("pull", "qwen2.5:7b")) == \
        "Downloading qwen 2.5 7b, about 4.7 GB. I'll tell you when it's done."
    assert not skill._pull.done()  # run() returned while the download waits
    assert await skill.run(ctx, ("list",))  # still answering
    ollama.pull_gate.set()
    await finished(skill)
    assert ollama.pulled == ["qwen2.5:7b"] and notifier.lines == ["qwen 2.5 7b is downloaded."]


async def test_only_one_download_at_a_time(ollama):  # noqa: F811
    ollama.pull_gate = asyncio.Event()
    ollama.pull_lines = [{"status": "downloading", "total": 200, "completed": 80}, {"status": "success"}]
    skill, ctx, _ = make(backup())
    await skill.run(ctx, ("pull", "qwen2.5:7b"))
    await asyncio.wait_for(_until(lambda: skill._percent == 40), 5)
    assert await skill.run(ctx, ("pull", "llama3.2:3b")) == "I'm already downloading qwen 2.5 7b, 40% so far."
    assert await skill.run(ctx, ("update",)) == "I'm already downloading qwen 2.5 7b, 40% so far."
    ollama.pull_gate.set()
    await finished(skill)
    assert ollama.pulled == ["qwen2.5:7b"]


async def test_not_enough_disk_does_not_start(ollama):  # noqa: F811
    ollama.free = int(3.1 * GB)
    skill, ctx, _ = make()
    assert await skill.run(ctx, ("pull", "qwen2.5:7b")) == \
        "That needs about 4.7 GB and there's 3.1 GB free on C:, so I didn't start."
    assert skill._pull is None and ollama.pulled == []


async def test_the_headroom_counts(ollama):  # noqa: F811
    ollama.free = int(5.5 * GB)  # 4.7 fits, but not with 2 GB to spare
    skill, ctx, _ = make()
    assert "so I didn't start" in await skill.run(ctx, ("pull", "qwen2.5:7b"))


async def test_a_disk_that_cant_be_read_does_not_start(ollama, monkeypatch):  # noqa: F811
    def broken(where=None):
        raise OSError("no drive")

    monkeypatch.setattr(api, "free_bytes", broken)
    skill, ctx, _ = make()
    assert await skill.run(ctx, ("pull", "qwen2.5:7b")) == "I couldn't check the free disk space, so I didn't start."
    assert skill._pull is None


async def test_a_failed_download_says_why(ollama):  # noqa: F811
    ollama.pull_lines = [{"status": "pulling manifest"}, {"error": "max retries exceeded: no space left on device"}]
    skill, ctx, notifier = make()
    await skill.run(ctx, ("pull", "llama3.2:3b"))
    await finished(skill)
    assert notifier.lines == ["The download of llama 3.2 3b failed: max retries exceeded: no space left on device."]


async def test_a_download_cut_off_before_success_is_a_failure(ollama):  # noqa: F811
    ollama.pull_lines = [{"status": "downloading", "total": 10, "completed": 5}]
    skill, ctx, notifier = make()
    await skill.run(ctx, ("pull", "llama3.2:3b"))
    await finished(skill)
    assert notifier.lines == ["The download of llama 3.2 3b failed: Ollama stopped before it finished."]


async def test_a_stalled_download_is_a_failure(ollama, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "STALL_TIMEOUT", 0.2)
    ollama.pull_gate = asyncio.Event()  # the success line never comes
    ollama.pull_lines = [{"status": "downloading", "total": 10, "completed": 5}, {"status": "success"}]
    skill, ctx, notifier = make()
    await skill.run(ctx, ("pull", "llama3.2:3b"))
    await finished(skill)
    assert notifier.lines == ["The download of llama 3.2 3b failed: Ollama stopped sending anything for two minutes."]


async def test_close_cancels_a_running_download_and_says_nothing(ollama):  # noqa: F811
    ollama.pull_gate = asyncio.Event()
    skill, ctx, notifier = make()
    await skill.run(ctx, ("pull", "qwen2.5:7b"))
    await skill.close()
    assert skill._pull.cancelled() and notifier.lines == []
