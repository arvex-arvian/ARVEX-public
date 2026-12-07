"""Microsoft Edge's free neural voices (default: Ryan, British male). Moved out of `tts.py` (#1730)."""

from __future__ import annotations


class EdgeSynthesizer:
    def __init__(self, voice: str = "en-GB-RyanNeural", rate: str = "+0%", pitch: str = "+0Hz") -> None:
        self.voice = voice
        self.rate = rate
        self.pitch = pitch

    async def synthesize(self, text: str) -> bytes:
        """Return MP3 audio for `text`."""
        import edge_tts

        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, pitch=self.pitch)
        chunks: list[bytes] = []
        async for message in communicate.stream():
            if message["type"] == "audio":
                chunks.append(message["data"])
        audio = b"".join(chunks)
        if not audio:
            raise RuntimeError(f"Edge TTS returned no audio for voice {self.voice}")
        return audio

    async def synthesize_with_words(self, text: str) -> tuple[bytes, list[tuple[str, float, float]]]:
        """MP3 audio for `text` and each spoken word as (word, start, end) in seconds (for Short captions).
        The live voice keeps using `synthesize`."""
        import edge_tts

        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, pitch=self.pitch,
                                           boundary="WordBoundary")
        chunks: list[bytes] = []
        words: list[tuple[str, float, float]] = []
        async for message in communicate.stream():
            if message["type"] == "audio":
                chunks.append(message["data"])
            elif message["type"] == "WordBoundary":
                start = message["offset"] / 1e7  # 100 ns ticks
                words.append((message["text"], start, start + message["duration"] / 1e7))
        audio = b"".join(chunks)
        if not audio:
            raise RuntimeError(f"Edge TTS returned no audio for voice {self.voice}")
        return audio, words
