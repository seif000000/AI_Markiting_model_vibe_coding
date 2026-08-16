"""Video-track timing math — the one place a cut is allowed to move other clips.

`ripple` re-times every caption / graphic / sfx / broll clip when the video track
changes (trim, delete, reorder). It maps each clip's OUTPUT time back to SOURCE time
through the OLD video track, then forward to a new output time through the NEW one.
Footage that no longer survives takes its layer clips with it.

Pure and deterministic — no I/O, no ffmpeg, no LLM. This generalises
plan_compiler.remap_words from words to every track. See the spec §8.2.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app.modules.video.timeline import _norm_video, track, video_clips

_EPS = 1e-6
_RIPPLED_KINDS = ("caption", "graphic", "sfx", "broll")


def total_duration(vclips: List[Dict]) -> float:
    return round(float(vclips[-1]["out_end"]), 3) if vclips else 0.0


def out_to_src(vclips: List[Dict], t: float) -> Optional[Tuple[str, float]]:
    """Output time → (src, source time). None when t falls in no clip."""
    for c in vclips:
        if c["out_start"] - _EPS <= t <= c["out_end"] + _EPS:
            return c["src"], round(c["src_start"] + (t - c["out_start"]), 4)
    return None


def src_to_out(vclips: List[Dict], src: str, st: float) -> Optional[float]:
    """(src, source time) → output time, using the FIRST clip that contains it.
    None when that footage is no longer on the track."""
    for c in vclips:
        if c["src"] == src and c["src_start"] - _EPS <= st <= c["src_end"] + _EPS:
            return round(c["out_start"] + (st - c["src_start"]), 4)
    return None


def _remap_point(old: List[Dict], new: List[Dict], t: float) -> Optional[float]:
    hit = out_to_src(old, t)
    if hit is None:
        return None
    return src_to_out(new, hit[0], hit[1])


def ripple(timeline: Dict, new_video_clips: List[Dict]) -> Dict:
    """Return a new timeline with `new_video_clips` as its video track and every other
    timed clip re-timed onto it. Never raises; never mutates the input."""
    old = video_clips(timeline)
    default_src = str((timeline.get("base") or {}).get("source_video") or "")
    new = _norm_video(new_video_clips, default_src)
    total = total_duration(new)

    out_tracks: List[Dict] = [{"kind": "video", "clips": new}]
    for kind in _RIPPLED_KINDS:
        moved: List[Dict] = []
        for clip in track(timeline, kind):
            ns = _remap_point(old, new, float(clip.get("start", 0.0)))
            if ns is None:
                continue                       # its footage was removed
            c = dict(clip)
            c["start"] = round(ns, 3)
            if clip.get("end") is not None:
                ne = _remap_point(old, new, float(clip["end"]))
                length = float(clip["end"]) - float(clip.get("start", 0.0))
                # A clip spanning a cut boundary can map its end before its start
                # (or nowhere). Keep it whole by re-deriving the end from its length,
                # clamped to the piece it now sits in.
                if ne is None or ne <= ns:
                    piece_end = next((v["out_end"] for v in new
                                      if v["out_start"] - _EPS <= ns <= v["out_end"] + _EPS), total)
                    ne = min(piece_end, ns + length)
                c["end"] = round(min(total, max(ns + 0.05, ne)), 3)
            moved.append(c)
        moved.sort(key=lambda x: x["start"])
        out_tracks.append({"kind": kind, "clips": moved})
    out_tracks.append({"kind": "music", "clips": [dict(m) for m in track(timeline, "music")]})

    order = {"video": 0, "caption": 1, "graphic": 2, "sfx": 3, "music": 4, "broll": 5}
    out_tracks.sort(key=lambda t: order[t["kind"]])
    return {"version": timeline.get("version", 1), "duration": total,
            "base": dict(timeline.get("base") or {}), "tracks": out_tracks}
