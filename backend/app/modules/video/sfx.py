"""Sound-effects (SFX) library for the Video Studio timeline.

A tiny, portable library: a **starter pack** ships in the repo (`backend/assets/sfx/`,
synthesized with ffmpeg — 100% free, no licensing) and is copied into the served
storage folder on first use; the user can **upload their own** clips on top. Both
live together under `storage/sfx/` and are served via the existing `/media/` mount,
so the browser can preview them and the renderer can mix them in.
"""
from __future__ import annotations

import os
import shutil
import wave
from typing import List, Optional

from app.core.config import settings
from app.core.errors import BadRequestError
from app.core.logging import get_logger

logger = get_logger(__name__)

_ALLOWED = (".wav", ".mp3", ".m4a", ".aac", ".ogg")

# Friendly Arabic labels for the bundled starter pack (filename stem -> label).
_STARTER_LABELS = {
    "pop": "بوب Pop",
    "click": "كليك Click",
    "ding": "دينج Ding",
    "bell": "جرس Bell",
    "boom": "بوم Boom",
    "whoosh": "ووش Whoosh",
    "riser": "رايزر Riser",
    "swoosh": "سووش Swoosh",
}


def _starter_dir() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    return os.path.join(root, "assets", "sfx")


def library_dir() -> str:
    return os.path.join(settings.storage_dir, "sfx")


def ensure_library() -> str:
    """Make sure storage/sfx exists and holds the starter pack, then return its path."""
    dst = library_dir()
    os.makedirs(dst, exist_ok=True)
    src = _starter_dir()
    if os.path.isdir(src):
        for name in os.listdir(src):
            if name.lower().endswith(_ALLOWED) and not os.path.exists(os.path.join(dst, name)):
                try:
                    shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
                except OSError as exc:
                    logger.warning("sfx starter copy failed (%s): %s", name, exc)
    return dst


def _duration(path: str) -> float:
    """Best-effort clip length in seconds (instant for WAV; 0.5 default otherwise)."""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as w:
                return round(w.getnframes() / float(w.getframerate() or 1), 3)
        except Exception:  # noqa: BLE001
            return 0.5
    return 0.5


def _label(stem: str, builtin: bool) -> str:
    if builtin and stem.lower() in _STARTER_LABELS:
        return _STARTER_LABELS[stem.lower()]
    return stem.replace("_", " ").replace("-", " ").strip().title()


def list_sfx() -> List[dict]:
    """All library clips, starter pack first, each ready for the timeline UI."""
    d = ensure_library()
    starter = set(os.listdir(_starter_dir())) if os.path.isdir(_starter_dir()) else set()
    items: List[dict] = []
    for name in sorted(os.listdir(d)):
        if not name.lower().endswith(_ALLOWED):
            continue
        stem = os.path.splitext(name)[0]
        builtin = name in starter
        items.append({
            "id": name,
            "name": _label(stem, builtin),
            "url": f"/media/sfx/{name}",
            "duration": _duration(os.path.join(d, name)),
            "builtin": builtin,
        })
    # starter pack first (builtin), then user uploads
    items.sort(key=lambda x: (not x["builtin"], x["name"]))
    return items


def save_upload(filename: str, data: bytes) -> dict:
    """Persist an uploaded SFX clip into the library and return its item."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in _ALLOWED:
        raise BadRequestError("Unsupported audio format. Use wav, mp3, m4a, aac or ogg.")
    if not data:
        raise BadRequestError("The uploaded audio is empty.")
    import uuid
    stem = os.path.splitext(os.path.basename(filename))[0][:40] or "sfx"
    safe = "".join(c for c in stem if c.isalnum() or c in " _-").strip() or "sfx"
    dst_name = f"{safe}_{uuid.uuid4().hex[:6]}{ext}"
    d = ensure_library()
    with open(os.path.join(d, dst_name), "wb") as fh:
        fh.write(data)
    return {
        "id": dst_name,
        "name": _label(safe, False),
        "url": f"/media/sfx/{dst_name}",
        "duration": _duration(os.path.join(d, dst_name)),
        "builtin": False,
    }


def resolve(file_id: str) -> Optional[str]:
    """Map a cue's `file` id to an on-disk path, guarding against path traversal."""
    if not file_id:
        return None
    name = os.path.basename(file_id)  # strip any directory component
    path = os.path.join(library_dir(), name)
    return path if os.path.exists(path) else None
