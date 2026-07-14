from __future__ import annotations

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.seo_engine.schemas import (
    ConfigOut,
    ConfigUpdate,
    RunOut,
    RunSummaryOut,
    TrendsOut,
)
from app.modules.seo_engine.service import SeoEngineService

# The continuous SEO/GEO engine ("autopilot") is nested under a project.
router = APIRouter(prefix="/projects/{project_id}/seo-engine", tags=["seo-engine"])


@router.get("/config", response_model=ConfigOut)
async def get_config(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    """Get (or lazily create) this project's autopilot config."""
    return await SeoEngineService(db).get_or_create_config(ctx.workspace_id, project_id)


@router.put("/config", response_model=ConfigOut)
async def update_config(
    project_id: str,
    data: ConfigUpdate,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Turn the autopilot on/off and tune interval, keywords, GEO questions, etc.
    Enabling it schedules the first cycle within ~30s."""
    return await SeoEngineService(db).update_config(ctx.workspace_id, project_id, data)


@router.post("/run", response_model=RunOut, status_code=202)
async def run_now(
    project_id: str,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Kick off one cycle immediately. Returns 202 with the run id; poll GET to watch."""
    service = SeoEngineService(db)
    run = await service.submit_run(ctx.workspace_id, project_id, trigger="manual")
    await db.commit()  # so the background session can see the row
    background.add_task(SeoEngineService.run_cycle, run.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/seo-engine/runs/{run.id}"
    return run


@router.get("/runs", response_model=List[RunSummaryOut])
async def list_runs(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await SeoEngineService(db).list_runs(ctx.workspace_id, project_id)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(
    project_id: str,
    run_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    """Poll a cycle; once status == 'completed', `report` holds the full result."""
    return await SeoEngineService(db).get_run_scoped(ctx.workspace_id, run_id)


@router.get("/trends", response_model=TrendsOut)
async def trends(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    """Score / GEO / per-keyword series across recent completed cycles."""
    return await SeoEngineService(db).trends(ctx.workspace_id, project_id)
