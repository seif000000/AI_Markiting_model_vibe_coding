"""Application factory.

Assembles middleware, exception handling, the versioned API, and lifespan
startup. This is the ONLY place the web framework, the DB, and the modules meet.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import asyncio

from app import __version__
from app.api import api_router
from app.core.config import settings
from app.core.database import (
    create_all,
    reset_orphaned_seo_engine_runs,
    reset_orphaned_video_jobs,
)
from app.core.errors import AppError
from app.core.ffmpeg import ensure_ffmpeg_on_path
from app.core.logging import configure_logging, get_logger

logger = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info("Starting %s v%s [%s]", settings.app_name, __version__, settings.environment)
    for sub in ("audio", "videos", "images", "reports"):
        os.makedirs(os.path.join(settings.storage_dir, sub), exist_ok=True)
    # Video Studio (Whisper/MoviePy) needs a bare `ffmpeg` resolvable on PATH.
    ensure_ffmpeg_on_path()
    # Print what this machine will use (GPU vs CPU) so the operator sees it at a glance.
    try:
        from app.core.hardware import log_hardware_summary
        log_hardware_summary()
    except Exception:  # noqa: BLE001
        logger.exception("Hardware detection failed (continuing on safe CPU defaults).")
    if settings.db_auto_create:
        await create_all()
        logger.info("Database tables ensured (db_auto_create=True).")
    # A reload/crash leaves in-flight render jobs frozen at their last percent — no
    # worker is running them anymore. Mark them failed so the UI frees up.
    try:
        n = await reset_orphaned_video_jobs()
        if n:
            logger.warning("Reset %d orphaned video job(s) to 'failed' on startup.", n)
        m = await reset_orphaned_seo_engine_runs()
        if m:
            logger.warning("Reset %d orphaned SEO-engine run(s) to 'failed' on startup.", m)
    except Exception:  # noqa: BLE001
        logger.exception("Could not reset orphaned jobs (continuing).")
    logger.info("Default LLM provider: %s (fallback: %s)",
                settings.default_llm_provider, settings.llm_fallback_provider)

    # A default/placeholder JWT secret means anyone could forge login tokens — a
    # full account-takeover risk the moment the app is shared publicly. The
    # launcher generates a strong one; shout loudly if it somehow wasn't set.
    if "CHANGE_ME" in settings.secret_key or len(settings.secret_key) < 32:
        logger.warning(
            "SECRET_KEY is weak/default! Set a strong SECRET_KEY in backend/.env "
            "before sharing publicly (the launcher does this automatically)."
        )

    # Continuous SEO/GEO autopilot — an in-process scheduler that runs due cycles.
    scheduler_stop: asyncio.Event = asyncio.Event()
    scheduler_task = None
    if settings.seo_engine_scheduler:
        from app.modules.seo_engine.scheduler import scheduler_loop
        scheduler_task = asyncio.create_task(scheduler_loop(scheduler_stop))
    else:
        logger.info("SEO autopilot scheduler disabled (seo_engine_scheduler=False).")

    yield

    if scheduler_task is not None:
        scheduler_stop.set()
        try:
            await asyncio.wait_for(scheduler_task, timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            scheduler_task.cancel()
    logger.info("Shutting down.")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="AI Marketing Operating System — modular, agent-driven, provider-pluggable.",
        lifespan=lifespan,
    )

    # Per-IP abuse protection (added BEFORE CORS so CORS stays the outermost
    # layer and even a 429 carries CORS headers).
    from app.core.ratelimit import RateLimitMiddleware
    app.add_middleware(RateLimitMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    app.include_router(api_router, prefix=settings.api_v1_prefix)

    # Serve generated media (videos/audio/images) at /media.
    os.makedirs(settings.storage_dir, exist_ok=True)
    app.mount("/media", StaticFiles(directory=settings.storage_dir), name="media")

    @app.get("/", tags=["system"])
    async def root():
        return {
            "app": settings.app_name,
            "version": __version__,
            "docs": "/docs",
            "api": settings.api_v1_prefix,
        }

    return app


app = create_app()
