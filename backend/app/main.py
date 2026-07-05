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

from app import __version__
from app.api import api_router
from app.core.config import settings
from app.core.database import create_all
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
    if settings.db_auto_create:
        await create_all()
        logger.info("Database tables ensured (db_auto_create=True).")
    logger.info("Default LLM provider: %s (fallback: %s)",
                settings.default_llm_provider, settings.llm_fallback_provider)
    yield
    logger.info("Shutting down.")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="AI Marketing Operating System — modular, agent-driven, provider-pluggable.",
        lifespan=lifespan,
    )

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
