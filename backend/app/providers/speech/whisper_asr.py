"""Whisper transcriber — free, local, word-level timestamps for captions.

Uses faster-whisper (CTranslate2) when available: it runs large-v3 on a plain
CPU at int8 with far better Arabic accuracy than the old `tiny` model, and is
several times faster/lighter than openai-whisper. Falls back to openai-whisper
if faster-whisper isn't installed. The model is loaded lazily and cached per
(size, compute) so repeated jobs don't reload it.

Tune via env:
  WHISPER_MODEL       model size (default 'large-v3'; use 'medium'/'small' for speed)
  WHISPER_DEVICE      'cpu' (default) or 'cuda' if a GPU is present
  WHISPER_COMPUTE     compute type (default 'int8' on cpu, 'float16' on cuda)
"""
from __future__ import annotations

import os
from typing import Dict, List, Tuple

from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.media import WordTiming

logger = get_logger(__name__)

# Cache by (backend, size, device, compute) so we never reload the same model.
_MODEL_CACHE: Dict[Tuple[str, str, str, str], object] = {}

# Keep model weights INSIDE the project (backend/models/whisper) so the whole
# thing is portable — copy the folder to another machine and the model comes
# with it, no re-download. Override with WHISPER_DOWNLOAD_ROOT if needed.
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_root = os.getenv("WHISPER_DOWNLOAD_ROOT", os.path.join("models", "whisper"))
# Resolve a relative root against backend/ so it works from any CWD / machine.
_MODELS_ROOT = _root if os.path.isabs(_root) else os.path.join(_BACKEND_DIR, _root)


class WhisperTranscriber:
    name = "whisper"

    def __init__(self, model_size: str | None = None):
        # Default to large-v3 — accurate Egyptian/Arabic captions on CPU via int8.
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "large-v3")
        self.device = os.getenv("WHISPER_DEVICE", "cpu")
        self.compute_type = os.getenv(
            "WHISPER_COMPUTE", "float16" if self.device == "cuda" else "int8"
        )

    # ---- backend loaders -------------------------------------------------
    def _load_faster(self):
        key = ("faster", self.model_size, self.device, self.compute_type)
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        from faster_whisper import WhisperModel  # lazy
        os.makedirs(_MODELS_ROOT, exist_ok=True)
        logger.info(
            "Loading faster-whisper '%s' (device=%s, compute=%s) from %s...",
            self.model_size, self.device, self.compute_type, _MODELS_ROOT,
        )
        model = WhisperModel(
            self.model_size, device=self.device, compute_type=self.compute_type,
            download_root=_MODELS_ROOT,
        )
        _MODEL_CACHE[key] = model
        return model

    def _load_openai(self):
        key = ("openai", self.model_size, self.device, self.compute_type)
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        import whisper  # lazy
        os.makedirs(_MODELS_ROOT, exist_ok=True)
        logger.info("Loading openai-whisper '%s' from %s...", self.model_size, _MODELS_ROOT)
        model = whisper.load_model(self.model_size, download_root=_MODELS_ROOT)
        _MODEL_CACHE[key] = model
        return model

    # ---- transcription ---------------------------------------------------
    def transcribe(self, audio_path: str, language: str = "ar") -> List[WordTiming]:
        try:
            import faster_whisper  # noqa: F401
            return self._transcribe_faster(audio_path, language)
        except ImportError:
            pass  # fall back to openai-whisper below
        try:
            import whisper  # noqa: F401
        except ImportError as exc:
            raise ConfigurationError(
                "No Whisper backend installed. Run: pip install faster-whisper"
            ) from exc
        return self._transcribe_openai(audio_path, language)

    def _transcribe_faster(self, audio_path: str, language: str) -> List[WordTiming]:
        model = self._load_faster()
        try:
            segments, _info = model.transcribe(
                audio_path, language=language, word_timestamps=True,
            )
            words: List[WordTiming] = []
            for segment in segments:  # generator — realizes the work here
                for w in (segment.words or []):
                    text = (w.word or "").strip()
                    if text:
                        words.append(WordTiming(word=text, start=float(w.start), end=float(w.end)))
            return words
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Whisper transcription failed: {exc}") from exc

    def _transcribe_openai(self, audio_path: str, language: str) -> List[WordTiming]:
        model = self._load_openai()
        try:
            result = model.transcribe(audio_path, word_timestamps=True, language=language)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Whisper transcription failed: {exc}") from exc
        words: List[WordTiming] = []
        for segment in result.get("segments", []):
            for w in segment.get("words", []):
                text = w["word"].strip()
                if text:
                    words.append(WordTiming(word=text, start=float(w["start"]), end=float(w["end"])))
        return words
