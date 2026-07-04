"""Website Analyzer service — orchestrates the async analysis job.

Flow: create a CrawlRun (pending) → return immediately → a background task crawls,
analyzes, scores, persists pages + report, and flips status to completed/failed.
The background task owns its OWN DB session (the request's session is already gone
by the time it runs).
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.infrastructure.models.crawl import CrawlRun, Page
from app.infrastructure.repositories.crawl_repo import CrawlRepository, PageRepository
from app.modules.projects.service import ProjectService
from app.modules.website_analyzer.crawler import Crawler
from app.modules.website_analyzer.scoring import build_report
from app.providers.web.fetcher import HttpxFetcher

logger = get_logger(__name__)


class AnalyzerService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.crawls = CrawlRepository(session)
        self.projects = ProjectService(session)

    async def start(
        self, workspace_id: str, project_id: str, url: Optional[str], max_pages: int
    ) -> CrawlRun:
        project = await self.projects.get_scoped(workspace_id, project_id)
        target = url or project.website_url
        if not target:
            raise BadRequestError(
                "No URL to analyze. Provide 'url' or set the project's website_url."
            )
        run = await self.crawls.add(
            CrawlRun(
                workspace_id=workspace_id,
                project_id=project_id,
                root_url=target,
                status="pending",
                max_pages=max_pages,
            )
        )
        return run

    async def list(self, workspace_id: str, project_id: str) -> List[CrawlRun]:
        await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        return await self.crawls.list_for_project(project_id)

    async def get_scoped(self, workspace_id: str, crawl_id: str) -> CrawlRun:
        run = await self.crawls.get(crawl_id)
        if run is None:
            raise NotFoundError("Analysis run not found.")
        if run.workspace_id != workspace_id:
            raise ForbiddenError("This analysis belongs to another workspace.")
        return run

    # ---------- background job ----------
    @staticmethod
    async def run_job(crawl_id: str) -> None:
        """Executed via FastAPI BackgroundTasks. Self-contained session."""
        async with AsyncSessionLocal() as session:
            repo = CrawlRepository(session)
            pages_repo = PageRepository(session)
            run = await repo.get(crawl_id)
            if run is None:
                logger.error("Crawl %s vanished before job start.", crawl_id)
                return
            run.status = "running"
            await session.commit()

            try:
                crawler = Crawler(HttpxFetcher(), max_pages=run.max_pages)
                result = await crawler.crawl(run.root_url)
                report = build_report(result)

                for cp in result.pages:
                    await pages_repo.add(
                        Page(
                            crawl_id=run.id,
                            url=cp.fetch.final_url,
                            status_code=cp.fetch.status_code,
                            load_ms=cp.fetch.elapsed_ms,
                            size_bytes=cp.fetch.size_bytes,
                            analysis=cp.analysis.to_dict() if cp.analysis else None,
                        )
                    )

                run.pages_crawled = report.pages_crawled
                run.overall_score = report.overall_score
                run.report = report.as_dict()
                run.status = "completed"
                await session.commit()
                logger.info("Crawl %s completed: score=%.1f", crawl_id, report.overall_score)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Crawl %s failed", crawl_id)
                await session.rollback()
                run = await repo.get(crawl_id)
                if run:
                    run.status = "failed"
                    run.error = str(exc)[:1000]
                    await session.commit()
