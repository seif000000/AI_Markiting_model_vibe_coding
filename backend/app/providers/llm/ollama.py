"""Ollama adapter — local, fully-free open models behind the LLMProvider port.

Wired and ready per the Phase 0 decision. Point OLLAMA_BASE_URL at a running
Ollama instance and set DEFAULT_LLM_PROVIDER=ollama to run the whole system
locally with zero API cost.
"""
from __future__ import annotations

from typing import List, Optional

import httpx

from app.core.config import settings
from app.core.errors import ProviderError
from app.core.logging import get_logger
from app.domain.ports.llm import ChatMessage, LLMResult

logger = get_logger(__name__)


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None):
        self._base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self._model = model or settings.ollama_model

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self._base_url}/api/tags")
                return resp.status_code == 200
        except Exception:  # noqa: BLE001
            return False

    async def complete(
        self,
        messages: List[ChatMessage],
        *,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        json_mode: bool = False,
    ) -> LLMResult:
        model_name = model or self._model
        payload = {
            "model": model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {"temperature": temperature},
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        if json_mode:
            payload["format"] = "json"

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ollama completion failed")
            raise ProviderError(
                f"Ollama request failed ({self._base_url}). Is Ollama running? {exc}"
            ) from exc

        text = (data.get("message") or {}).get("content", "").strip()
        return LLMResult(
            text=text,
            provider=self.name,
            model=model_name,
            prompt_tokens=data.get("prompt_eval_count"),
            completion_tokens=data.get("eval_count"),
            raw=data,
        )
