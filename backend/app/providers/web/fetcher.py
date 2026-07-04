"""httpx-based WebFetcher adapter.

Polite defaults: a real User-Agent, redirect following, per-request timeout, and
never raising — every failure is captured on the PageFetch so the crawler can
record it as data instead of crashing.
"""
from __future__ import annotations

import time

import httpx

from app.domain.ports.web import PageFetch

USER_AGENT = (
    "Mozilla/5.0 (compatible; AI-Marketing-OS/0.1; +https://localhost) "
    "WebsiteAnalyzer/1.0"
)


class HttpxFetcher:
    def __init__(self, timeout: float = 15.0, max_bytes: int = 3_000_000):
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._headers = {"User-Agent": USER_AGENT, "Accept": "text/html,*/*"}

    async def fetch(self, url: str) -> PageFetch:
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=self._timeout, headers=self._headers
            ) as client:
                resp = await client.get(url)
                content = resp.content[: self._max_bytes]
                elapsed = int((time.perf_counter() - start) * 1000)
                ctype = resp.headers.get("content-type", "").split(";")[0].strip()
                # Decode as text only for HTML-ish responses.
                html = ""
                if "html" in ctype or ctype == "":
                    html = content.decode(resp.encoding or "utf-8", errors="replace")
                return PageFetch(
                    url=url,
                    final_url=str(resp.url),
                    status_code=resp.status_code,
                    html=html,
                    elapsed_ms=elapsed,
                    size_bytes=len(resp.content),
                    content_type=ctype or "text/html",
                )
        except Exception as exc:  # noqa: BLE001 — errors become data
            elapsed = int((time.perf_counter() - start) * 1000)
            return PageFetch(
                url=url, final_url=url, status_code=0, html="",
                elapsed_ms=elapsed, size_bytes=0, error=str(exc),
            )

    async def status(self, url: str) -> int:
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=self._timeout, headers=self._headers
            ) as client:
                resp = await client.head(url)
                # Some servers reject HEAD — fall back to a ranged GET.
                if resp.status_code >= 400:
                    resp = await client.get(url, headers={"Range": "bytes=0-2048"})
                return resp.status_code
        except Exception:  # noqa: BLE001
            return 0
