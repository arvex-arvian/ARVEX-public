"""Check the whole voice path with no internet (#36, was GitHub #176).

    python -m arvex.offline_check

With every connection off the PC blocked for the run (only 127.0.0.1, localhost and ::1 are let through, for a
local brain), ARVEX goes round its own voice loop without a mic or speakers:

1. voice: Kokoro speaks a test command ("ARVEX, what time is it") into memory,
2. hearing: Whisper turns that audio back into words, from the model files on this PC only,
3. wake word: the words must start with ARVEX and leave the command,
4. brain: the local backup brain answers the command (skipped, with a reason, when none is set up on this PC).

Each step says pass or fail, how long it took and what to do. Nothing is played, recorded or sent anywhere; it is
the check to run before trusting ARVEX on a trip or with the router down. The steps take their parts as arguments,
so tests run them with fakes.
"""

from __future__ import annotations

import asyncio
import io
import os
import socket
import sys
import time
import wave
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from . import offline_check_result

LOCAL = ("127.0.0.1", "::1", "localhost")
SENTENCE = "ARVEX, what time is it"
COMMAND_WORDS = {"what", "time", "is", "it"}
STEP_TIMEOUT = 180.0  # seconds per step: the real run took about 25 s in all; a hung load must not hang the check


class NetworkBlocked(OSError):
    """A connection off this PC during the check: the step that tried it is not offline."""


@contextmanager
def no_internet() -> Iterator[None]:
    """Every socket connection to an address off this PC raises NetworkBlocked while this is open."""
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def check(address) -> None:
        host = address[0] if isinstance(address, tuple) and address else address
        if isinstance(host, str) and host not in LOCAL and not host.startswith("127."):
            raise NetworkBlocked(f"blocked a connection to {host} (the check runs with no internet)")

    def connect(self, address):
        check(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(address)
        return real_connect_ex(self, address)

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex = real_connect, real_connect_ex


@dataclass
class Step:
    name: str
    ok: bool | None  # None: skipped
    seconds: float
    detail: str
    timed_out: bool = False

    def line(self) -> str:
        word = {True: "PASS", False: "FAIL", None: "SKIP"}[self.ok]
        return f"{word}  {self.name:<10} {self.seconds:5.1f} s  {self.detail}"


def wav_to_float(data: bytes) -> np.ndarray:
    """16-bit mono WAV bytes to float samples at 16 kHz, as Whisper wants them (resampled if needed)."""
    with wave.open(io.BytesIO(data)) as w:
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if rate != 16000 and audio.size:
        positions = np.linspace(0, audio.size - 1, int(audio.size * 16000 / rate))
        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)
    return audio


async def _timed(name: str, work: Callable[[], Awaitable[tuple[bool | None, str]]],
                 timeout: float = STEP_TIMEOUT) -> Step:
    started, timed_out = time.perf_counter(), False
    try:
        ok, detail = await asyncio.wait_for(work(), timeout)
    except asyncio.TimeoutError:
        ok, detail, timed_out = False, f"no answer in {timeout:g} s (stuck loading or running)", True
    except NetworkBlocked as exc:
        ok, detail = False, f"tried the internet: {exc}"
    except Exception as exc:  # noqa: BLE001 - one broken step is a FAIL line, never a crash
        ok, detail = False, f"{type(exc).__name__}: {exc}"[:200]
    return Step(name, ok, time.perf_counter() - started, detail, timed_out)


async def run_checks(speak, transcribe, wake, backup, heard_with=None, timeout: float = STEP_TIMEOUT) -> list[Step]:
    """The four steps, in order; a step whose input failed is skipped. `speak(text) -> wav bytes`,
    `transcribe(float32 audio) -> text`, `wake(text) -> WakeMatch`, `backup` a provider or None, and
    `heard_with() -> (model in use, model asked for)`: hearing fails when Whisper fell back to another model (#2196),
    since the check would then pass on a model ARVEX won't really use."""
    steps: list[Step] = []
    found: dict = {}

    async def voice():
        found["wav"] = await speak(SENTENCE)
        return True, f"Kokoro spoke {len(found['wav']) // 1024} KB of audio"

    async def hearing():
        found["text"] = (await transcribe(wav_to_float(found["wav"]))).strip()
        used, wanted = heard_with() if heard_with is not None else ("", "")
        if wanted and used != wanted:
            found.pop("text")
            return False, f"Whisper {wanted} isn't on this PC: it fell back to {used}. Download {wanted} while online"
        model = f" with Whisper {used}" if used else ""
        return bool(found["text"]), f'heard "{found["text"]}"{model}' if found["text"] else "heard nothing"

    async def wake_word():
        match = wake(found["text"])
        words = set(match.command.lower().replace("?", "").replace(",", "").split())
        ok = match.detected and len(words & COMMAND_WORDS) >= 3
        if ok:
            found["command"] = match.command
        return ok, f'woke on "{match.heard}", command "{match.command}"' if match.detected else "no wake word heard"

    async def brain():
        if backup is None or getattr(backup, "kind", "") != "local":
            return None, "no local brain on this PC (docs/LOCAL_BRAIN.md); built-in commands still work offline"
        reply = await backup.complete("Answer in one short sentence.", [{"role": "user", "content": found["command"]}],
                                      max_tokens=40)
        return bool(reply.strip()), f'answered "{reply.strip()[:80]}"'

    with no_internet():
        for name, work, needs in (("voice", voice, None), ("hearing", hearing, "wav"),
                                  ("wake word", wake_word, "text"), ("brain", brain, "command")):
            if needs and needs not in found:
                steps.append(Step(name, None, 0.0, "skipped: the step before it failed"))
                continue
            steps.append(await _timed(name, work, timeout))
    return steps


def verdict(steps: list[Step]) -> str:
    if all(s.ok for s in steps[:3]):
        if steps[3].ok:
            return "The voice path works with no internet."
        if steps[3].ok is False:  # set up, but it didn't answer (#2196): not the same as having none
            return ("Hearing, the wake word and the voice work with no internet; the local brain didn't answer: see "
                    "the brain line.")
        return "Hearing, the wake word and the voice work with no internet; the brain needs a local model."
    return "The voice path does NOT work offline yet: fix the FAIL lines above."


async def _real_parts(heard_with: bool = False):
    """speak, transcribe, wake, backup; with `heard_with`, also the `heard_with()` that run_checks takes. The bench
    (scripts/offline_bench.py) unpacks the four parts, so the fifth is only there when asked for."""
    from .config import Settings
    from .providers.openai_compat import backup_from_env
    from .stt import WhisperTranscriber
    from .tts import KokoroSynthesizer
    from .wake import WakeWordMatcher

    settings = Settings.from_env()
    # This runs outside the step time limits: the constructors must not load a model (the steps do that).
    voice = KokoroSynthesizer(settings.local_voice_dir)
    # Loaded inside the check, so a download is caught; no background retry, and a fallback model fails the step.
    hearing = WhisperTranscriber(settings.whisper_model, retry=False)
    parts = (voice.synthesize, hearing.transcribe, WakeWordMatcher().match, backup_from_env())
    return (*parts, lambda: (hearing.model_name, hearing.wanted_model)) if heard_with else parts


async def main() -> int:
    steps = await run_checks(*await _real_parts(heard_with=True), timeout=STEP_TIMEOUT)
    for step in steps:
        print(step.line())
    print(verdict(steps))
    offline_check_result.record(steps, verdict(steps))  # for "did the offline check pass?": no words heard or said
    code =0 if all(s.ok for s in steps[:3]) else 1
    if any(s.timed_out for s in steps):
        # A hung Kokoro or Whisper load keeps running in its worker thread, and asyncio.run would wait for it with no
        # limit before returning, so leave now (as offline_bench does).
        sys.stdout.flush()
        os._exit(code)
    return code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
