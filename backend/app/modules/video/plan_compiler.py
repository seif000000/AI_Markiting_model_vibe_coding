"""Plan Compiler — the AI Director's execution layer (deterministic).

Takes an approved Plan (from director.plan_edit) + the Content Map + the source video
and produces the finished-cut inputs the EXISTING renderer already understands:
  1. cut the base to the kept segments in plan order (hook first) via ffmpeg concat,
  2. remap every word's timing onto the new, shorter timeline,
  3. emit the existing timeline recipe (captions + keyword chips + music mood + style).

The LLM never touches this — timing math and pixels live here, guarded by tests.
See docs/superpowers/specs/2026-07-30-ai-director-design.md §8.
"""
from __future__ import annotations

import os
import subprocess
import uuid
from typing import Dict, List, Optional

from app.core.logging import get_logger
from app.domain.ports.media import WordTiming
from app.modules.video.captioning import group_into_phrases
from app.modules.video.timeline import build_timeline
from app.providers.video.composer import _bind_ffmpeg, _pick_encoder

logger = get_logger(__name__)


class CompileError(Exception):
    """Raised when the deterministic cut/concat fails — caller falls back to rule-based."""


def ordered_segments(plan: Dict, content_map: Dict) -> List[Dict]:
    """Kept segments in PLAN order (hook first), each with accumulated output offsets:
    {id, src_start, src_end, out_start, out_end}."""
    segs = {s["id"]: s for s in content_map.get("segments", [])}
    out: List[Dict] = []
    off = 0.0
    for k in plan.get("keep", []):
        s = segs.get(k["segment_id"])
        if not s:
            continue
        dur = float(s["end"]) - float(s["start"])
        out.append({"id": s["id"], "src_start": float(s["start"]), "src_end": float(s["end"]),
                    "out_start": round(off, 3), "out_end": round(off + dur, 3)})
        off += dur
    return out


def remap_words(words: List[Dict], ordered: List[Dict]) -> List[Dict]:
    """Map source-time words onto the cut timeline, emitting them in OUTPUT order
    (hook segment first). Words in no kept segment are dropped."""
    out: List[Dict] = []
    for seg in ordered:
        shift = seg["out_start"] - seg["src_start"]
        for w in words:
            ws, we = float(w["start"]), float(w["end"])
            if ws >= seg["src_start"] and we <= seg["src_end"]:
                out.append({"word": str(w["word"]), "start": round(ws + shift, 3),
                            "end": round(we + shift, 3)})
    return out


def _ffmpeg_cut_concat(ordered: List[Dict], source_video: str, out_path: str) -> str:
    """Cut each kept segment then concat (demuxer) into out_path. Raises CompileError.

    Binds ffmpeg and picks the encoder exactly like every other ffmpeg caller in this
    codebase (composer._bind_ffmpeg / _pick_encoder) — GPU (h264_nvenc) when available,
    CPU (libx264) otherwise — so this cut works on GPU-less hosts too, not just the
    dev machine. Temp per-segment parts + the concat list file are always cleaned up,
    win or lose, so nothing accumulates in the shared cuts directory."""
    _bind_ffmpeg()
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    codec, enc_params = _pick_encoder("high")
    d = os.path.dirname(os.path.abspath(out_path)) or "."
    os.makedirs(d, exist_ok=True)
    parts: List[str] = []
    listfile = None
    try:
        for i, seg in enumerate(ordered):
            part = os.path.join(d, f"_part_{i}_{uuid.uuid4().hex[:6]}.mp4")
            cmd = [exe, "-hide_banner", "-y", "-ss", f'{seg["src_start"]:.3f}',
                   "-to", f'{seg["src_end"]:.3f}', "-i", os.path.abspath(source_video),
                   "-c:v", codec, *enc_params, "-c:a", "aac", "-pix_fmt", "yuv420p",
                   "-movflags", "+faststart", part]
            if subprocess.run(cmd, capture_output=True, text=True).returncode != 0:
                raise CompileError(f"cut failed for segment {seg['id']}")
            parts.append(part)
        listfile = os.path.join(d, f"_cut_{uuid.uuid4().hex[:8]}.txt")
        with open(listfile, "w", encoding="utf-8") as fh:
            for p in parts:
                fh.write(f"file '{os.path.abspath(p)}'\n")
        # `-f mp4` names the OUTPUT muxer explicitly. The caller writes to an atomic-write
        # temp name (`cut_<key>.mp4.part`, see VideoService._prepare_source) and ffmpeg
        # otherwise infers the format from the extension — `.part` is not a format, so the
        # mux failed with "Error initializing the muxer: Invalid argument" and took down
        # EVERY multi-clip render (all reels, and any montage with silence gaps cut).
        cc = [exe, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", listfile,
              "-c", "copy", "-movflags", "+faststart", "-f", "mp4", os.path.abspath(out_path)]
        res = subprocess.run(cc, capture_output=True, text=True)
        if res.returncode != 0:
            # ffmpeg's own words, or this is undebuggable from the logs (it was).
            logger.error("concat failed (rc=%s):\n%s", res.returncode, (res.stderr or "")[-2000:])
            raise CompileError("concat failed")
        return out_path
    finally:
        for p in parts:
            try:
                os.remove(p)
            except OSError:
                pass
        if listfile:
            try:
                os.remove(listfile)
            except OSError:
                pass


def _chips(chip_words: List[str], words: List[Dict]) -> List[Dict]:
    """Turn chip_words into keyword-graphic clips at the (remapped) time each is said."""
    out: List[Dict] = []
    for w in (chip_words or []):
        hit = next((x for x in words if w and w in str(x["word"])), None)
        if hit:
            out.append({"gtype": "keyword", "text": w, "palette": "yellow",
                        "start": round(float(hit["start"]), 3), "end": round(float(hit["start"]) + 1.4, 3),
                        "x": 0.5, "y": 0.24, "width": 0.4, "scale": 1.0,
                        "anim": "pop", "opacity": 1.0, "rotate": 0.0})
    return out


def compile_plan(plan: Dict, content_map: Dict, source_video: str, words: List[Dict],
                 base: Dict, out_dir: str, montage: Optional[Dict] = None) -> Dict:
    """Turn an approved Plan into a timeline whose VIDEO TRACK is the cut. Nothing is
    encoded here — the renderer materialises the cut from the track, so every decision
    stays editable. Returns {timeline, words}; raises CompileError on an empty plan.

    `montage` is the rule-based engine's cue set for THIS cut (SFX, stickers, emotion
    emoji, motion FX, music bed) — the shape `VideoService._plan_full_montage` returns,
    already remapped onto the cut's output time. Pass it and the reel gets the same
    polish the full montage ships with; omit it (the AI Director's approve-plan path)
    and the compile behaves exactly as before. The Plan's own art direction —
    caption_style and music_mood — always outranks the engine's defaults, because the
    Director chose those for this specific reel."""
    ordered = ordered_segments(plan, content_map)
    if not ordered:
        raise CompileError("no kept segments")
    total = ordered[-1]["out_end"]
    reasons = {k["segment_id"]: str(k.get("reason", "")) for k in plan.get("keep", [])}
    video = [{"src": source_video, "src_start": s["src_start"], "src_end": s["src_end"],
              "reason": reasons.get(s["id"], "")} for s in ordered]
    rw = remap_words(words, ordered)
    phrases = group_into_phrases([WordTiming(w["word"], w["start"], w["end"]) for w in rw], 3)

    m = montage or {}
    # The Plan's keyword chips first, then the engine's stickers/emoji — additive, so a
    # reel never loses the Director's chosen chips to the rule-based layer.
    graphics = _chips(plan.get("chip_words"), rw) + list(m.get("graphics") or [])
    sfx = list(m.get("sfx") or [])
    effects = list(base.get("effects") or [])
    for e in (m.get("effects") or []):
        if e not in effects:
            effects.append(e)
    music_mood = plan.get("music_mood") or (m.get("music") or {}).get("mood") or "neutral"
    music_gain = float((m.get("music") or {}).get("gain_db", -20.0))

    timeline = build_timeline(
        source_video=source_video, duration=total,
        base={**base, "source_video": source_video, "duration": total,
              "caption_style": plan.get("caption_style") or m.get("caption_style") or "modern_dark",
              "effects": effects, "fx": dict(m.get("fx") or {})},
        captions=[{"start": p["start"], "end": p["end"], "text": p["text"]} for p in phrases],
        graphics=graphics, sfx=sfx,
        music={"mood": music_mood, "gain_db": music_gain, "enabled": True},
        broll=[], video=video)
    logger.info("compile_plan: %d seg → %.1fs on the video track, %d phrases, %d sfx, %d graphic(s)",
                len(ordered), total, len(phrases), len(sfx), len(graphics))
    return {"timeline": timeline, "words": rw}
