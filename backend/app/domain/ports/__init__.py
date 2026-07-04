"""Domain ports — the stable interfaces the core depends on.

Infrastructure adapters (providers, repositories) implement these. The domain
and application layers import ONLY these abstractions, never a concrete vendor.
"""
from app.domain.ports.llm import ChatMessage, LLMProvider, LLMResult

__all__ = ["ChatMessage", "LLMProvider", "LLMResult"]
