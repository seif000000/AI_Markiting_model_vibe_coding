"""Edge-TTS synthesizer — free, high-quality neural voices (Arabic dialects + more).

edge-tts is imported lazily so importing this module never requires the package.

Besides the audio, edge-tts streams **WordBoundary** events — the exact spoken
words with precise timing. We capture them into `last_timings` so captions use
the REAL script text (not a Whisper guess, which is poor for Arabic). The video
service prefers these when present and only falls back to Whisper otherwise.
"""
from __future__ import annotations

from typing import List

from app.core.errors import ConfigurationError, ProviderError
from app.domain.ports.media import WordTiming


class EdgeTTSSynthesizer:
    name = "edge_tts"

    def __init__(self) -> None:
        # Populated on each synthesize() call — exact word-level caption timing.
        self.last_timings: List[WordTiming] = []

    async def synthesize(self, text: str, out_path: str, voice_id: str = "ar-EG-ShakirNeural") -> None:
        try:
            import edge_tts  # lazy
        except ImportError as exc:
            raise ConfigurationError("edge-tts is not installed. Run: pip install edge-tts") from exc

        self.last_timings = []
        try:
            communicate = edge_tts.Communicate(text, voice_id)
            with open(out_path, "wb") as audio_file:
                async for chunk in communicate.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        audio_file.write(chunk["data"])
                    elif ctype in ("WordBoundary", "SentenceBoundary"):
                        # offset/duration are in 100-nanosecond ticks. Arabic voices
                        # emit only SentenceBoundary, so split the sentence into words
                        # and spread its duration by word length (English voices give
                        # real WordBoundary events, which pass straight through).
                        start = chunk["offset"] / 1e7
                        dur = chunk["duration"] / 1e7
                        self.last_timings.extend(_split_words(str(chunk["text"]), start, dur))
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Edge-TTS synthesis failed: {exc}") from exc


def _split_words(text: str, start: float, duration: float) -> List[WordTiming]:
    """Distribute a span's duration across its words, proportional to word length."""
    words = [w for w in text.split() if w]
    if not words:
        return []
    total = sum(len(w) for w in words) or 1
    out: List[WordTiming] = []
    t = start
    for w in words:
        d = duration * (len(w) / total)
        out.append(WordTiming(word=w, start=round(t, 3), end=round(t + d, 3)))
        t += d
    return out
