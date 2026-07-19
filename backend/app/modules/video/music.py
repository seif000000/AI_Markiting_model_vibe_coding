"""Background-music beds (moods) for the content-adaptive auto-montage.

Three fully-free, ffmpeg-synthesized beds ship in the repo and are picked by the
content profile so the score fits the clip:
  • calm    – slow Am–F pad         → talk / podcast
  • neutral – soft major pad        → educational
  • upbeat  – pulsing driving bed    → promo / hype

Each is copied into the served `storage/music/` on first use, and REGENERATED with
ffmpeg if the asset is ever missing — so a montage always has the right bed with
nothing to download; everything stays inside the project folder (portable). The user
can drop their own tracks in later.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import Dict, Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.providers.video.composer import _bind_ffmpeg

logger = get_logger(__name__)

# mood -> (filename, ffmpeg [sine inputs], filter_complex producing [a])
_BEDS: Dict[str, Dict] = {
    "calm": {
        "file": "calm_pad.m4a",
        "sines": [220.0, 261.63, 329.63, 174.61],
        "fg": ("[0]volume='if(lt(mod(t,16),8),0.9,0.0)':eval=frame[a0];[1]volume=0.8[a1];"
               "[2]volume='if(lt(mod(t,16),8),0.8,0.0)':eval=frame[a2];"
               "[3]volume='if(lt(mod(t,16),8),0.0,0.9)':eval=frame[a3];"
               "[a0][a1][a2][a3]amix=inputs=4:normalize=1,tremolo=f=0.15:d=0.25,lowpass=f=1100,"
               "aecho=0.8:0.6:70|150:0.35|0.2,afade=t=in:d=2,afade=t=out:st=14:d=2,volume=1.4[a]"),
    },
    "neutral": {
        "file": "neutral.m4a",
        "sines": [130.81, 261.63, 329.63, 392.00],
        "fg": ("[0]volume=0.4[b];[1][2][3]amix=inputs=3:normalize=1,tremolo=f=0.2:d=0.3[ch];"
               "[b][ch]amix=inputs=2:normalize=1,lowpass=f=1500,aecho=0.8:0.5:60:0.3,"
               "afade=t=in:d=1.5,afade=t=out:st=14.5:d=1.5,volume=1.25[a]"),
    },
    "upbeat": {
        "file": "upbeat.m4a",
        "sines": [65.41, 261.63, 329.63, 392.00],
        "fg": ("[0]volume=0.5[b];[1][2][3]amix=inputs=3:normalize=1,tremolo=f=2:d=0.65[ch];"
               "[b][ch]amix=inputs=2:normalize=1,lowpass=f=2600,"
               "afade=t=in:d=1,afade=t=out:st=15:d=1,volume=1.35[a]"),
    },
}
_DEFAULT_MOOD = "calm"


def _starter_dir() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    return os.path.join(root, "assets", "music")


def library_dir() -> str:
    return os.path.join(settings.storage_dir, "music")


def _regenerate(mood: str, dst: str) -> bool:
    """Synthesize a mood's 16s loopable bed with ffmpeg (portable fallback)."""
    spec = _BEDS.get(mood)
    if not spec:
        return False
    _bind_ffmpeg()
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    cmd = [exe, "-hide_banner", "-y"]
    for f in spec["sines"]:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={f}:duration=16"]
    cmd += ["-filter_complex", spec["fg"], "-map", "[a]", "-t", "16",
            "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "128k", dst]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode == 0 and os.path.exists(dst):
            return True
        logger.warning("music '%s' regen failed (%s): %s", mood, proc.returncode, (proc.stderr or "")[-300:])
    except Exception as exc:  # noqa: BLE001
        logger.warning("music '%s' regen error: %s", mood, exc)
    return False


def bed_for_mood(mood: Optional[str]) -> Optional[str]:
    """Return the on-disk path of the bed for `mood`, materializing it if needed.
    Falls back to the calm bed for an unknown mood; None only if it truly can't be
    provided (callers then skip music)."""
    mood = (mood or _DEFAULT_MOOD).lower()
    if mood not in _BEDS:
        mood = _DEFAULT_MOOD
    fname = _BEDS[mood]["file"]
    d = library_dir()
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, fname)
    if os.path.exists(dst):
        return dst
    src = os.path.join(_starter_dir(), fname)
    if os.path.exists(src):
        try:
            shutil.copyfile(src, dst)
            return dst
        except OSError as exc:
            logger.warning("music bed copy failed: %s", exc)
    if _regenerate(mood, dst):
        return dst
    # Last resort: fall back to the calm bed if a different mood couldn't be made.
    if mood != _DEFAULT_MOOD:
        return bed_for_mood(_DEFAULT_MOOD)
    return None


def ensure_default_bed() -> Optional[str]:
    """Back-compat: the calm bed."""
    return bed_for_mood(_DEFAULT_MOOD)
