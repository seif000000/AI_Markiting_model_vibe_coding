"""The editable montage TIMELINE — one structured, persisted source of truth.

The auto-montage engine no longer just renders a throwaway MP4: it writes down EVERY
decision it made as a timeline of tracks + clips (like a Premiere/DaVinci project
file). The human editor loads that timeline, changes anything they want, and the
re-render reads the SAME structure back — so nothing the engine did is ever lost, and
every element is editable.

Shape (JSON, stored on the job as recipe["timeline"]):

    {
      "version": 1,
      "duration": 18.1,
      "base": {                       # the underlying speaker clip + global look
        "source_video": "storage/uploads/…mp4",
        "punch_in": 1.5, "grade": true, "effects": ["smart"],
        "reframe": false, "orientation": "auto", "quality": "high",
        "fx": {"progress_bar": true, "progress_color": "0xFACC15",
                "glitch_beats": [...], "shake_beats": [...], "blur_cuts": [...]}
      },
      "tracks": [
        {"kind": "video",   "clips": [{"src","src_start","src_end","out_start","out_end",
                                        "reason?"}]},
        {"kind": "caption", "clips": [{"start","end","text"}]},
        {"kind": "graphic", "clips": [{"start","end","gtype","text?","file?","path?",
                                        "palette?","x","y","width","scale","anim",
                                        "opacity","rotate"}]},
        {"kind": "sfx",     "clips": [{"start","file","path?","volume"}]},
        {"kind": "music",   "clips": [{"mood","gain_db","enabled"}]},
        {"kind": "broll",   "clips": [{"start","end","path"}]}
      ]
    }

The `video` track is the cut list: each clip maps a slice of the source file
(`src_start`..`src_end`) onto a slice of the OUTPUT timeline (`out_start`..`out_end`).
Output offsets are always recomputed from clip order by `_norm_video` — never trusted
from input — so reordering/trimming clips is all it takes to re-cut. A timeline with no
`video` track (legacy, pre-this-feature) still works: `video_clips()` synthesizes a
single whole-file clip from `base.source_video` + `duration`.

`gtype` ∈ keyword | sticker | lower_third | callout | arrow | circle | chip — tells the
renderer how to (re)build the PNG when the editor changes its text/params.

Everything here is pure/deterministic and defensive: `normalize()` clamps + coerces an
edited timeline from the browser so a malformed clip can never crash the render.
"""
from __future__ import annotations

from typing import Dict, List, Optional

VERSION = 1

_TRACK_KINDS = ("video", "caption", "graphic", "sfx", "music", "broll")
_GTYPES = ("keyword", "sticker", "lower_third", "callout", "arrow", "circle", "chip")
_MIN_CLIP = 0.15


def _f(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


# ---------------------------------------------------------------------------
# Build — the engine writes its plan into a timeline
# ---------------------------------------------------------------------------
def build_timeline(
    *, source_video: str, duration: float, base: Dict,
    captions: List[Dict], graphics: List[Dict], sfx: List[Dict],
    music: Optional[Dict], broll: List[Dict], video: Optional[List[Dict]] = None,
) -> Dict:
    """Assemble the timeline the auto-montage engine produced. Inputs are the same
    lists the render pipeline already builds — we just record them as the project."""
    tracks: List[Dict] = [
        {"kind": "video", "clips": _norm_video(video or [], source_video)},
        {"kind": "caption", "clips": [
            {"start": _f(c.get("start")), "end": _f(c.get("end")),
             "text": str(c.get("text", ""))}
            for c in (captions or [])]},
        {"kind": "graphic", "clips": [dict(g) for g in (graphics or [])]},
        {"kind": "sfx", "clips": [dict(s) for s in (sfx or [])]},
        {"kind": "music", "clips": ([dict(music)] if music else [])},
        {"kind": "broll", "clips": [dict(b) for b in (broll or [])]},
    ]
    return {"version": VERSION, "duration": round(_f(duration), 3),
            "base": dict(base or {}), "tracks": tracks}


# ---------------------------------------------------------------------------
# Normalize — accept an edited timeline from the browser, make it safe to render
# ---------------------------------------------------------------------------
def normalize(raw: Dict) -> Dict:
    """Clamp/coerce an incoming (possibly user-edited) timeline so the renderer can
    trust it. Drops nonsense clips; never raises."""
    raw = raw or {}
    dur = max(0.1, _f(raw.get("duration"), 0.1))
    base = dict(raw.get("base") or {})
    # base scalar hygiene
    base["punch_in"] = _clamp(_f(base.get("punch_in", 1.0), 1.0), 1.0, 3.0)
    base["grade"] = bool(base.get("grade"))
    base["reframe"] = bool(base.get("reframe"))
    base["quality"] = "fast" if str(base.get("quality")) == "fast" else "high"
    base["orientation"] = str(base.get("orientation", "auto")) or "auto"
    base["effects"] = [str(e) for e in (base.get("effects") or []) if str(e).strip()]

    tracks_in = {t.get("kind"): (t.get("clips") or []) for t in (raw.get("tracks") or [])}
    vids = _norm_video(tracks_in.get("video", []), str(base.get("source_video") or ""))
    if vids:
        dur = max(0.1, vids[-1]["out_end"])      # the cut IS the duration

    fx = dict(base.get("fx") or {})
    base["fx"] = _norm_fx(fx, dur)

    out_tracks: List[Dict] = [{"kind": "video", "clips": vids}]
    out_tracks.append({"kind": "caption", "clips": _norm_captions(tracks_in.get("caption", []), dur)})
    out_tracks.append({"kind": "graphic", "clips": _norm_graphics(tracks_in.get("graphic", []), dur)})
    out_tracks.append({"kind": "sfx", "clips": _norm_sfx(tracks_in.get("sfx", []), dur)})
    out_tracks.append({"kind": "music", "clips": _norm_music(tracks_in.get("music", []))})
    out_tracks.append({"kind": "broll", "clips": _norm_broll(tracks_in.get("broll", []), dur)})
    return {"version": VERSION, "duration": round(dur, 3), "base": base, "tracks": out_tracks}


def _norm_fx(fx: Dict, dur: float) -> Dict:
    def _beats(key):
        return sorted({round(_clamp(_f(t), 0.0, dur), 3) for t in (fx.get(key) or [])})
    out = {"progress_bar": bool(fx.get("progress_bar")),
           "progress_color": str(fx.get("progress_color", "0xFACC15"))}
    for k in ("glitch_beats", "shake_beats", "blur_cuts"):
        b = _beats(k)
        if b:
            out[k] = b
    return out


def _norm_video(clips: List[Dict], default_src: str) -> List[Dict]:
    """Video-track clips with output offsets RECOMPUTED from order. Input out_* is
    ignored on purpose — order is the single source of truth for placement."""
    out: List[Dict] = []
    off = 0.0
    for c in (clips or []):
        src = str(c.get("src") or default_src or "").strip()
        if not src:
            continue
        ss = max(0.0, _f(c.get("src_start")))
        se = _f(c.get("src_end"), ss)
        if se - ss < _MIN_CLIP:
            continue
        d = se - ss
        clip = {"src": src, "src_start": round(ss, 3), "src_end": round(se, 3),
                "out_start": round(off, 3), "out_end": round(off + d, 3)}
        if c.get("reason"):
            clip["reason"] = str(c["reason"])[:160]
        out.append(clip)
        off += d
    return out


def _norm_captions(clips: List[Dict], dur: float) -> List[Dict]:
    out = []
    for c in clips:
        text = str(c.get("text", "")).strip()
        if not text:
            continue
        s = _clamp(_f(c.get("start")), 0.0, dur)
        e = _clamp(_f(c.get("end"), s + 1.0), s + 0.1, dur)
        out.append({"start": round(s, 3), "end": round(e, 3), "text": text})
    out.sort(key=lambda x: x["start"])
    return out


def _norm_graphics(clips: List[Dict], dur: float) -> List[Dict]:
    out = []
    for g in clips:
        gtype = str(g.get("gtype", "sticker"))
        if gtype not in _GTYPES:
            gtype = "sticker"
        s = _clamp(_f(g.get("start")), 0.0, dur)
        e = _clamp(_f(g.get("end"), s + 1.5), s + 0.2, dur)
        clip = {
            "gtype": gtype,
            "start": round(s, 3), "end": round(e, 3),
            "x": round(_clamp(_f(g.get("x", 0.5), 0.5), 0.0, 1.0), 4),
            "y": round(_clamp(_f(g.get("y", 0.28), 0.28), 0.0, 1.0), 4),
            "width": round(_clamp(_f(g.get("width", 0.3), 0.3), 0.02, 1.5), 4),
            "scale": round(_clamp(_f(g.get("scale", 1.0), 1.0), 0.05, 6.0), 3),
            "anim": str(g.get("anim", "pop")),
            "opacity": round(_clamp(_f(g.get("opacity", 1.0), 1.0), 0.0, 1.0), 3),
            "rotate": round(_clamp(_f(g.get("rotate", 0.0)), -180.0, 180.0), 2),
        }
        # identity: a resolved on-disk path (stickers/keywords already rendered) and/or
        # the source text+params so the renderer can REBUILD the PNG after an edit.
        for key in ("path", "file", "text", "palette", "accent", "subtitle", "tail", "direction"):
            if g.get(key) not in (None, ""):
                clip[key] = str(g.get(key)) if key != "text" else str(g.get(key))
        if not (clip.get("path") or clip.get("file") or clip.get("text")):
            continue  # nothing to render
        out.append(clip)
    out.sort(key=lambda x: x["start"])
    return out


def _norm_sfx(clips: List[Dict], dur: float) -> List[Dict]:
    out = []
    for c in clips:
        if not (c.get("path") or c.get("file")):
            continue
        clip = {"start": round(_clamp(_f(c.get("start")), 0.0, dur), 3),
                "volume": round(_clamp(_f(c.get("volume", 1.0), 1.0), 0.0, 4.0), 2)}
        for key in ("path", "file"):
            if c.get(key):
                clip[key] = str(c.get(key))
        out.append(clip)
    out.sort(key=lambda x: x["start"])
    return out


def _norm_music(clips: List[Dict]) -> List[Dict]:
    if not clips:
        return []
    m = clips[0]
    return [{"mood": str(m.get("mood", "calm")),
             "gain_db": round(_clamp(_f(m.get("gain_db", -19.0), -19.0), -40.0, 0.0), 1),
             "enabled": bool(m.get("enabled", True)),
             **({"path": str(m["path"])} if m.get("path") else {})}]


def _norm_broll(clips: List[Dict], dur: float) -> List[Dict]:
    out = []
    for b in clips:
        if not b.get("path"):
            continue
        s = _clamp(_f(b.get("start")), 0.0, dur)
        e = _clamp(_f(b.get("end"), s + 1.5), s + 0.3, dur)
        out.append({"start": round(s, 3), "end": round(e, 3), "path": str(b["path"])})
    out.sort(key=lambda x: x["start"])
    return out


# ---------------------------------------------------------------------------
# Accessors — pull each track's clips for the render pipeline
# ---------------------------------------------------------------------------
def track(tl: Dict, kind: str) -> List[Dict]:
    for t in (tl.get("tracks") or []):
        if t.get("kind") == kind:
            return t.get("clips") or []
    return []


def video_clips(tl: Dict) -> List[Dict]:
    """The video track, or a synthetic whole-file clip for legacy timelines that
    have none. Empty only when there is genuinely no source."""
    clips = track(tl, "video")
    if clips:
        return clips
    src = str((tl.get("base") or {}).get("source_video") or "")
    dur = _f(tl.get("duration"), 0.0)
    if not src or dur <= 0:
        return []
    return [{"src": src, "src_start": 0.0, "src_end": round(dur, 3),
             "out_start": 0.0, "out_end": round(dur, 3)}]
