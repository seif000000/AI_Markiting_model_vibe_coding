"""Central router registry — every module plugs its router in here.

Adding a new module = import its router and append it. The app factory mounts
this single aggregate under the versioned API prefix.
"""
from __future__ import annotations

from fastapi import APIRouter

from app.modules.auth.router import router as auth_router
from app.modules.competitor.router import router as competitor_router
from app.modules.content.router import router as content_router
from app.modules.exports.router import router as exports_router
from app.modules.projects.router import router as projects_router
from app.modules.seo.router import router as seo_router
from app.modules.seo_engine.router import router as seo_engine_router
from app.modules.social.router import router as social_router
from app.modules.system.router import router as system_router
from app.modules.video.router import router as video_router
from app.modules.website_analyzer.router import router as analyzer_router

api_router = APIRouter()
api_router.include_router(system_router)
api_router.include_router(auth_router)
api_router.include_router(projects_router)
api_router.include_router(analyzer_router)
api_router.include_router(exports_router)
api_router.include_router(seo_router)
api_router.include_router(seo_engine_router)
api_router.include_router(content_router)
api_router.include_router(social_router)
api_router.include_router(competitor_router)
api_router.include_router(video_router)
