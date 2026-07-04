"""Web fetching port.

The analyzer depends on this abstraction, not on httpx. Swapping to a
JavaScript-rendering fetcher (Playwright) later — for SPA sites — is one new
adapter, no analyzer changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable


@dataclass
class PageFetch:
    url: str
    final_url: str
    status_code: int
    html: str
    elapsed_ms: int
    size_bytes: int
    content_type: str = "text/html"
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status_code < 300


@runtime_checkable
class WebFetcher(Protocol):
    async def fetch(self, url: str) -> PageFetch:
        """GET a URL, following redirects, never raising — errors ride on PageFetch."""
        ...

    async def status(self, url: str) -> int:
        """Cheap reachability check for link validation (HEAD, GET fallback)."""
        ...
