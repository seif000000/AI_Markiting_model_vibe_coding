from __future__ import annotations

from typing import List

from sqlalchemy import select

from app.infrastructure.models.crawl import CrawlRun, Page
from app.infrastructure.repositories.base import BaseRepository


class CrawlRepository(BaseRepository[CrawlRun]):
    model = CrawlRun

    async def list_for_project(self, project_id: str) -> List[CrawlRun]:
        stmt = (
            select(CrawlRun)
            .where(CrawlRun.project_id == project_id)
            .order_by(CrawlRun.created_at.desc())
        )
        return await self._all(stmt)


class PageRepository(BaseRepository[Page]):
    model = Page

    async def list_for_crawl(self, crawl_id: str) -> List[Page]:
        return await self._all(select(Page).where(Page.crawl_id == crawl_id))
