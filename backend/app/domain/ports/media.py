"""Media ports — speech synthesis (TTS) and transcription (ASR).

The video pipeline depends on these, not on edge-tts / Whisper / ElevenLabs
directly. Swapping a free local voice for a premium API is one adapter change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Protocol, runtime_checkable


@dataclass
class WordTiming:
    word: str
    start: float  # seconds
    end: float


@runtime_checkable
class SpeechSynthesizer(Protocol):
    name: str

    async def synthesize(self, text: str, out_path: str, voice_id: str) -> None:
        """Write spoken audio for `text` to out_path."""
        ...


@runtime_checkable
class Transcriber(Protocol):
    name: str

    def transcribe(self, audio_path: str, language: str = "ar") -> List[WordTiming]:
        """Return word-level timestamps for the audio (drives caption timing)."""
        ...
