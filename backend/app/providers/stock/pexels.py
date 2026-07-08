"""Pexels stock-media provider — free footage & photos for Video Studio b-roll.

Given a search query it returns candidate video/photo URLs and can download the
best-fitting file for a target aspect ratio. Used to put real visuals behind the
captions instead of a flat colour background. Free API key: https://pexels.com/api
"""
from __future__ import annotations

import os
from typing import List, Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_VIDEO_URL = "https://api.pexels.com/videos/search"
_PHOTO_URL = "https://api.pexels.com/v1/search"


class PexelsProvider:
    name = "pexels"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self.api_key = api_key or settings.pexels_api_key

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def _get(self, url: str, params: dict, timeout: float = 15) -> dict:
        headers = {"Authorization": self.api_key or ""}
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url, params=params, headers=headers)
            r.raise_for_status()
            return r.json()

    async def best_video(self, query: str, portrait: bool = True, timeout: float = 15) -> Optional[dict]:
        """Return {link, width, height, duration} for the best clip, or None."""
        if not self.enabled:
            return None
        orientation = "portrait" if portrait else "landscape"
        try:
            data = await self._get(
                _VIDEO_URL,
                {"query": query, "orientation": orientation, "per_page": 5, "size": "medium"},
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pexels video search failed for %r: %s", query, exc)
            return None
        best = None
        for vid in data.get("videos", []):
            for vf in vid.get("video_files", []):
                if vf.get("file_type") != "video/mp4" or not vf.get("link"):
                    continue
                h = vf.get("height") or 0
                w = vf.get("width") or 0
                # Prefer files roughly 720–1080 tall (portrait): big enough, not huge.
                score = -abs(h - 1280) if portrait else -abs(w - 1280)
                cand = {"link": vf["link"], "width": w, "height": h,
                        "duration": vid.get("duration", 0), "score": score}
                if best is None or cand["score"] > best["score"]:
                    best = cand
        return best

    async def best_photo(self, query: str, portrait: bool = True, timeout: float = 15) -> Optional[str]:
        if not self.enabled:
            return None
        orientation = "portrait" if portrait else "landscape"
        try:
            data = await self._get(
                _PHOTO_URL, {"query": query, "orientation": orientation, "per_page": 5},
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pexels photo search failed for %r: %s", query, exc)
            return None
        photos = data.get("photos", [])
        if not photos:
            return None
        src = photos[0].get("src", {})
        return src.get("portrait") or src.get("large2x") or src.get("large") or src.get("original")

    async def download(self, url: str, dest_path: str, timeout: float = 40) -> Optional[str]:
        """Stream the file to disk and verify it's complete — a truncated clip
        makes MoviePy crawl (repeated '0 bytes read' re-seeks), so we'd rather
        drop it and fall back than ship a half file. Bounded timeout so a slow
        clip can't stall the whole render (audio done, video 'never comes')."""
        try:
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                async with client.stream("GET", url) as r:
                    r.raise_for_status()
                    expected = int(r.headers.get("content-length") or 0)
                    written = 0
                    with open(dest_path, "wb") as f:
                        async for chunk in r.aiter_bytes(1 << 16):
                            f.write(chunk)
                            written += len(chunk)
            if expected and written < expected * 0.98:
                logger.warning("Pexels download incomplete (%d/%d bytes): %s", written, expected, url)
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
                return None
            return dest_path
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pexels download failed (%s): %s", url, exc)
            return None
