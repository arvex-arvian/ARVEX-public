# Audio frame sizes: the sample rate and the 30 ms frame every audio module works in.
# Part of arvex/audio.py (#1728).

from __future__ import annotations

SAMPLE_RATE = 16_000
DECODE_TIMEOUT = 20.0  # seconds ffmpeg gets to decode one recording
FRAME_SAMPLES = 480  # 30 ms at 16 kHz
FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
