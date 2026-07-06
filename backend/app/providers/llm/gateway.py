"""The AI Provider Gateway — the keystone of the whole system.

Every agent and service asks the gateway for a completion. The gateway owns the
registry of concrete providers, picks one per request (explicit override →
workspace default → global default), and transparently falls back to a secondary
provider if the primary is unavailable. Adding OpenAI/Claude later = register one
more adapter here; no caller changes.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app.core.config import settings
from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.llm import ChatMessage, LLMProvider, LLMResult
from app.providers.llm.gemini import GeminiProvider
from app.providers.llm.nvidia import NvidiaProvider
from app.providers.llm.ollama import OllamaProvider

logger = get_logger(__name__)


class LLMGateway:
    def __init__(self) -> None:
        self._providers: Dict[str, LLMProvider] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(NvidiaProvider())
        self.register(GeminiProvider())
        self.register(OllamaProvider())

    def register(self, provider: LLMProvider) -> None:
        self._providers[provider.name] = provider
        logger.info("Registered LLM provider: %s", provider.name)

    def list_providers(self) -> List[str]:
        return list(self._providers)

    def _resolve(self, name: Optional[str]) -> LLMProvider:
        key = name or settings.default_llm_provider
        provider = self._providers.get(key)
        if provider is None:
            raise ConfigurationError(f"Unknown LLM provider '{key}'.")
        return provider

    async def health(self) -> Dict[str, bool]:
        """Availability of every registered provider — powers /providers/health."""
        out: Dict[str, bool] = {}
        for name, provider in self._providers.items():
            try:
                out[name] = await provider.is_available()
            except Exception:  # noqa: BLE001
                out[name] = False
        return out

    async def complete(
        self,
        messages: List[ChatMessage],
        *,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        json_mode: bool = False,
        allow_fallback: bool = True,
    ) -> LLMResult:
        primary = self._resolve(provider)
        try:
            return await primary.complete(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
            )
        except (ProviderError, ConfigurationError) as exc:
            fallback_name = settings.llm_fallback_provider
            if not allow_fallback or not fallback_name or fallback_name == primary.name:
                raise
            fallback = self._providers.get(fallback_name)
            if fallback is None or not await fallback.is_available():
                raise
            logger.warning(
                "Primary provider '%s' failed (%s); falling back to '%s'.",
                primary.name, exc, fallback_name,
            )
            return await fallback.complete(
                messages,
                model=None,  # use fallback's own default model
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
            )

    async def prompt(
        self,
        user_prompt: str,
        *,
        system: Optional[str] = None,
        **kwargs,
    ) -> LLMResult:
        """Convenience: a single system+user turn."""
        messages: List[ChatMessage] = []
        if system:
            messages.append(ChatMessage(role="system", content=system))
        messages.append(ChatMessage(role="user", content=user_prompt))
        return await self.complete(messages, **kwargs)


# Singleton — cheap to construct, shared across the app via DI.
_gateway: Optional[LLMGateway] = None


def get_llm_gateway() -> LLMGateway:
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway()
    return _gateway
