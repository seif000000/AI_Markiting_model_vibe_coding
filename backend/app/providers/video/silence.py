"""Silence / dead-air auto-cut.

The "make it feel edited" feature: detect the long silent gaps in an uploaded clip
and remove them, tightening the pace like a human editor would. We do it as the
FIRST step of the caption-upload flow — BEFORE transcription — which sidesteps the
hard part: because Whisper then runs on the already-trimmed audio, every caption
timing lands on the new timeline automatically, with zero re-mapping.

The cut itself uses ffmpeg's `select`/`aselect` + `setpts`/`asetpts` — the standard,
reliable way to keep only chosen time ranges and renumber timestamps so audio and
video stay in perfect sync (no drift, no desync). Everything is BEST-EFFORT: any
detection or encode problem returns the original clip untouched, so a render can
never fail because of silence-cutting.
"""
from __future__ import annotations

import os
import subprocess
from typing import List, Optional, Tuple

from app.core.logging import get_logger
from app.providers.video.composer import _bind_ffmpeg, _pick_encoder
from app.providers.video.reframe import _load_audio_envelope

logger = get_logger(__name__)

# tunables (env-overridable)
_MIN_SILENCE = float(os.getenv("SILENCE_MIN_SEC", "0.55"))   # only cut gaps >= this
_PAD = float(os.getenv("SILENCE_PAD_SEC", "0.12"))           # breathing room kept each side
_MIN_TOTAL_CUT = float(os.getenv("SILENCE_MIN_TOTAL", "0.4"))  # skip if we'd remove less
_KEEP_FLOOR = float(os.getenv("SILENCE_KEEP_FLOOR", "0.35"))   # never keep < 35% of the clip


def detect_keep_segments(
    path: str, *, min_silence: float = _MIN_SILENCE, pad: float = _PAD
) -> Optional[Tuple[List[Tuple[float, float]], float, float]]:
    """Return (keep_segments, duration, removed_seconds) or None if nothing worth cutting.

    keep_segments is a list of (start, end) to KEEP (the complement of long silences).
    The threshold adapts to the clip's own loudness, so it works for quiet and loud
    recordings alike.
    """
    _bind_ffmpeg()  # ensure FFMPEG_BINARY is set before the envelope decode
    env = _load_audio_envelope(path, hop_s=0.05)
    if not env:
        return None
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    rms, hop = env
    a = np.asarray(rms, dtype=np.float32)
    if a.size < 20:
        return None
    duration = a.size * hop

    # Adaptive threshold between the noise floor and the speech level.
    floor = float(np.percentile(a, 10))
    peak = float(np.percentile(a, 90))
    thr = floor + 0.18 * max(1e-6, peak - floor)
    voiced = a >= thr

    # Collect long silent runs → these become cuts (shrunk by pad on each side so we
    # don't clip the speech onset/offset around them).
    cuts: List[Tuple[float, float]] = []
    run_start: Optional[int] = None
    for i in range(a.size + 1):
        is_sil = i < a.size and not bool(voiced[i])
        if is_sil and run_start is None:
            run_start = i
        elif not is_sil and run_start is not None:
            s, e = run_start * hop, i * hop
            if e - s >= min_silence:
                cs, ce = s + pad, e - pad
                if ce > cs:
                    cuts.append((cs, ce))
            run_start = None

    if not cuts:
        return None

    # Keep = complement of the cuts over [0, duration].
    keep: List[Tuple[float, float]] = []
    cur = 0.0
    for s, e in cuts:
        if s > cur + 0.01:
            keep.append((cur, s))
        cur = max(cur, e)
    if cur < duration - 0.01:
        keep.append((cur, duration))

    keep = [(round(s, 3), round(e, 3)) for s, e in keep if e - s > 0.05]
    if not keep:
        return None
    kept = sum(e - s for s, e in keep)
    removed = duration - kept
    # Guard rails: don't bother for trivial savings, and never gut the clip if the
    # detector misfired (e.g. a very quiet speaker read as all-silence).
    if removed < _MIN_TOTAL_CUT or kept < _KEEP_FLOOR * duration:
        return None
    return keep, round(duration, 3), round(removed, 3)


def trim_silence(src_path: str, out_path: str, *, quality: str = "high") -> Tuple[str, float]:
    """Cut dead air out of `src_path` → `out_path`. Returns (path, removed_seconds).

    On anything unexpected (or nothing to cut) returns (src_path, 0.0) so the caller
    just proceeds with the original video.
    """
    try:
        det = detect_keep_segments(src_path)
    except Exception as exc:  # noqa: BLE001
        logger.info("silence: detection failed (%s)", exc)
        return src_path, 0.0
    if not det:
        return src_path, 0.0
    keep, duration, removed = det

    _bind_ffmpeg()
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    codec, params = _pick_encoder(quality)
    # sum of between(t,s,e) selects any frame whose timestamp is inside a kept range;
    # setpts/asetpts renumber so the kept pieces butt together, A/V locked in step.
    sel = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in keep)
    vf = f"select='{sel}',setpts=N/FRAME_RATE/TB"
    af = f"aselect='{sel}',asetpts=N/SR/TB"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    cmd = [
        exe, "-hide_banner", "-y", "-i", os.path.abspath(src_path),
        "-vf", vf, "-af", af,
        "-c:v", codec, *params,
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", os.path.abspath(out_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except Exception as exc:  # noqa: BLE001
        logger.warning("silence: ffmpeg trim failed to launch (%s)", exc)
        return src_path, 0.0
    if proc.returncode != 0 or not os.path.exists(out_path):
        logger.warning("silence: trim failed (%s); keeping original\n%s",
                       proc.returncode, (proc.stderr or "")[-600:])
        return src_path, 0.0
    logger.info("silence: removed %.1fs of dead air (%d keep-segments) -> %s",
                removed, len(keep), out_path)
    return out_path, removed
