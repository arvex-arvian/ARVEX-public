"""Fakes for the raw-clips edit tests (#2083): an ffmpeg `Runner` and a Whisper `WordTimer`. No ffmpeg, no model."""

import os
import time
from pathlib import Path

import numpy as np

from arvex.youtube.ffmpeg import FfmpegError
from arvex.youtube.voiceover_audio import TIMER_RATE, _wav_bytes


class FakeRunner:
    """Decodes write a silent 16 kHz WAV of the clip's length; every other call writes its temp outputs. A clip named
    in `broken` fails to decode; `fail_render` makes the cut-and-fit call fail and `fail_captions` the caption burn.
    `graphs` keeps each render's filter graph, read from its file."""

    def __init__(self, lengths, broken=(), fail_render=False, fail_captions=False):
        self.lengths = lengths
        self.broken = set(broken)
        self.fail_render = fail_render
        self.fail_captions = fail_captions
        self.calls = []
        self.graphs = []

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if "0:a:0" in args:
            name = Path(args[1]).name
            if name in self.broken:
                raise FfmpegError("ffmpeg failed")
            Path(args[-1]).write_bytes(_wav_bytes(np.zeros(int(self.lengths[name] * TIMER_RATE)), TIMER_RATE))
            return
        if "-/filter_complex" in args:
            self.graphs.append(Path(args[args.index("-/filter_complex") + 1]).read_text(encoding="utf-8"))
        if self.fail_render and args in self.renders():
            raise FfmpegError("ffmpeg failed")
        if self.fail_captions and any(",ass='" in a for a in args):
            raise FfmpegError("ffmpeg failed")
        for arg in args:
            if arg.endswith((".tmp.mp4", ".tmp.wav")):
                Path(arg).write_bytes(b"media")

    def renders(self):
        """The cut-and-fit calls (not the decodes, not `make_short`'s caption call)."""
        return [a for a in self.calls if any(x.endswith(".raw.tmp.mp4") for x in a)]


class FakeTimer:
    """Hands back one clip's (word, start, end) list per call, in order. An Exception item is raised."""

    def __init__(self, *clips):
        self.clips = list(clips)
        self.calls = 0

    async def word_times(self, audio):
        self.calls += 1
        item = self.clips.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def said(*words, start=0.0, step=0.5):
    """(word, start, end) tuples 0.5 s apart, 0.4 s long; a number is extra silence."""
    out, t = [], start
    for w in words:
        if isinstance(w, (int, float)):
            t += w
            continue
        out.append((w, round(t, 3), round(t + step - 0.1, 3)))
        t += step
    return out


def sentence(n, per=8):
    return [f"word{n}x{j}" + ("." if j == per - 1 else "") for j in range(per)]


def put_clips(inbox: Path, names, age=600.0):
    """Clips in the inbox, oldest first in the order given, changed `age` seconds ago and later."""
    inbox.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, name in enumerate(names):
        path = inbox / name
        path.write_bytes(b"raw take " + name.encode())
        t = time.time() - age + i
        os.utime(path, (t, t))
        paths.append(path)
    return paths
