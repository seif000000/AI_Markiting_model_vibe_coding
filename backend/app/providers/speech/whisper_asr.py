"""Whisper transcriber — free, local, word-level timestamps for captions.

Migrated from the prototype. The model is loaded lazily and cached per size so
repeated jobs don't reload it. 'tiny' is fast on CPU; swap via WHISPER_MODEL.
"""
from __future__ import annotations

import os
from typing import Dict, List

from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.media import WordTiming

logger = get_logger(__name__)

_MODEL_CACHE: Dict[str, object] = {}


class WhisperTranscriber:
    name = "whisper"

    def __init__(self, model_size: str | None = None):
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "tiny")

    def _load(self):
        if self.model_size in _MODEL_CACHE:
            return _MODEL_CACHE[self.model_size]
        try:
            import whisper  # lazy
        except ImportError as exc:
            raise ConfigurationError("openai-whisper is not installed. Run: pip install openai-whisper") from exc
        logger.info("Loading Whisper model '%s'...", self.model_size)
        model = whisper.load_model(self.model_size)
        _MODEL_CACHE[self.model_size] = model
        return model

    def transcribe(self, audio_path: str, language: str = "ar") -> List[WordTiming]:
        model = self._load()
        try:
            result = model.transcribe(audio_path, word_timestamps=True, language=language)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Whisper transcription failed: {exc}") from exc

        words: List[WordTiming] = []
        for segment in result.get("segments", []):
            for w in segment.get("words", []):
                words.append(WordTiming(word=w["word"].strip(), start=float(w["start"]), end=float(w["end"])))
        return words
