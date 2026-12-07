"""Recording what the PC plays, in a process of its own (#676). Moved out of `echo.py` (#1730)."""

from __future__ import annotations

import multiprocessing
import queue
import threading
import time

import numpy as np

CHECK_SECONDS = 0.2  # how often the capture process checks it should stop


def _pick_loopback(audio, device: str | None) -> dict:
    """The default output's loopback, or the one named by number or (part of) its name."""
    if not device:
        return audio.get_default_wasapi_loopback()
    loopbacks = list(audio.get_loopback_device_info_generator())
    wanted = device.strip()
    if wanted.isdigit() and int(wanted) < len(loopbacks):
        return loopbacks[int(wanted)]
    for info in loopbacks:
        if wanted.lower() in info["name"].lower():
            return info
    raise RuntimeError(f"no output device matches {device!r}")


def capture_pc_sound(device: str | None, out, stop) -> None:
    """Runs in its own process: records what the PC plays and sends (time, 16 kHz samples) blocks to `out`.

    Recording the PC's sound is native code: soundcard's WASAPI loopback corrupted the heap on Dilshan's
    PC (#676, #714), so it's PyAudioWPatch here, and in a process of its own a crash only loses echo
    cancelling. Callback mode, because Windows delivers nothing while nothing plays and a blocking read
    would never return; the gaps become silence in the ReferenceBuffer. `time.monotonic` is the same
    clock in every process on Windows, so the blocks line up with the mic's.
    """
    try:
        import pyaudiowpatch as pyaudio

        from .notes.sources import BLOCK_SECONDS, to_mono_16k

        audio = pyaudio.PyAudio()
        try:
            info = _pick_loopback(audio, device)
            rate = int(info["defaultSampleRate"])
            channels = int(info["maxInputChannels"])
            stuck = threading.Event()

            def on_block(data, frames, time_info, status):  # PortAudio's thread
                now = time.monotonic()
                try:
                    samples = np.frombuffer(data, dtype=np.float32).reshape(-1, channels)
                    out.put_nowait(("sound", now, to_mono_16k(samples, rate)))
                    return None, pyaudio.paContinue
                except queue.Full:  # nobody is reading any more; the parent sees the process end
                    pass
                except Exception as exc:  # PortAudio would swallow it and the reference would go quiet
                    try:
                        out.put_nowait(("error", f"{type(exc).__name__}: {exc}"))
                    except queue.Full:
                        pass
                stuck.set()
                return None, pyaudio.paComplete

            stream = audio.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                                input_device_index=info["index"], frames_per_buffer=int(rate * BLOCK_SECONDS),
                                stream_callback=on_block, start=False)
            try:
                out.put(("ready", info["name"]))  # before the first block, which `start()` would take for an error
                stream.start_stream()
                parent = multiprocessing.parent_process()
                # Stop if ARVEX itself is gone (killed or crashed), so the loopback is never held for nothing.
                while not stop.wait(CHECK_SECONDS) and not stuck.is_set():
                    if parent is not None and not parent.is_alive():
                        break
            finally:
                stream.stop_stream()
                stream.close()
        finally:
            audio.terminate()
    except Exception as exc:
        out.put(("error", f"{type(exc).__name__}: {exc}"))
