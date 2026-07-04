"""Edge-TTS synthesizer — free, high-quality neural voices (Arabic dialects + more).

Migrated from the prototype. edge-tts is imported lazily so importing this module
never requires the package to be installed.
"""
from __future__ import annotations

from app.core.errors import ConfigurationError, ProviderError


class EdgeTTSSynthesizer:
    name = "edge_tts"

    async def synthesize(self, text: str, out_path: str, voice_id: str = "ar-EG-ShakirNeural") -> None:
        try:
            import edge_tts  # lazy
        except ImportError as exc:
            raise ConfigurationError("edge-tts is not installed. Run: pip install edge-tts") from exc
        try:
            communicate = edge_tts.Communicate(text, voice_id)
            await communicate.save(out_path)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Edge-TTS synthesis failed: {exc}") from exc
