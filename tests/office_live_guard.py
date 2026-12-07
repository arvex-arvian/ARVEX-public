"""No test writes the live office files under C:\\gitea or sends a push to ntfy (#1572, after #1595).

A test of `delivery_lead.main()` once ran every guard for real on the office PC: it wrote the live heartbeat and
health page, so a dead Delivery Lead looked alive and the page showed made-up green rows. `install` patches the write
and push entry points the office scripts use (open, Path.open/write_text/write_bytes, os.replace/rename, urlopen,
subprocess with notify.py). A hit is recorded and raised; the conftest fixture fails the test at teardown, because
`delivery_lead.main()` catches a guard's exception on purpose. A test that patches one of these itself owns that call.
"""
from __future__ import annotations

import asyncio
import builtins
import os
import pathlib
import shlex
import subprocess
import tempfile
import urllib.parse
import urllib.request

LIVE = "c:\\gitea"
SHELLS = ("cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe")
# Never the checkout or the temp folder, even if one of them sits under C:\gitea on a runner.
SAFE = tuple(str(p).replace("/", "\\").lower().rstrip("\\") + "\\"
             for p in (pathlib.Path(__file__).resolve().parents[1], tempfile.gettempdir()))


class LiveOfficeTouched(AssertionError):
    """Not an OSError, so the scripts' own `except OSError` can't swallow it."""


def _norm(path) -> str | None:
    try:
        text = os.fsdecode(os.fspath(path))
    except TypeError:
        return None  # a file descriptor
    return text.replace("/", "\\").lower()


def is_live(path) -> bool:
    text = _norm(path)
    return bool(text) and text.startswith(LIVE) and not text.startswith(SAFE)


def _writes(mode) -> bool:
    return any(c in str(mode) for c in "wax+")


def _ntfy(url) -> bool:
    url = url.full_url if isinstance(url, urllib.request.Request) else str(url)
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host == "ntfy.sh" or host.endswith(".ntfy.sh")


def _notify(args) -> bool:
    parts = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args or [])
    return any((_norm(a) or "").rstrip("\" ").endswith("notify.py") for a in parts)


def _words(args) -> list[str]:
    """The command as lowercase words. A command given as one string (`shell=True`) is split, and a `cmd /c`,
    `powershell -Command` or `pwsh -c` wrapper is dropped, so the command inside is what gets checked."""
    parts = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args or [])
    words = [os.fsdecode(a) if isinstance(a, (str, bytes, os.PathLike)) else "" for a in parts]
    if len(words) == 1:
        try:
            words = shlex.split(words[0], posix=False)
        except ValueError:
            words = words[0].split()
    words = [w.lower().strip("\"' ") for w in words]
    if words and words[0].replace("/", "\\").rsplit("\\", 1)[-1] in SHELLS:
        at = 1
        while at < len(words) and words[at].startswith(("/", "-")):  # cmd's /c, powershell's -NoProfile -Command
            at += 1
        if at < len(words):
            return _words(" ".join(words[at:]))
    return words


def _system(args) -> str | None:
    """#2162: a command that restarts or stops this PC's Docker, WSL or office runners, else None. On 27 Nov a test of
    the Docker guard ran the real `docker desktop restart` on PRIVATE: Docker went down for a minute, the runner's jobs
    failed fast and the health page went red (runner:broken:PRIVATE)."""
    words = _words(args)
    line = " ".join(words)
    name = words[0].replace("/", "\\").rsplit("\\", 1)[-1] if words else ""
    if name in ("docker", "docker.exe") and len(words) > 1 and words[1] == "desktop":
        return "docker desktop " + " ".join(words[2:3])
    if "docker desktop.exe" in line or (name in ("wsl", "wsl.exe") and "--shutdown" in words):
        return line[:80]
    if name in ("schtasks", "schtasks.exe") and "arvex runner" in line and any(
            w in words for w in ("/end", "/run", "/change", "/disable", "/enable")):
        return "schtasks on an office runner task"
    return None


def install(monkeypatch, hits: list[str]) -> None:
    def trip(what: str) -> None:
        hits.append(what)
        raise LiveOfficeTouched(f"a test touched the live office: {what}")

    real_open, real_path_open = builtins.open, pathlib.Path.open
    real_text, real_bytes = pathlib.Path.write_text, pathlib.Path.write_bytes
    real_replace, real_rename, real_urlopen = os.replace, os.rename, urllib.request.urlopen

    def guarded_open(file, mode="r", *a, **k):
        if _writes(mode) and is_live(file):
            trip(f"open({file!s}, {mode!r})")
        return real_open(file, mode, *a, **k)

    def path_open(self, mode="r", *a, **k):
        if _writes(mode) and is_live(self):
            trip(f"Path.open({self!s}, {mode!r})")
        return real_path_open(self, mode, *a, **k)

    def write_text(self, *a, **k):
        if is_live(self):
            trip(f"write_text({self!s})")
        return real_text(self, *a, **k)

    def write_bytes(self, *a, **k):
        if is_live(self):
            trip(f"write_bytes({self!s})")
        return real_bytes(self, *a, **k)

    def moved(real, name):
        def move(src, dst, *a, **k):
            if is_live(src) or is_live(dst):
                trip(f"os.{name}({src!s}, {dst!s})")
            return real(src, dst, *a, **k)
        return move

    def urlopen(url, *a, **k):
        if _ntfy(url):
            trip("a push to ntfy.sh")
        return real_urlopen(url, *a, **k)

    class GuardedPopen(subprocess.Popen):  # subprocess.run goes through Popen too
        def __init__(self, args, *a, **k):
            if _notify(args):
                trip("notify.py was run")
            if (what := _system(args)) is not None:
                trip(f"a real system command was run: {what}")
            super().__init__(args, *a, **k)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(pathlib.Path, "open", path_open)
    monkeypatch.setattr(pathlib.Path, "write_text", write_text)
    monkeypatch.setattr(pathlib.Path, "write_bytes", write_bytes)
    monkeypatch.setattr(os, "replace", moved(real_replace, "replace"))
    monkeypatch.setattr(os, "rename", moved(real_rename, "rename"))
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    def checked(real):  # #2162: asyncio on Windows starts its own Popen subclass, which GuardedPopen never sees
        async def start(program, *args, **k):
            command = program if real is real_shell else [program, *args]
            if (what := _system(command)) is not None:
                trip(f"a real system command was run: {what}")
            return await real(program, *args, **k)
        return start

    real_exec, real_shell = asyncio.create_subprocess_exec, asyncio.create_subprocess_shell
    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)
    for module in (asyncio, asyncio.subprocess):
        monkeypatch.setattr(module, "create_subprocess_exec", checked(real_exec))
        monkeypatch.setattr(module, "create_subprocess_shell", checked(real_shell))
