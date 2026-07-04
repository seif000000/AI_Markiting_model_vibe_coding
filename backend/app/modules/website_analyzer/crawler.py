"""Same-domain BFS crawler + broken-link checker.

Bounded and polite: capped page count, bounded concurrency, and a capped number
of external link checks so one analysis can never fan out into the whole web.
Depends only on the WebFetcher port — swap in a JS-rendering fetcher later with
zero changes here.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
from urllib.parse import urlparse

from app.core.logging import get_logger
from app.domain.ports.web import PageFetch, WebFetcher
from app.modules.website_analyzer.analyzer import PageAnalysis, _same_domain, analyze_html

logger = get_logger(__name__)


@dataclass
class CrawledPage:
    fetch: PageFetch
    analysis: Optional[PageAnalysis] = None


@dataclass
class CrawlResult:
    root_url: str
    pages: List[CrawledPage] = field(default_factory=list)
    broken_links: List[dict] = field(default_factory=list)  # {url, status, found_on}
    external_links: Set[str] = field(default_factory=set)


def _root(url: str) -> str:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


class Crawler:
    def __init__(
        self,
        fetcher: WebFetcher,
        max_pages: int = 20,
        concurrency: int = 5,
        max_link_checks: int = 80,
    ):
        self.fetcher = fetcher
        self.max_pages = max_pages
        self.sem = asyncio.Semaphore(concurrency)
        self.max_link_checks = max_link_checks

    async def crawl(self, root_url: str) -> CrawlResult:
        root_url = _root(root_url)
        result = CrawlResult(root_url=root_url)
        seen: Set[str] = set()
        queue: List[str] = [root_url]
        seen.add(root_url)

        while queue and len(result.pages) < self.max_pages:
            batch = queue[: self.max_pages - len(result.pages)]
            queue = queue[len(batch):]

            fetched = await asyncio.gather(*(self._fetch(u) for u in batch))
            for page in fetched:
                result.pages.append(page)
                if page.analysis is None:
                    continue
                result.external_links.update(page.analysis.external_links)
                for link in page.analysis.internal_links:
                    if link not in seen and len(seen) < self.max_pages * 4:
                        seen.add(link)
                        if len(result.pages) + len(queue) < self.max_pages:
                            queue.append(link)

        await self._check_broken_links(result)
        return result

    async def _fetch(self, url: str) -> CrawledPage:
        async with self.sem:
            fetch = await self.fetcher.fetch(url)
        page = CrawledPage(fetch=fetch)
        if fetch.ok and "html" in (fetch.content_type or "html"):
            try:
                page.analysis = analyze_html(fetch.final_url, fetch.html)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Analysis failed for %s: %s", url, exc)
        return page

    async def _check_broken_links(self, result: CrawlResult) -> None:
        # Gather unique links (internal that were fetched already have statuses;
        # here we validate a bounded set of ALL discovered links).
        found_on: Dict[str, str] = {}
        candidates: List[str] = []

        # internal fetched pages that errored / 4xx-5xx count as broken directly
        for page in result.pages:
            fc = page.fetch
            if fc.status_code == 0 or fc.status_code >= 400:
                result.broken_links.append(
                    {"url": fc.url, "status": fc.status_code, "found_on": "crawl"}
                )

        # sample of external links to validate
        for page in result.pages:
            if not page.analysis:
                continue
            for link in page.analysis.external_links:
                if link not in found_on:
                    found_on[link] = page.analysis.url
                    candidates.append(link)

        candidates = candidates[: self.max_link_checks]

        async def _one(link: str):
            async with self.sem:
                status = await self.fetcher.status(link)
            if status == 0 or status >= 400:
                result.broken_links.append(
                    {"url": link, "status": status, "found_on": found_on.get(link, "")}
                )

        await asyncio.gather(*(_one(l) for l in candidates))
