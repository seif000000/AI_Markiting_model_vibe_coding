"""Gemini adapter — talks to Google's free-tier Generative Language REST API.

Uses plain httpx (no google-generativeai SDK) — so it has zero native/grpc/rust
dependencies and works everywhere, including older Python builds. This is where
your prototype's Gemini logic now lives: one adapter behind the gateway. Add your
key as GEMINI_API_KEY in .env and every AI feature comes alive.
"""
from __future__ import annotations

from typing import List, Optional

import httpx

from app.core.config import settings
from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.llm import ChatMessage, LLMResult

logger = get_logger(__name__)

_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self._api_key = api_key or settings.gemini_api_key
        self._model = model or settings.gemini_model

    async def is_available(self) -> bool:
        return bool(self._api_key)

    @staticmethod
    def _split(messages: List[ChatMessage]):
        """Gemini wants a systemInstruction + role-tagged contents (user/model)."""
        system_parts, contents = [], []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
            else:
                role = "model" if m.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": m.content}]})
        system = "\n\n".join(system_parts) if system_parts else None
        return system, contents

    async def complete(
        self,
        messages: List[ChatMessage],
        *,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        json_mode: bool = False,
    ) -> LLMResult:
        if not self._api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is not set. Add it to .env, or switch DEFAULT_LLM_PROVIDER=ollama."
            )
        model_name = model or self._model
        system, contents = self._split(messages)

        gen_config: dict = {"temperature": temperature}
        if max_tokens:
            gen_config["maxOutputTokens"] = max_tokens
        if json_mode:
            gen_config["responseMimeType"] = "application/json"

        payload: dict = {"contents": contents, "generationConfig": gen_config}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"{_BASE}/models/{model_name}:generateContent"
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, params={"key": self._api_key}, json=payload)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Gemini request failed: {exc}") from exc

        if resp.status_code != 200:
            detail = resp.text[:300]
            raise ProviderError(f"Gemini API error {resp.status_code}: {detail}")

        data = resp.json()
        try:
            candidate = data["candidates"][0]
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
        except (KeyError, IndexError) as exc:
            # e.g. safety block or empty response
            reason = data.get("promptFeedback", {}).get("blockReason", "empty response")
            raise ProviderError(f"Gemini returned no content ({reason}).") from exc

        usage = data.get("usageMetadata", {})
        return LLMResult(
            text=text.strip(),
            provider=self.name,
            model=model_name,
            prompt_tokens=usage.get("promptTokenCount"),
            completion_tokens=usage.get("candidatesTokenCount"),
            raw=data,
        )
