"""NVIDIA NIM adapter — free, powerful open models behind the LLMProvider port.

NVIDIA's build.nvidia.com hosts big open models (Llama 3.3 70B, Qwen 2.5,
DeepSeek, etc.) behind an **OpenAI-compatible** REST API. One personal API key
(nvapi-...) unlocks them all at a generous free tier — great for the heavy
lifting: long-form writing and video-script work.

Plain httpx, zero native/SDK deps (same as the Gemini adapter). Drop your key in
.env as NVIDIA_API_KEY and set DEFAULT_LLM_PROVIDER=nvidia.
"""
from __future__ import annotations

from typing import List, Optional

import httpx

from app.core.config import settings
from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.llm import ChatMessage, LLMResult

logger = get_logger(__name__)


class NvidiaProvider:
    name = "nvidia"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None,
                 base_url: Optional[str] = None):
        self._api_key = api_key or settings.nvidia_api_key
        self._model = model or settings.nvidia_model
        self._base_url = (base_url or settings.nvidia_base_url).rstrip("/")

    async def is_available(self) -> bool:
        return bool(self._api_key)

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
                "NVIDIA_API_KEY is not set. Add it to .env (nvapi-...), or switch "
                "DEFAULT_LLM_PROVIDER to gemini/ollama."
            )
        model_name = model or self._model

        payload: dict = {
            "model": model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_mode:
            # OpenAI-compatible JSON mode (supported by most NIM chat models).
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        url = f"{self._base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"NVIDIA request failed: {exc}") from exc

        if resp.status_code != 200:
            detail = resp.text[:300]
            raise ProviderError(f"NVIDIA API error {resp.status_code}: {detail}")

        data = resp.json()
        try:
            message = data["choices"][0]["message"]
            text = message.get("content") or ""
            # Reasoning models (e.g. deepseek-r1) may split thinking out; if the
            # visible content is empty, fall back to reasoning_content.
            if not text.strip():
                text = message.get("reasoning_content", "") or ""
        except (KeyError, IndexError) as exc:
            raise ProviderError("NVIDIA returned no content.") from exc

        usage = data.get("usage", {}) or {}
        return LLMResult(
            text=text.strip(),
            provider=self.name,
            model=model_name,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            raw=data,
        )
