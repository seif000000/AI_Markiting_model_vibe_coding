"""System & diagnostics endpoints — health, version, and AI provider status."""
from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.core.config import settings
from app.providers.llm.gateway import get_llm_gateway

router = APIRouter(tags=["system"])


@router.get("/health")
async def health():
    return {"status": "ok", "app": settings.app_name, "version": __version__}


@router.get("/providers/health")
async def providers_health():
    """Which AI brains are reachable right now — powers the settings UI later."""
    gateway = get_llm_gateway()
    availability = await gateway.health()
    return {
        "default": settings.default_llm_provider,
        "fallback": settings.llm_fallback_provider,
        "providers": [
            {"name": name, "available": available}
            for name, available in availability.items()
        ],
    }
