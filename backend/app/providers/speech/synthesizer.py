"""Voice resolver — picks the right TTS adapter from the voice id.

Convention (migrated from the prototype): Edge-TTS voice ids contain a hyphen
(e.g. 'ar-EG-ShakirNeural'); ElevenLabs voice ids are hyphen-free alphanumerics.
"""
from __future__ import annotations

from app.domain.ports.media import SpeechSynthesizer
from app.providers.speech.edge_tts_provider import EdgeTTSSynthesizer
from app.providers.speech.elevenlabs_provider import ElevenLabsSynthesizer


def resolve_synthesizer(voice_id: str) -> SpeechSynthesizer:
    if "-" in voice_id:
        return EdgeTTSSynthesizer()
    return ElevenLabsSynthesizer()
