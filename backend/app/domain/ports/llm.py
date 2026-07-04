"""LLM provider port.

Any brain — local Ollama, Gemini free-tier, or a paid OpenAI/Claude key later —
implements this one interface. Agents and services depend on `LLMProvider`,
never on a vendor SDK.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Optional, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass
class ChatMessage:
    role: Role
    content: str


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    raw: Optional[dict] = field(default=None, repr=False)

    @property
    def total_tokens(self) -> Optional[int]:
        if self.prompt_tokens is None and self.completion_tokens is None:
            return None
        return (self.prompt_tokens or 0) + (self.completion_tokens or 0)


@runtime_checkable
class LLMProvider(Protocol):
    """Contract every LLM adapter fulfils."""

    name: str

    async def is_available(self) -> bool:
        """Cheap health probe — used by the gateway to route/fallback."""
        ...

    async def complete(
        self,
        messages: List[ChatMessage],
        *,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        json_mode: bool = False,
    ) -> LLMResult:
        """Generate a completion from a chat-style message list."""
        ...
