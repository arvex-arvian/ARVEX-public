"""Fakes and builders for the long-video tests (#1114): no Claude, no Edge voice, no browser, no ffmpeg."""

from __future__ import annotations

import io
import json
import shutil
import struct
import wave
from pathlib import Path

import numpy as np

from arvex.youtube.ffmpeg import FfmpegError

TOOLS = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India", "Juliet"]


def say_of(words: int, seed: str = "calm") -> str:
    """`words` plain words, ending in a full stop."""
    return " ".join([seed] * (words - 1) + ["done."])


def make_script(tools: int = 10, topic: str = "10 free AI tools", words_per_tool: int = 85,
                title: str = "10 free AI tools that save you hours") -> dict:
    """A valid long script: a title chapter, `tools` tool chapters, an outro."""
    chapters = [{"kind": "title", "title": "10 free AI tools", "say": say_of(60, "intro"), "facts": [],
                 "data": {"title": "10 free AI tools", "kicker": "NO SPONSORS · ALL FREE"}}]
    for n, name in enumerate(TOOLS[:tools], 1):
        chapters.append({"kind": "tool", "title": name, "say": say_of(words_per_tool, name.lower()),
                         "facts": [{"claim": f"{name} has a free plan", "url": f"https://{name.lower()}.example.com/pricing"}],
                         "data": {"name": name, "what": f"{name} does one useful job", "free_plan": "Free for one user",
                                  "site": f"{name.lower()}.example.com", "n": n}})
    chapters.append({"kind": "outro", "title": "Wrap-up", "say": say_of(50, "outro"), "facts": [],
                     "data": {"line": "Which one are you trying first?", "recap": TOOLS[:tools]}})
    return {"version": 1, "channel": "nova", "topic": topic, "title": title, "speakers": ["Nova"],
            "tools": TOOLS[:tools], "chapters": chapters}


def reply_of(script: dict) -> str:
    """The script as the model would send it (flat chapter fields)."""
    chapters = []
    for c in script["chapters"]:
        flat = {"kind": c["kind"], "title": c["title"], "say": c["say"], "facts": c["facts"]}
        flat.update({k: v for k, v in c["data"].items() if k != "n"})
        chapters.append(flat)
    return json.dumps({"title": script["title"], "chapters": chapters})


def wav_bytes(seconds: float, rate: int = 8000, loud: float = 0.5) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    pcm = (np.sin(2 * np.pi * 220 * t) * loud * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())
    return buf.getvalue()


class FakeEdge:
    """Speaks every text as `seconds` of tone (a number, or one per call). No word boundaries: words are estimated."""

    def __init__(self, seconds: float | list[float] = 2.0, fail_on: int | None = None) -> None:
        self.seconds = seconds
        self.fail_on = fail_on
        self.texts: list[str] = []

    async def synthesize(self, text: str) -> bytes:
        n = len(self.texts)
        self.texts.append(text)
        if self.fail_on == n:
            raise RuntimeError("the voice service is down")
        seconds = self.seconds[n] if isinstance(self.seconds, list) else self.seconds
        return wav_bytes(seconds)


def mp4_bytes(seconds: float, size: int = 2000) -> bytes:
    """A tiny file that looks like an MP4 to `longedit.mp4_seconds`: ftyp, moov with an mvhd, then padding."""
    mvhd_body = struct.pack(">B3xIIII", 0, 0, 0, 1000, round(seconds * 1000)) + b"\0" * 80
    mvhd = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    ftyp = struct.pack(">I4s", 16, b"ftyp") + b"isom\0\0\0\0"
    mdat = struct.pack(">I4s", 8 + size, b"mdat") + b"\0" * size
    return ftyp + moov + mdat


class FakeRunner:
    """A fake ffmpeg: copies for loudnorm, writes an MP4 of `mp4_seconds` (or the `-t` value) for the final
    video, a few bytes for anything else. `fail_on` makes a call whose arguments contain that word fail."""

    def __init__(self, mp4_seconds: float | None = None, fail_on: str | None = None, size: int = 2000) -> None:
        self.mp4_seconds, self.fail_on, self.size = mp4_seconds, fail_on, size
        self.calls: list[list[str]] = []

    async def __call__(self, args: list[str], timeout: float, *_: object) -> None:
        self.calls.append(list(args))
        if self.fail_on and self.fail_on in args:
            raise FfmpegError("ffmpeg failed (exit code 1)")
        out = Path(args[-1])
        if "-af" in args:
            shutil.copyfile(args[args.index("-i") + 1], out)
        elif "-filter_complex" in args:
            seconds = self.mp4_seconds if self.mp4_seconds is not None else float(args[args.index("-t") + 1])
            out.write_bytes(mp4_bytes(seconds, self.size))
        else:
            out.write_bytes(b"clip")


class FakeRenderer:
    """Records what it was asked to draw and writes a stand-in clip."""

    def __init__(self, fail_on: int | None = None) -> None:
        self.calls: list[dict] = []
        self.fail_on = fail_on

    async def render(self, kind: str, data: dict, windows: list[tuple[int, int]], seconds: float, out: Path) -> None:
        from arvex.youtube.scenes import SceneError

        if self.fail_on == len(self.calls):
            self.calls.append({"kind": kind})
            raise SceneError("the browser couldn't draw a scene")
        self.calls.append({"kind": kind, "data": data, "windows": windows, "seconds": seconds, "out": out})
        out.write_bytes(b"scene")
