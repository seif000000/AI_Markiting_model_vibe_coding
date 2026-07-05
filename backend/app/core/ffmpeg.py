"""Make an `ffmpeg` executable resolvable on PATH.

Whisper (and some MoviePy paths) shell out to a bare `ffmpeg` command, so the
binary must be discoverable by name on PATH — not just installed somewhere.
On Windows this is the usual `[WinError 2] The system cannot find the file
specified` when it isn't. We resolve it, in order:

  1. Already on PATH → nothing to do.
  2. The bundled `backend/ffmpeg.exe` → prepend its directory to PATH.
  3. The `imageio-ffmpeg` wheel's binary → copy it to `ffmpeg.exe` beside itself
     (its real name is versioned, which `ffmpeg` lookups miss) and add to PATH.
"""
from __future__ import annotations

import os
import shutil

from app.core.logging import get_logger

logger = get_logger(__name__)


def ensure_ffmpeg_on_path() -> str | None:
    # An *absolute* hit already on PATH is fine. A relative one (e.g. ".\ffmpeg.exe",
    # which Windows resolves via the current dir) is NOT — a subprocess launched from
    # a different working dir won't find it. So fall through and pin an absolute dir.
    existing = shutil.which("ffmpeg")
    if existing and os.path.isabs(existing):
        return existing

    # backend/ffmpeg.exe — this file is app/core/ffmpeg.py → up two levels = backend/
    backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    bundled = os.path.join(backend_dir, "ffmpeg.exe")
    if os.path.isfile(bundled):
        _prepend_path(os.path.dirname(bundled))  # absolute dir → resolvable anywhere
        logger.info("ffmpeg: using bundled %s", bundled)
        return bundled

    # Fallback: imageio-ffmpeg ships a versioned exe; expose a copy named ffmpeg.exe.
    try:
        import imageio_ffmpeg

        src = imageio_ffmpeg.get_ffmpeg_exe()
        target = os.path.join(os.path.dirname(src), "ffmpeg.exe")
        if not os.path.isfile(target):
            shutil.copyfile(src, target)
        _prepend_path(os.path.dirname(target))
        logger.info("ffmpeg: using imageio-ffmpeg %s", target)
        return target
    except Exception as exc:  # noqa: BLE001 — media deps optional
        logger.warning("ffmpeg not found on PATH and no fallback available: %s", exc)
        return None


def _prepend_path(directory: str) -> None:
    if directory not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = directory + os.pathsep + os.environ.get("PATH", "")
