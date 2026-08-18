"""Vision captioner factory — free/local only, best-effort, never raises.

Mirrors the LLM gateway's shape: business logic depends on the VisionCaptioner port,
not on Florence. Swapping in Qwen2.5-VL is a new adapter plus one env var.
"""
from __future__ import annotations

import os
from typing import Optional

from app.core.logging import get_logger
from app.domain.ports.media import VisionCaptioner

logger = get_logger(__name__)


def _load_florence():
    from app.providers.vision.florence import FlorenceCaptioner
    return FlorenceCaptioner()


def get_captioner() -> Optional[VisionCaptioner]:
    """The configured captioner, or None when disabled/unavailable. Callers treat
    None as 'skip the visual-description layer'."""
    which = os.getenv("VISION_CAPTIONER", "florence").strip().lower()
    if which in ("none", "off", "0", ""):
        return None
    try:
        return _load_florence()
    except Exception as exc:  # noqa: BLE001 — missing torch/weights/VRAM
        logger.info("vision captioner unavailable (%s) — visual descriptions skipped", exc)
        return None
