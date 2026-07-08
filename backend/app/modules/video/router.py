from __future__ import annotations

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Response, UploadFile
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


@router.post("/upload", response_model=VideoJobOut, status_code=202)
async def upload_video_for_captions(
    project_id: str,
    background: BackgroundTasks,
    response: Response,
    file: UploadFile = File(..., description="The video to caption (mp4/mov/webm/m4v/avi/mkv)"),
    style: str = Form("modern_dark"),
    words_per_phrase: int = Form(3),
    language: str = Form("ar"),
    effects: str = Form("", description="Comma-separated effects, e.g. 'zoom'"),
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Upload a real video (e.g. a teacher's clip) → auto-transcribe → burn animated
    captions + optional effects onto it. 202 + job id; poll GET /jobs/{id}."""
    service = VideoService(db)
    job = await service.submit_upload(
        ctx.workspace_id, project_id, file,
        {
            "style": style,
            "words_per_phrase": words_per_phrase,
            "language": language,
            "effects": [e.strip() for e in effects.split(",") if e.strip()],
        },
    )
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
