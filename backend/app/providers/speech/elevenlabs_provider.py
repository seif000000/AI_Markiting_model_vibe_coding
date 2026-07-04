"""ElevenLabs synthesizer — premium ultra-realistic voices (optional, paid).

Migrated from the prototype. Kept as an adapter so it plugs in only when the user
supplies ELEVENLABS_API_KEY; the free edge-tts voice is the default.
"""
from __future__ import annotations

import asyncio
import os

import httpx

from app.core.errors import ConfigurationError, ProviderError


class ElevenLabsSynthesizer:
    name = "elevenlabs"

    async def synthesize(self, text: str, out_path: str, voice_id: str) -> None:
        api_key = os.getenv("ELEVENLABS_API_KEY")
        if not api_key:
            raise ConfigurationError(
                "ELEVENLABS_API_KEY is not set. Add it to .env for premium voices, "
                "or use a free edge-tts voice (ids contain a hyphen)."
            )

        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        payload = {
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }
        headers = {"xi-api-key": api_key, "Content-Type": "application/json"}

        def _run() -> bytes:
            resp = httpx.post(url, json=payload, headers=headers, timeout=120.0)
            if resp.status_code != 200:
                raise ProviderError(f"ElevenLabs TTS failed: {resp.text[:200]}")
            return resp.content

        audio = await asyncio.get_event_loop().run_in_executor(None, _run)
        with open(out_path, "wb") as f:
            f.write(audio)
