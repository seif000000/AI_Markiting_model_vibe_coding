"""Animated image/sticker overlays — the CapCut/Premiere-style layer.

Composites timed image overlays (logos, stickers, "LIKE 👍 / SHARE" badges, custom
uploads) on top of an already-rendered video, each with a keyframe animation
(pop / slide / fade / shake / bounce) plus position, size, opacity and rotation.

This is a small MoviePy pass that runs AFTER the ffmpeg caption burn: MoviePy handles
transparency + time-varying scale/position/opacity cleanly (which raw ffmpeg overlay
does not), and we still GPU-encode the result via the shared encoder. Best-effort —
a bad overlay can never lose the whole render.

The cue list IS the "timeline JSON" foundation: the frontend preview and this renderer
consume the exact same shape, so what the user arranges is what gets burned.
"""
from __future__ import annotations

import math
import os
from typing import Callable, List, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# Entry/exit animation durations (seconds). Kept short so a 1-2s sticker still animates.
# Exits run FASTER than entrances (Remotion rule #4: ~10 vs ~20 frames).
_IN = float(os.getenv("OVERLAY_IN_SEC", "0.35"))
_OUT = float(os.getenv("OVERLAY_OUT_SEC", "0.22"))
# Anything on screen longer than this gets subtle idle micro-motion (Remotion rule #7).
_IDLE_MIN = float(os.getenv("OVERLAY_IDLE_MIN_SEC", "2.2"))


def _ease_out_back(p: float) -> float:
    """0→1 with a slight overshoot past 1 — the signature 'pop' feel."""
    c1 = 1.70158
    c3 = c1 + 1.0
    p = p - 1.0
    return 1.0 + c3 * p * p * p + c1 * p * p


def _ease_out_cubic(p: float) -> float:
    """0→1, decelerating — the natural 'settle into place' curve (never linear)."""
    p = _clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def _ease_in_cubic(p: float) -> float:
    """0→1, accelerating — used for exits so they leave with intent."""
    p = _clamp01(p)
    return p * p * p


def _clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else v


# ---------------------------------------------------------------------------
# Motion presets — ported from the Remotion motion-graphics principles onto our
# free ffmpeg/MoviePy pass (see docs/SKILLS_LIBRARY.md + the remotion skill):
#   #1 easing always (never linear)   #2 multi-property entrances (scale+move+fade)
#   #4 motion exits, faster than in    #7 idle micro-motion while held.
# Each preset maps LOCAL clip time `lt` (0..dur) → (scale_mul, dx_frac, dy_frac):
#   scale_mul – multiply the base display size (1.0 = as placed)
#   dx_frac/dy_frac – offset the centre, as a fraction of the FRAME w/h
# Opacity fades at the edges are added separately via cross-fade effects (the 3rd
# animated property, so entrances move on scale + position + opacity together).
def _pop(lt: float, dur: float):
    # Entrance: eased scale overshoot + a small upward rise (multi-property).
    if lt < _IN:
        e = _ease_out_back(_clamp01(lt / _IN))
        s = 0.18 + 0.82 * e            # small → overshoot → settle (stays legible)
        dy = 0.045 * (1.0 - e)         # rises up into place as it scales in
        return s, 0.0, dy
    # Exit: quick shrink + slight lift, accelerating out.
    if lt > dur - _OUT:
        e = _ease_in_cubic((lt - (dur - _OUT)) / _OUT)
        return 1.0 - 0.14 * e, 0.0, -0.02 * e
    return 1.0, 0.0, 0.0


def _fade(lt: float, dur: float):
    return 1.0, 0.0, 0.0


def _slide(lt: float, dur: float, axis: str, sign: float, dist: float = 0.16):
    off = 0.0
    s = 1.0
    if lt < _IN:
        e = _ease_out_cubic(lt / _IN)
        off = sign * dist * (1.0 - e)           # eased glide in from offset → 0
        s = 0.94 + 0.06 * e                     # subtle scale-in alongside the move
    elif lt > dur - _OUT:
        e = _ease_in_cubic((lt - (dur - _OUT)) / _OUT)
        off = sign * dist * 0.6 * e             # shorter, accelerating drift out
    return (s, off, 0.0) if axis == "x" else (s, 0.0, off)


def _idle(lt: float, dur: float):
    """Additive sin-wave micro-motion applied ONLY while a clip is held on screen
    (after its entrance, before its exit) and only if it lives longer than _IDLE_MIN.
    Keeps long-lived graphics feeling alive instead of frozen (Remotion rule #7).
    Returns (d_scale, dx_frac, dy_frac) added on top of the preset."""
    if dur <= _IDLE_MIN:
        return 0.0, 0.0, 0.0
    hold_start, hold_end = _IN, dur - _OUT
    if lt <= hold_start or lt >= hold_end:
        return 0.0, 0.0, 0.0
    ph = lt - hold_start
    ds = 0.012 * math.sin(2 * math.pi * 0.18 * ph)          # ±1.2% breathing scale
    dy = 0.006 * math.sin(2 * math.pi * 0.14 * ph + 1.0)    # ±0.6% frame vertical drift
    return ds, 0.0, dy


def _shake(lt: float, dur: float):
    # A small constant horizontal jitter — good for "attention!" stickers.
    return 1.0, 0.008 * math.sin(2 * math.pi * 9.0 * lt), 0.0


def _bounce(lt: float, dur: float):
    # Damped vertical bounce on entry, then settle.
    if lt < 0.9:
        dy = -0.14 * math.exp(-3.2 * lt) * abs(math.cos(2 * math.pi * 1.6 * lt))
        return 1.0, 0.0, dy
    return 1.0, 0.0, 0.0


def _static(lt: float, dur: float):
    return 1.0, 0.0, 0.0


_PRESETS = {
    "pop": _pop,
    "fade": _fade,
    "slide-up": lambda lt, d: _slide(lt, d, "y", +1.0),
    "slide-down": lambda lt, d: _slide(lt, d, "y", -1.0),
    "slide-left": lambda lt, d: _slide(lt, d, "x", +1.0),
    "slide-right": lambda lt, d: _slide(lt, d, "x", -1.0),
    "shake": _shake,
    "bounce": _bounce,
    "none": _static,
}

# Presets that shouldn't hard cut in/out get a gentle cross-fade at the edges.
_FADE_EDGES = {"pop", "fade", "slide-up", "slide-down", "slide-left", "slide-right", "bounce"}


def render_overlays(
    video_path: str,
    cues: List[dict],
    output_path: str,
    *,
    quality: str = "high",
    on_progress: Optional[Callable[[float], None]] = None,
) -> str:
    """Burn animated image overlays onto `video_path`. `cues` items:
        {path, start, end, x, y, width, scale, anim, opacity, rotate}
      x/y      – centre as a fraction of the frame (0..1); default centre/upper-third
      width    – base display width as a fraction of the frame width (e.g. 0.35)
      scale    – extra size multiplier (1.0 = as placed)
      anim     – one of _PRESETS
      opacity  – 0..1 constant multiplier
      rotate   – static degrees
    Best-effort: returns the original video on any failure so a bad sticker can't
    lose the render."""
    from app.providers.video.composer import _bind_ffmpeg, _make_logger, _pick_encoder

    _bind_ffmpeg()
    usable = [c for c in (cues or []) if c.get("path") and os.path.exists(c["path"])][:40]
    if not usable:
        return video_path
    try:
        from moviepy import CompositeVideoClip, ImageClip, VideoFileClip, vfx
    except Exception as exc:  # noqa: BLE001
        logger.warning("moviepy unavailable for overlays (%s); skipping", exc)
        return video_path

    base = None
    try:
        base = VideoFileClip(video_path)
        W, H = base.w, base.h
        dur = base.duration
        layers = [base]

        for c in usable:
            try:
                start = max(0.0, float(c.get("start", 0.0)))
                end = min(dur, float(c.get("end", start + 2.0)))
                cdur = max(0.2, end - start)
                anim = str(c.get("anim", "pop")).lower()
                motion = _PRESETS.get(anim, _pop)
                opacity = max(0.0, min(1.0, float(c.get("opacity", 1.0))))
                rotate = float(c.get("rotate", 0.0))
                cx = float(c.get("x", 0.5))
                cy = float(c.get("y", 0.28))
                width_frac = max(0.03, min(1.5, float(c.get("width", 0.32))))
                extra = max(0.05, min(6.0, float(c.get("scale", 1.0))))

                clip = ImageClip(c["path"])           # PNG alpha preserved (transparent stickers)
                if rotate:
                    clip = clip.rotated(rotate, expand=True)
                img_w, img_h = clip.w, clip.h
                base_scale = (width_frac * W) / max(1, img_w)   # fit to requested display width

                def size_at(lt, _m=motion, _bs=base_scale, _ex=extra, _d=cdur):
                    sm = max(0.02, _m(lt, _d)[0] + _idle(lt, _d)[0])  # preset + idle breathing
                    return _bs * _ex * sm

                def pos_at(lt, _m=motion, _bs=base_scale, _ex=extra, _d=cdur,
                           _iw=img_w, _ih=img_h, _cx=cx, _cy=cy):
                    _, dx, dy = _m(lt, _d)
                    ids, idx, idy = _idle(lt, _d)                     # idle drift on top
                    dx += idx
                    dy += idy
                    s = size_at(lt, _m, _bs, _ex, _d)
                    cw, ch = _iw * s, _ih * s
                    return ((_cx + dx) * W - cw / 2.0, (_cy + dy) * H - ch / 2.0)

                clip = (
                    clip.resized(size_at)
                    .with_position(pos_at)
                    .with_start(start)
                    .with_duration(cdur)
                )
                if opacity < 1.0:
                    clip = clip.with_opacity(opacity)
                if anim in _FADE_EDGES:
                    fin = min(_IN, cdur / 2.0)
                    fout = min(_OUT, cdur / 2.0)
                    clip = clip.with_effects([vfx.CrossFadeIn(fin), vfx.CrossFadeOut(fout)])
                layers.append(clip)
            except Exception as exc:  # noqa: BLE001 — skip a bad cue, keep the rest
                logger.warning("overlay cue skipped (%s): %s", c.get("path"), exc)

        if len(layers) == 1:
            base.close()
            return video_path

        video = CompositeVideoClip(layers, size=(W, H)).with_duration(dur)
        if base.audio is not None:
            video = video.with_audio(base.audio)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        codec, enc_params = _pick_encoder(quality)
        out_fps = int(round(base.fps or 30))
        video.write_videofile(
            output_path, fps=out_fps, codec=codec, audio_codec="aac",
            ffmpeg_params=enc_params + ["-movflags", "+faststart"],
            logger=_make_logger(on_progress),
        )
        base.close()
        logger.info("render_overlays: %d overlay(s) -> %s", len(layers) - 1, output_path)
        return output_path
    except Exception as exc:  # noqa: BLE001 — never lose the render over an overlay
        logger.warning("render_overlays failed (%s); keeping un-overlaid video", exc)
        try:
            if base is not None:
                base.close()
        except Exception:  # noqa: BLE001
            pass
        return video_path
