"""Video-track timing math — the one place a cut is allowed to move other clips.

`ripple` re-times every caption / graphic / sfx / broll clip (and every `base.fx`
beat) when the video track changes (trim, delete, reorder). It maps each clip's
OUTPUT time back to SOURCE time through the OLD video track, then forward to a new
output time through the NEW one. Footage that no longer survives takes its layer
clips (and beats) with it.

Boundary convention: clips are half-open on the OUTPUT axis, `[out_start, out_end)`
— an internal cut boundary belongs to the clip that STARTS there, not the one that
ends there. The very last clip is closed on the right so `t == total_duration`
still resolves. Without this, a time sitting exactly on a cut always resolved to
the outgoing piece, which could misattribute (or entirely drop) a clip that starts
right on a cut.

Identity convention: when mapping a time whose OLD piece is at index `i`, if the
NEW track has a value-identical clip (same `src`/`src_start`/`src_end`) at that
SAME index, the time is remapped by carrying its offset within that clip directly
— never by searching the new track for a matching source range. This matters when
the same footage appears more than once on the track (e.g. a replayed hook): a
source-range search can't tell the two copies apart and will always resolve to the
first one, silently moving an unedited clip. The index-identity shortcut is exact;
the source search is only a fallback for positions that genuinely changed.

Pure and deterministic — no I/O, no ffmpeg, no LLM. This generalises
plan_compiler.remap_words from words to every track. See the spec §8.2.
"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional, Tuple

from app.modules.video.timeline import _norm_video, track, video_clips

_EPS = 1e-6
_MIN_LEN = 0.05
_RIPPLED_KINDS = ("caption", "graphic", "sfx", "broll")
_FX_BEAT_KEYS = ("glitch_beats", "shake_beats", "blur_cuts")


def total_duration(vclips: List[Dict]) -> float:
    return round(float(vclips[-1]["out_end"]), 3) if vclips else 0.0


def _locate_out(vclips: List[Dict], t: float) -> Optional[Tuple[int, Dict]]:
    """(index, clip) of the piece whose OUTPUT span contains t, half-open
    [out_start, out_end) except the last clip which is closed on the right.
    None when t lands in no clip."""
    n = len(vclips)
    for i, c in enumerate(vclips):
        lo = c["out_start"] - _EPS
        hi = (c["out_end"] + _EPS) if i == n - 1 else (c["out_end"] - _EPS)
        if lo <= t <= hi:
            return i, c
    return None


def out_to_src(vclips: List[Dict], t: float) -> Optional[Tuple[str, float]]:
    """Output time → (src, source time). None when t falls in no clip.
    See module docstring for the half-open boundary convention."""
    hit = _locate_out(vclips, t)
    if hit is None:
        return None
    _, c = hit
    return c["src"], round(c["src_start"] + (t - c["out_start"]), 4)


def src_to_out(vclips: List[Dict], src: str, st: float) -> Optional[float]:
    """(src, source time) → output time, using the FIRST clip that contains it.
    None when that footage is no longer on the track. Only a fallback path in
    `ripple` — see the identity convention in the module docstring for why an
    unchanged/duplicated clip never relies on this search."""
    for c in vclips:
        if c["src"] == src and c["src_start"] - _EPS <= st <= c["src_end"] + _EPS:
            return round(c["out_start"] + (st - c["src_start"]), 4)
    return None


def _same_footage(a: Dict, b: Dict) -> bool:
    return (a.get("src") == b.get("src")
            and abs(float(a.get("src_start", -1.0)) - float(b.get("src_start", -2.0))) < _EPS
            and abs(float(a.get("src_end", -1.0)) - float(b.get("src_end", -2.0))) < _EPS)


def _remap_via(old_i: int, old_c: Dict, new: List[Dict], t: float) -> Optional[float]:
    """Map output time t (known to sit in OLD clip old_c at index old_i) onto NEW.
    Identity shortcut first (see module docstring); source-range search as fallback."""
    if old_i < len(new) and _same_footage(new[old_i], old_c):
        return round(new[old_i]["out_start"] + (t - old_c["out_start"]), 4)
    src_time = old_c["src_start"] + (t - old_c["out_start"])
    return src_to_out(new, old_c["src"], src_time)


def _remap_point(old: List[Dict], new: List[Dict], t: float) -> Optional[float]:
    hit = _locate_out(old, t)
    if hit is None:
        return None
    old_i, old_c = hit
    return _remap_via(old_i, old_c, new, t)


def _remap_clip_span(old: List[Dict], new: List[Dict], total: float,
                      start_t: float, end_t: float) -> Optional[Tuple[float, float]]:
    """Map a clip's [start, end) through old->new. Handles the common case (both
    ends in the same OLD piece) and the cut-spanning case (end lands one or more
    OLD pieces after start's) by walking the whole chain of intervening pieces and
    checking that every link is still adjacent in NEW — only then is the raw
    mapped end trusted; otherwise the end is re-derived from the clip's own length
    and clamped to the piece it now sits in, so a clip can never balloon across
    footage that didn't stay adjacent (a single unchanged track must still map a
    clip spanning any number of cuts back to itself exactly)."""
    hit_s = _locate_out(old, start_t)
    if hit_s is None:
        return None
    old_i, old_c = hit_s
    ns = _remap_via(old_i, old_c, new, start_t)
    if ns is None:
        return None

    new_pos = _locate_out(new, ns)
    piece_end = new_pos[1]["out_end"] if new_pos else total
    allow_end = piece_end
    length = end_t - start_t

    ne: Optional[float] = None
    hit_e = _locate_out(old, end_t)
    if hit_e is not None:
        old_j, old_c2 = hit_e
        if old_j == old_i:
            ne = _remap_via(old_j, old_c2, new, end_t)
        elif old_j > old_i and new_pos is not None:
            # The clip spans one or more cuts (old_i .. old_j). Trust the mapped
            # end only if EVERY intervening piece survived at the position it
            # would need to be at for the chain to still be unbroken — i.e. new
            # piece new_pos+1 is still old piece old_i+1, new_pos+2 is still
            # old_i+2, and so on through old_j. Any single broken link (a
            # reorder, a deletion, or simply running off the end of the new
            # track) falls through to the clamp below, so a clip can never
            # stretch across footage that didn't stay adjacent.
            chain_ok = True
            for step, k in enumerate(range(old_i + 1, old_j + 1), start=1):
                nk = new_pos[0] + step
                if nk >= len(new) or not _same_footage(new[nk], old[k]):
                    chain_ok = False
                    break
            if chain_ok:
                ne = _remap_via(old_j, old_c2, new, end_t)
                allow_end = new[new_pos[0] + (old_j - old_i)]["out_end"]

    if ne is None or ne <= ns or ne > allow_end + _EPS:
        ne = min(piece_end, ns + length)

    end_val = round(min(total, max(ns + _MIN_LEN, ne)), 3)
    start_val = round(ns, 3)
    if end_val <= start_val:
        # ns sat right at `total` (or the piece had no room) — never let a
        # zero/negative-length clip reach the renderer.
        start_val = round(max(0.0, end_val - _MIN_LEN), 3)
    return start_val, end_val


def _ripple_fx(old: List[Dict], new: List[Dict], fx: Dict, total: float) -> Dict:
    """Re-time base.fx beat lists through the same old->new path as clips. A beat
    whose footage no longer survives is DROPPED, never clamped onto whatever is
    left — clamping is how several unrelated effects used to pile onto one frame."""
    out: Dict = {"progress_bar": bool(fx.get("progress_bar")),
                 "progress_color": str(fx.get("progress_color", "0xFACC15"))}
    for key in _FX_BEAT_KEYS:
        beats = fx.get(key) or []
        new_beats: List[float] = []
        for b in beats:
            nb = _remap_point(old, new, float(b))
            if nb is None:
                continue
            new_beats.append(round(max(0.0, min(total, nb)), 3))
        if new_beats:
            out[key] = sorted(set(new_beats))
    return out


def ripple(timeline: Dict, new_video_clips: List[Dict]) -> Dict:
    """Return a new timeline with `new_video_clips` as its video track and every
    other timed clip (and base.fx beat) re-timed onto it. Never raises; never
    mutates the input."""
    old = video_clips(timeline)
    old_base = timeline.get("base") or {}
    default_src = str(old_base.get("source_video") or "")
    new = _norm_video(new_video_clips, default_src)
    total = total_duration(new)

    out_tracks: List[Dict] = [{"kind": "video", "clips": new}]
    for kind in _RIPPLED_KINDS:
        moved: List[Dict] = []
        for clip in track(timeline, kind):
            start_t = float(clip.get("start", 0.0))
            if clip.get("end") is not None:
                span = _remap_clip_span(old, new, total, start_t, float(clip["end"]))
                if span is None:
                    continue                   # its footage was removed
                c = dict(clip)
                c["start"], c["end"] = span
            else:
                ns = _remap_point(old, new, start_t)
                if ns is None:
                    continue                   # its footage was removed
                c = dict(clip)
                c["start"] = round(ns, 3)
            moved.append(c)
        moved.sort(key=lambda x: x["start"])
        out_tracks.append({"kind": kind, "clips": moved})
    out_tracks.append({"kind": "music", "clips": [dict(m) for m in track(timeline, "music")]})

    new_base = copy.deepcopy(old_base)
    new_base["fx"] = _ripple_fx(old, new, old_base.get("fx") or {}, total)

    order = {"video": 0, "caption": 1, "graphic": 2, "sfx": 3, "music": 4, "broll": 5}
    out_tracks.sort(key=lambda t: order[t["kind"]])
    return {"version": timeline.get("version", 1), "duration": total,
            "base": new_base, "tracks": out_tracks}
