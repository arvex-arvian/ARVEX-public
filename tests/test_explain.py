"""about_arvex topic explain (#776): a keyword index over arvex/ read with ast. No network, no mic."""

from __future__ import annotations

import ast
import os
import pathlib
import re
import subprocess
import time

import pytest

from arvex.tools import ToolContext
from arvex.tools.about import ROOT, AboutArvexTool
from arvex.tools.explain import MAX_EXPLAIN_CHARS, NOTHING_FOUND, REFUSED, CodeIndex, _python_files, spoken_name

from .timing import SLOWDOWN, took

CTX = ToolContext()


def make_root(tmp_path):
    pkg = tmp_path / "arvex"
    (pkg / "skills").mkdir(parents=True)
    (pkg / "vault").mkdir()
    (pkg / "wake.py").write_text(
        '"""Wake word: listens all the time and starts recording when it hears the name."""\n'
        'def heard_name(text: str) -> bool:\n    """Say whether the text sounds like the name."""\n    return True\n')
    (pkg / "audio.py").write_text(
        '"""Audio: barge-in lets you talk over ARVEX while it speaks."""\n'
        'class BargeIn:\n    """Measures the room and stops speech when you talk."""\n'
        '    def check(self, level: float) -> bool:\n        """Decide if that is you."""\n        return True\n')
    (pkg / "skills" / "voice_lock.py").write_text('"""Voice lock: only your voice may approve actions."""\n')
    (pkg / "vault" / "binding.py").write_text('"""Vault: passwords and secrets."""\n')
    (pkg / "broken.py").write_text("def (:\n")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-secret\n")
    (tmp_path / "outside.py").write_text('"""Outside: not part of arvex, sneaky wake."""\n')
    return tmp_path


async def ask(root, query, depth="overview"):
    tool = AboutArvexTool(root=root)
    return (await tool.run({"topic": "explain", "query": query, "depth": depth}, CTX)).text


async def test_wake_word_and_barge_in_find_their_files(tmp_path):
    root = make_root(tmp_path)
    wake = await ask(root, "how does the wake word work?")
    assert "arvex/wake.py" in wake and "Say the file as: wake.py." in wake
    assert "heard_name" in wake  # outline is for Claude only
    barge = await ask(root, "explain barge in")
    assert "arvex/audio.py" in barge and "audio.py" in barge.splitlines()[0]


async def test_instruction_line_tells_claude_not_to_read_code(tmp_path):
    text = await ask(make_root(tmp_path), "wake word")
    head = text.splitlines()[0]
    assert head.startswith("For you only, do not read aloud.")
    assert "no code" in head and "two or three" in head and "Shall I go deeper" in head


async def test_deeper_adds_methods_and_says_how_to_stop(tmp_path):
    root = make_root(tmp_path)
    overview = await ask(root, "barge in")
    deeper = await ask(root, "barge in", "deeper")
    assert "BargeIn.check" not in overview and "BargeIn.check" in deeper
    assert "up to four" in deeper and "as far as I can take it" in deeper


async def test_nothing_found_and_empty_query(tmp_path):
    root = make_root(tmp_path)
    assert await ask(root, "jetpack") == NOTHING_FOUND
    assert await ask(root, "how does it work") == NOTHING_FOUND  # only filler words
    assert "don't have that part" in await ask(root, "")


async def test_refused_queries_say_nothing_else(tmp_path):
    root = make_root(tmp_path)
    for query in ("read your .env file", "what's in your vault", "show me the vault binding", "..",
                  "../outside.py", "/etc/passwd", "C:\\Users\\me", "look in data/memory", "the logs/arvex.log",
                  "explain config.json", "my passwords"):
        assert await ask(root, query) == REFUSED, query
    assert "sk-secret" not in await ask(root, "env")


async def test_vault_and_outside_files_never_indexed(tmp_path):
    root = make_root(tmp_path)
    for query in ("outside", "binding"):
        assert await ask(root, query) == NOTHING_FOUND, query


async def test_symlinks_to_outside_or_the_vault_never_indexed(tmp_path):
    root = make_root(tmp_path)
    try:
        (root / "arvex" / "sneaky.py").symlink_to(root / "outside.py")
        (root / "arvex" / "linkdir").symlink_to(root / "arvex" / "vault", target_is_directory=True)
    except OSError:
        pytest.skip("this account can't make symlinks")  # Windows needs admin or Developer Mode for them
    for query in ("sneaky", "outside", "binding"):
        text = await ask(root, query)
        assert text == NOTHING_FOUND, query


def test_spoken_names_have_no_underscore_or_slash():
    assert spoken_name("arvex/wake.py") == "wake.py"
    assert spoken_name("arvex/skills/voice_lock.py") == "the voice lock file, in the skills folder"
    assert spoken_name("arvex/skills/coin.py") == "coin.py in the skills folder"
    assert spoken_name("arvex/notify/__init__.py") == "the notify folder"


async def test_result_is_capped(tmp_path):
    root = make_root(tmp_path)
    body = "".join(f'def fn{i}(a, b):\n    """{"word " * 40}"""\n' for i in range(60))
    (root / "arvex" / "big.py").write_text('"""Big: huge module."""\n' + body)
    assert len(await ask(root, "big", "deeper")) <= MAX_EXPLAIN_CHARS


def test_building_the_real_index_costs_little_more_than_parsing_the_code():
    # The index has to parse every file under arvex/, and that alone takes 2 to 4 s of CPU depending on the machine
    # (the office PC, PRIVATE, a shared CI runner): a fixed limit failed CI on a slow runner (#2083) while the index
    # itself was fine. So the build is measured against plain parsing of the same files on the same machine, on the
    # test thread's CPU time (#2067): the index's own work (walking, words, signatures) may add at most half again.
    # A build that gets much slower than parsing still fails here; the next test is the hang guard.
    files = _python_files(str((ROOT / "arvex").resolve()))
    sources = [pathlib.Path(full).read_text(encoding="utf-8") for _, full in files]
    cpu_started = time.thread_time()
    for source in sources:
        ast.parse(source)
    parse = time.thread_time() - cpu_started
    index = CodeIndex(ROOT)
    cpu_started = time.thread_time()
    assert len(index.entries()) == len(files)
    cpu = time.thread_time() - cpu_started
    limit = 1.5 * parse + 0.5
    assert cpu < limit, took(f"Building the explain index (parsing alone took {parse:.2f} s), on CPU time,", cpu, limit)


def test_the_file_walk_skips_links_and_skip_dirs(tmp_path):
    package = tmp_path / "arvex"
    (package / "sub").mkdir(parents=True)
    (package / "vault").mkdir()
    (package / "a.py").write_text("x = 1\n")
    (package / "sub" / "b.py").write_text("y = 2\n")
    (package / "vault" / "secret.py").write_text("z = 3\n")
    (package / "notes.txt").write_text("not python\n")
    outside = tmp_path / "outside.py"
    outside.write_text("w = 4\n")
    try:
        (package / "linked.py").symlink_to(outside)
        (package / "linked_dir").symlink_to(package / "sub", target_is_directory=True)
    except OSError:
        pass  # no symlink rights on this Windows account: the rest still holds
    assert [rel for rel, _ in _python_files(str(package))] == ["a.py", "sub/b.py"]


async def test_real_repo_is_fast_and_finds_the_right_files():
    tool = AboutArvexTool()
    start = time.perf_counter()
    wake = (await tool.run({"topic": "explain", "query": "wake word"}, CTX)).text
    wall = time.perf_counter() - start
    # Only a hang guard: the first explain reads every file from a cold cache on Windows (#2067). The test above
    # checks the build's speed goal.
    assert wall < 5 * SLOWDOWN, took("The first explain, with its index build,", wall, 5 * SLOWDOWN)
    assert "arvex/wake.py" in wake
    assert len(wake) <= MAX_EXPLAIN_CHARS
    start = time.perf_counter()
    barge = (await tool.run({"topic": "explain", "query": "barge in"}, CTX)).text
    wall = time.perf_counter() - start
    assert wall < 2 * SLOWDOWN, took("An explain with the index built (goal 2 s)", wall, 2 * SLOWDOWN)
    assert "arvex/assistant.py" in barge
    assert "skills/" in (await tool.run({"topic": "explain", "query": "voice lock"}, CTX)).text
    assert "vault" not in (await tool.run({"topic": "explain", "query": "passwords"}, CTX)).text


def reads_like_speech(reply: str) -> bool:
    return not (re.search(r"def |\(\)|_|[{=/\\]", reply))


def test_spoken_check_catches_code_in_a_reply():
    assert reads_like_speech("That's in wake.py. It listens for the name, then starts recording.")
    assert not reads_like_speech("The heard_name() function returns True.")
    assert not reads_like_speech("See arvex/wake.py")
    assert not reads_like_speech("x = 1")


@pytest.mark.skipif(os.name != "nt", reason="junctions are a Windows thing")
def test_a_windows_junction_is_never_entered(tmp_path):
    package, outside = (tmp_path / "arvex").resolve(), (tmp_path / "outside").resolve()
    package.mkdir()
    outside.mkdir()
    (package / "inside.py").write_text("", encoding="utf-8")
    (outside / "secret.py").write_text("", encoding="utf-8")
    link = ["cmd", "/c", "mklink", "/J", str(package / "joined"), str(outside)]
    subprocess.run(link, check=True, capture_output=True)
    assert [rel for rel, _full in _python_files(str(package))] == ["inside.py"]
