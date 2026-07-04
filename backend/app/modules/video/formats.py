"""Output format catalogue — one source render → many platform variants.

Sizes are render-friendly defaults (CPU-optimized). Bump the `scale` for HD.
"""
from __future__ import annotations

from typing import Dict, Tuple

# aspect -> (width, height) at scale=1 (fast CPU render). Multiply for HD.
_BASE: Dict[str, Tuple[int, int]] = {
    "9:16": (540, 960),    # Reels / TikTok / Shorts / Stories
    "1:1": (720, 720),     # Square feed
    "16:9": (960, 540),    # YouTube landscape
    "4:5": (600, 750),     # Instagram portrait feed
}

# Human-friendly platform aliases.
PLATFORM_ALIASES = {
    "reel": "9:16", "reels": "9:16", "tiktok": "9:16", "short": "9:16",
    "shorts": "9:16", "story": "9:16", "vertical": "9:16",
    "square": "1:1", "feed": "1:1",
    "youtube": "16:9", "landscape": "16:9",
    "portrait": "4:5",
}

SUPPORTED = list(_BASE)


def resolve(fmt: str, scale: int = 1) -> Tuple[int, int]:
    key = PLATFORM_ALIASES.get(fmt.lower(), fmt)
    if key not in _BASE:
        raise ValueError(f"Unsupported format '{fmt}'. Supported: {', '.join(SUPPORTED)} (or aliases).")
    w, h = _BASE[key]
    return (w * scale, h * scale)
