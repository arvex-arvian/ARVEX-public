"""Test doubles: no microphone, speakers, network or API key needed."""

from __future__ import annotations

import asyncio
import struct
from types import SimpleNamespace

import numpy as np


class FakeStream:
    def __init__(self, chunks, stop_reason="end_turn", error=None, content=None):
        self.content = content or []
        self.chunks = chunks
        self.stop_reason = stop_reason
        self.error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def text_stream(self):
        async def gen():
            for chunk in self.chunks:
                await asyncio.sleep(0)
                yield chunk
            if self.error is not None:
                raise self.error
        return gen()

    def __aiter__(self):
        """The raw events, as the SDK's stream gives them: a text delta per chunk, then a block per tool call."""
        async def gen():
            for chunk in self.chunks:
                await asyncio.sleep(0)
                yield SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text=chunk))
            for block in self.content:
                yield SimpleNamespace(type="content_block_start", content_block=block)
            if self.error is not None:
                raise self.error
        return gen()

    async def get_final_message(self):
        return SimpleNamespace(stop_reason=self.stop_reason, stop_details=None, content=self.content)


class FakeClient:
    """Mimics AsyncAnthropic().beta.messages.stream(...)."""

    def __init__(self, replies=(), notes=()):
        self.replies = list(replies)
        self.requests = []
        self.notes = list(notes)  # answers to the one-shot summary call; an Exception is raised instead
        self.note_requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream, create=self._create))

    async def _create(self, **params):
        self.note_requests.append(params)
        note = self.notes.pop(0)
        if isinstance(note, Exception):
            raise note
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=note)])

    def _stream(self, **params):
        self.requests.append(params)
        reply = self.replies.pop(0)
        if isinstance(reply, FakeStream):
            return reply
        return FakeStream(reply)


def tool_use(id, name, **input):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def tool_round(*blocks, text=()):
    """A scripted Claude round that asks for tools."""
    return FakeStream(list(text), stop_reason="tool_use", content=list(blocks))


class FakeBrain:
    def __init__(self, reply="Certainly. Here you are.", error=None, delay=0.0):
        self.reply_text = reply
        self.error = error
        self.delay = delay
        self.prompts = []
        self.resets = 0

    def reset(self):
        self.resets += 1

    async def reply(self, text):
        self.prompts.append(text)
        if self.error:
            raise self.error
        for word in self.reply_text.split(" "):
            await asyncio.sleep(self.delay)
            yield word + " "


class FakeSynth:
    def __init__(self, fail=False, fail_times=0):
        self.texts = []
        self.fail = fail
        self.fail_times = fail_times  # fail only the first N requests, like a flaky connection

    async def synthesize(self, text):
        self.texts.append(text)
        if self.fail or len(self.texts) <= self.fail_times:
            raise OSError("[WinError 64] The specified network name is no longer available")
        return b"\xff\xf3" + b"x" * 600


class FakeTranscriber:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    async def transcribe(self, audio, hint=""):
        self.calls.append((len(audio), hint))
        return self.results.pop(0) if self.results else ""


class FakeMic:
    """Feeds scripted frames; loud frames simulate speech."""

    def __init__(self):
        self.queue: asyncio.Queue = asyncio.Queue()
        self.muted = False

    def drain(self):
        while not self.queue.empty():
            self.queue.get_nowait()

    async def read(self):
        return await self.queue.get()

    def say(self, seconds=0.6, silence_after=1.0):
        frames = int(seconds / 0.03)
        for k in range(frames):
            t = np.arange(480) / 16000 + k * 0.03
            self.queue.put_nowait((0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32))
        self.silence(silence_after)

    def tone(self, seconds, amplitude, syllables=False):
        """A steady (or syllable-like wobbling) tone, for ARVEX's own voice echoing from the speakers."""
        for k in range(int(seconds / 0.03)):
            t = np.arange(480) / 16000 + k * 0.03
            level = amplitude * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * k * 0.03)) if syllables else amplitude
            self.queue.put_nowait((level * np.sin(2 * np.pi * 180 * t)).astype(np.float32))

    def silence(self, seconds):
        for _ in range(int(seconds / 0.03)):
            self.queue.put_nowait(np.zeros(480, dtype=np.float32))


class RecordingHub:
    """A UIHub with a fake browser that 'plays' audio instantly."""

    def __new__(cls):
        from arvex.hub import UIHub

        class _Hub(UIHub):
            def __init__(self):
                super().__init__()
                self.sent = []
                self.clients.add(object())  # pretend a browser is connected
                self.hold = False  # True: clips keep "playing" until stop_audio, so ARVEX can be talked over

            async def broadcast(self, message):
                self.sent.append(message)
                if message["type"] == "speak" and not self.hold:
                    asyncio.get_running_loop().call_soon(
                        lambda: asyncio.ensure_future(self.handle_message({"type": "played", "id": message["id"]}))
                    )

            def states(self):
                return [m["state"] for m in self.sent if m["type"] == "state"]

            def of_type(self, kind):
                return [m for m in self.sent if m["type"] == kind]

        return _Hub()


def _box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def mp4_bytes(size=1000, width=1080, height=1920, bitrate=2_000_000, seconds=30, fill=b"\x00"):
    """A tiny MP4 with one video track of `width` x `height` at `bitrate` bit/s, padded to exactly `size` bytes
    with `fill`: enough for `youtube.render.probe`, which reads only the boxes. Not a playable video."""
    tkhd = b"\0" * 76 + struct.pack(">II", width << 16, height << 16)
    mdhd = b"\0" * 12 + struct.pack(">II", 1000, seconds * 1000) + b"\0" * 4
    hdlr = b"\0" * 8 + b"vide" + b"\0" * 13
    stsz = b"\0" * 4 + struct.pack(">II", bitrate * seconds // 8, 1)
    mdia = _box(b"mdhd", mdhd) + _box(b"hdlr", hdlr) + _box(b"minf", _box(b"stbl", _box(b"stsz", stsz)))
    head = _box(b"ftyp", b"isom\0\0\2\0isom") + _box(b"moov", _box(b"trak", _box(b"tkhd", tkhd) + _box(b"mdia", mdia)))
    pad = size - len(head) - 8
    assert pad >= 0, "too small for the boxes"
    return head + _box(b"mdat", fill[:1] * pad)
