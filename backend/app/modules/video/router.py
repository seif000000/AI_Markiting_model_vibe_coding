from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import Role
from app.modules.auth.deps import AuthContext, get_current_context, require_role
from app.modules.video.formats import PLATFORM_ALIASES, SUPPORTED
from app.modules.video.schemas import (
    ApprovePlanRequest, RecaptionRequest, TimelineRenderRequest, VideoJobOut, VideoOutputOut,
    VideoRecipe, VideoSourceOut,
)
from app.modules.video.service import VideoService

router = APIRouter(prefix="/projects/{project_id}/video", tags=["video"])


def _source_out(source) -> VideoSourceOut:
    """Build the wire-safe VideoSourceOut: `layers_ok` lives at
    `understanding["layers_ok"]`, and `understanding` may be `None` (before
    `run_source` has run) or carry a `params` key stashed by `submit_source`. We
    never pass the raw `understanding` dict through — it is large and internal."""
    layers_ok = (source.understanding or {}).get("layers_ok") or {}
    return VideoSourceOut(
        id=source.id,
        project_id=source.project_id,
        status=source.status,
        stage=source.stage,
        progress=source.progress,
        error=source.error,
        duration=source.duration,
        goal=source.goal,
        layers_ok=layers_ok,
    )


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
    effects: str = Form("", description="Comma-separated effects: 'zoom', 'smart'"),
    reframe: bool = Form(False, description="Auto-crop landscape → vertical 9:16, tracking the speaker's face"),
    orientation: str = Form("auto", description="Rotation fix: 'auto', 'none', 'cw', 'ccw', '180'"),
    quality: str = Form("high", description="Export quality: 'high' (native res, best) or 'fast'"),
    trim_silence: bool = Form(False, description="Auto-cut long silent gaps to tighten the pace"),
    auto_montage: bool = Form(False, description="One-click pro montage: silence-cut + punch-in zoom + bold captions + keyword pops + auto SFX + music bed"),
    music: bool = Form(True, description="Add a background-music bed (auto-ducked under the voice). Applies in auto-montage or on its own"),
    director: bool = Form(False, description="AI Director: plan a full creative cut from a one-line goal (auto-montage only)"),
    goal: str = Form("", description="One-line creative brief for the AI Director (e.g. 'promo for my course')"),
    length_hint: Optional[int] = Form(None, description="Target length in seconds (30/60/90); null = the Director decides"),
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Upload a real video (e.g. a teacher's clip) → auto-transcribe → burn animated
    captions + optional effects onto it. With `auto_montage=true` it applies the full
    professional edit automatically. 202 + job id; poll GET /jobs/{id}."""
    service = VideoService(db)
    job = await service.submit_upload(
        ctx.workspace_id, project_id, file,
        {
            "style": style,
            "words_per_phrase": words_per_phrase,
            "language": language,
            "effects": [e.strip() for e in effects.split(",") if e.strip()],
            "reframe": reframe,
            "orientation": orientation,
            "quality": quality,
            "trim_silence": trim_silence,
            "auto_montage": auto_montage,
            "music": music,
            "director": director,
            "goal": goal,
            "length_hint": length_hint,
        },
    )
    await db.commit()
    background.add_task(VideoService.run_job, job.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/jobs/{job.id}"
    return job


@router.get("/sfx")
async def list_sfx(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
):
    """The sound-effects library (starter pack + user uploads) for the timeline."""
    from app.modules.video import sfx as sfx_lib
    return {"sfx": sfx_lib.list_sfx()}


@router.post("/sfx", status_code=201)
async def upload_sfx(
    project_id: str,
    file: UploadFile = File(..., description="A sound effect (wav/mp3/m4a/aac/ogg)"),
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
):
    """Add your own sound effect to the library."""
    from app.modules.video import sfx as sfx_lib
    data = await file.read()
    return sfx_lib.save_upload(getattr(file, "filename", "") or "sfx.wav", data)


@router.get("/overlays")
async def list_overlays(
    project_id: str,
    ctx: AuthContext = Depends(get_current_context),
):
    """The image/sticker overlay library (starter pack + user uploads)."""
    from app.modules.video import overlays as ov_lib
    return {"overlays": ov_lib.list_overlays()}


@router.post("/overlays", status_code=201)
async def upload_overlay(
    project_id: str,
    file: UploadFile = File(..., description="An image/sticker (png/webp/jpg/gif)"),
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
):
    """Add your own image/sticker to the overlay library."""
    from app.modules.video import overlays as ov_lib
    data = await file.read()
    return ov_lib.save_upload(getattr(file, "filename", "") or "image.png", data)


@router.post("/jobs/{job_id}/autodirect")
async def autodirect_job(
    project_id: str,
    job_id: str,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """AI Director: the LLM reads the transcript and suggests sticker overlays (+ smart
    zoom) placed on the timeline. Returns suggestions for the user to tweak, then
    re-render. Does not render."""
    return await VideoService(db).autodirect(ctx.workspace_id, job_id)


@router.post("/jobs/{job_id}/recaption", response_model=VideoJobOut, status_code=202)
async def recaption_video_job(
    project_id: str,
    job_id: str,
    req: RecaptionRequest,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Re-burn edited caption lines (fixed words / emoji) + placed sound effects onto
    the original video."""
    service = VideoService(db)
    job = await service.submit_recaption(
        ctx.workspace_id, project_id, job_id,
        [c.model_dump() for c in req.captions],
        sfx=[s.model_dump() for s in req.sfx],
        overlays=[o.model_dump() for o in req.overlays],
        effects=req.effects,
    )
    await db.commit()
    background.add_task(VideoService.run_job, job.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/jobs/{job.id}"
    return job


@router.post("/jobs/{job_id}/render-timeline", response_model=VideoJobOut, status_code=202)
async def render_timeline_job(
    project_id: str,
    job_id: str,
    req: TimelineRenderRequest,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Render the final video from the human editor's EDITED timeline (the single source
    of truth). Every element the auto-montage placed is in the timeline, so this re-render
    keeps framing, grade, music, b-roll and FX — only the user's changes differ. 202 + job
    id; poll GET /jobs/{id}."""
    service = VideoService(db)
    job = await service.submit_timeline_render(ctx.workspace_id, project_id, job_id, req.timeline)
    await db.commit()
    background.add_task(VideoService.run_job, job.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/jobs/{job.id}"
    return job


@router.post("/jobs/{job_id}/approve-plan", response_model=VideoJobOut, status_code=202)
async def approve_plan_job(
    project_id: str,
    job_id: str,
    req: ApprovePlanRequest,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Approve (or regenerate) the AI Director's proposed plan. On approve → the full
    render runs; on regenerate → a fresh plan is proposed. 202 + job id; poll GET /jobs/{id}."""
    service = VideoService(db)
    job = await service.approve_plan(
        ctx.workspace_id, project_id, job_id,
        length_hint=req.length_hint, regenerate=req.regenerate)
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


# ---- Task 11: understand once → plan every output → render on demand ------

@router.post("/sources", response_model=VideoSourceOut, status_code=202)
async def create_video_source(
    project_id: str,
    background: BackgroundTasks,
    response: Response,
    file: UploadFile = File(..., description="The source video to understand once (mp4/mov/webm/m4v/avi/mkv)"),
    goal: str = Form("", description="One-line creative brief for the AI Director (e.g. 'promo for my course')"),
    language: str = Form("ar"),
    style: str = Form("modern_dark"),
    reframe: bool = Form(False, description="Auto-crop landscape → vertical 9:16, tracking the speaker's face"),
    orientation: str = Form("auto", description="Rotation fix: 'auto', 'none', 'cw', 'ccw', '180'"),
    quality: str = Form("high", description="Export quality: 'high' (native res, best) or 'fast'"),
    music: bool = Form(True, description="Add a background-music bed (auto-ducked under the voice)"),
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Upload a source video → understand it ONCE (speech/scenes/highlights) and PLAN
    a full montage plus several reels — nothing renders yet. Poll GET /sources/{id}
    for progress, GET /sources/{id}/outputs for the plan, then POST
    /jobs/{job_id}/render to render whichever ones you want."""
    service = VideoService(db)
    source = await service.submit_source(
        ctx.workspace_id, project_id, file,
        {
            "goal": goal,
            "language": language,
            "style": style,
            "reframe": reframe,
            "orientation": orientation,
            "quality": quality,
            "music": music,
        },
    )
    await db.commit()
    background.add_task(VideoService.run_source, source.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/sources/{source.id}"
    return _source_out(source)


@router.get("/sources/{source_id}", response_model=VideoSourceOut)
async def get_video_source(
    project_id: str,
    source_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    source = await VideoService(db).get_source(ctx.workspace_id, source_id)
    return _source_out(source)


@router.get("/sources/{source_id}/outputs", response_model=List[VideoOutputOut])
async def list_video_source_outputs(
    project_id: str,
    source_id: str,
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    return await VideoService(db).list_outputs(ctx.workspace_id, source_id)


@router.post("/jobs/{job_id}/render", response_model=VideoJobOut, status_code=202)
async def render_planned_output(
    project_id: str,
    job_id: str,
    background: BackgroundTasks,
    response: Response,
    ctx: AuthContext = Depends(require_role(Role.EDITOR)),
    db: AsyncSession = Depends(get_db),
):
    """Render one output the Director planned for a source (`status == 'planned'`) →
    202 + job id; poll GET /jobs/{id}."""
    service = VideoService(db)
    job = await service.submit_render(ctx.workspace_id, project_id, job_id)
    await db.commit()
    background.add_task(VideoService.run_job, job.id)
    response.headers["Location"] = f"/api/v1/projects/{project_id}/video/jobs/{job.id}"
    return job
