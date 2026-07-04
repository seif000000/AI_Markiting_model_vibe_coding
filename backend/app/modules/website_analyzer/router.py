from __future__ import annotations

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.website_analyzer.schemas import (
    AnalyzeRequest,
    CrawlReportOut,
    CrawlRunOut,
)
from app.modules.website_analyzer.service import AnalyzerService

# Analyzer runs are nested under a project.
router = APIRouter(prefix="/projects/{project_id}/analyze", tags=["website-analyzer"])


@router.post("", response_model=CrawlRunOut, status_code=202)
async def start_analysis(
    project_id: str,
    data: AnalyzeRequest,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Kick off a crawl+audit. Returns 202 with the run id; poll GET to watch it."""
    service = AnalyzerService(db)
    run = await service.start(ctx.workspace_id, project_id, data.url, data.max_pages)
    # Commit now so the background task (separate session) can see the row.
    await db.commit()
    background.add_task(AnalyzerService.run_job, run.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/analyze/{run.id}"
    return run


@router.get("", response_model=List[CrawlRunOut])
async def list_analyses(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await AnalyzerService(db).list(ctx.workspace_id, project_id)


@router.get("/{crawl_id}", response_model=CrawlReportOut)
async def get_analysis(
    project_id: str,
    crawl_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    """Poll status; once status == 'completed', `report` holds the full audit."""
    return await AnalyzerService(db).get_scoped(ctx.workspace_id, crawl_id)
