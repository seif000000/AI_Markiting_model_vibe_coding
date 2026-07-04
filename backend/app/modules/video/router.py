from __future__ import annotations

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.video.formats import PLATFORM_ALIASES, SUPPORTED
from app.modules.video.schemas import VideoJobOut, VideoRecipe
from app.modules.video.service import VideoService

router = APIRouter(prefix="/projects/{project_id}/video", tags=["video"])


@router.get("/formats")
async def list_formats():
    """Available output formats and platform aliases (no auth needed)."""
    return {"formats": SUPPORTED, "aliases": PLATFORM_ALIASES}


@router.post("/jobs", response_model=VideoJobOut, status_code=202)
async def create_video_job(
    project_id: str,
    recipe: VideoRecipe,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Submit a render recipe → 202 + job id. Poll GET /jobs/{id} for outputs."""
    service = VideoService(db)
    job = await service.submit(ctx.workspace_id, project_id, recipe.model_dump())
    await db.commit()
    background.add_task(VideoService.run_job, job.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/jobs/{job.id}"
    return job


@router.get("/jobs", response_model=List[VideoJobOut])
async def list_video_jobs(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await VideoService(db).list(ctx.workspace_id, project_id)


@router.get("/jobs/{job_id}", response_model=VideoJobOut)
async def get_video_job(
    project_id: str,
    job_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await VideoService(db).get_scoped(ctx.workspace_id, job_id)
