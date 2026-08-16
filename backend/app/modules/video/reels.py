"""Reels — pick the windows worth cutting, then let the LLM shape them.

candidate_windows() is 100% deterministic: with no LLM key at all the user still gets
reels, ranked by the salience/emotion signals the understanding pass already produced.
plan_reels() (part 2, later task) only ever RANKS and DECORATES these candidates.
"""
from __future__ import annotations

from typing import Dict, List, Optional

MIN_LEN, MAX_LEN = 15.0, 60.0
_EPS = 1e-6


def _contained(seg: Dict, start: float, end: float) -> bool:
    """True when `seg` lies wholly inside [start, end] (not merely overlapping it).
    A segment straddling a window boundary must never be attributed to that window
    — it would otherwise also qualify for the neighbouring window, silently
    duplicating segment ids across two disjoint-looking windows."""
    return seg["start"] >= start - _EPS and seg["end"] <= end + _EPS


def max_reels_for(duration: float) -> int:
    d = float(duration or 0.0)
    return 0 if d < 60.0 else (2 if d < 180.0 else 4)


def _grow(segs: List[Dict], anchor_idx: int, min_len: float, max_len: float) -> Optional[Dict]:
    """Grow a window outward from an anchor segment until it fits [min_len, max_len]."""
    lo = hi = anchor_idx
    while segs[hi]["end"] - segs[lo]["start"] < min_len:
        grew = False
        if hi + 1 < len(segs) and segs[hi + 1]["end"] - segs[lo]["start"] <= max_len:
            hi += 1
            grew = True
        elif lo > 0 and segs[hi]["end"] - segs[lo - 1]["start"] <= max_len:
            lo -= 1
            grew = True
        if not grew:
            break
    span = segs[hi]["end"] - segs[lo]["start"]
    if span < min_len or span > max_len:
        return None
    ids = [s["id"] for s in segs[lo:hi + 1]]
    score = sum(float(s.get("salience", 0.0)) for s in segs[lo:hi + 1]) / len(ids)
    return {"start": round(segs[lo]["start"], 3), "end": round(segs[hi]["end"], 3),
            "segment_ids": ids, "score": round(score, 4), "source": "highlight"}


def _overlaps(a: Dict, accepted: List[Dict]) -> bool:
    return any(a["start"] < b["end"] and b["start"] < a["end"] for b in accepted)


def _from_chapters(segs: List[Dict], chapters: List[Dict], min_len: float, max_len: float) -> List[Dict]:
    out: List[Dict] = []
    for ch in chapters:
        c_start, c_end = float(ch.get("start", 0.0)), float(ch.get("end", 0.0))
        if c_end <= c_start:
            continue
        # clamp to max_len (keep the front of the chapter) then grow toward
        # min_len if the RAW/clamped chapter span itself is too short.
        start, end = c_start, min(c_end, c_start + max_len)
        if end - start < min_len:
            # too short as-is: grow using the segment covering the chapter as the
            # anchor, same machinery as the highlight path, capped to max_len.
            # _grow only ever admits whole segments (it checks span before adding
            # one), so its own segment_ids can't straddle a boundary the way a
            # naive overlap test below would.
            in_range = [i for i, s in enumerate(segs) if s["start"] < c_end and s["end"] > c_start]
            if not in_range:
                continue
            anchor = in_range[len(in_range) // 2]
            grown = _grow(segs, anchor, min_len, max_len)
            if grown is None:
                continue
            start, end, ids = grown["start"], grown["end"], grown["segment_ids"]
        else:
            # keep only segments fully CONTAINED in [start, end] — a segment that
            # merely overlaps the boundary belongs to neither window, otherwise it
            # would be attributed to this chapter AND the neighbouring one even
            # though the two windows' own [start, end] ranges never overlap.
            kept = [s for s in segs if _contained(s, start, end)]
            if not kept:
                continue
            # re-derive the window's own bounds from what was actually kept so
            # [start, end] and segment_ids can never disagree.
            start, end = kept[0]["start"], kept[-1]["end"]
            ids = [s["id"] for s in kept]
            if end - start < min_len:
                # containment shaved the span below min_len — e.g. the chapter's
                # only content was segments straddling its boundaries. Produce no
                # window rather than a lying (too-short) one.
                continue
        if not ids or end - start > max_len:
            continue
        score = sum(float(s.get("salience", 0.0)) for s in segs if s["id"] in ids)
        score = score / len(ids)
        out.append({"start": round(start, 3), "end": round(end, 3), "segment_ids": ids,
                     "score": round(score, 4), "source": "chapter"})
    return out


def _from_salience(segs: List[Dict], min_len: float, max_len: float) -> List[Dict]:
    order = sorted(range(len(segs)), key=lambda i: float(segs[i].get("salience", 0.0)), reverse=True)
    out: List[Dict] = []
    for idx in order:
        w = _grow(segs, idx, min_len, max_len)
        if w is not None:
            out.append(w)
    return out


def candidate_windows(
    understanding: Dict, *, min_len: float = MIN_LEN, max_len: float = MAX_LEN,
    max_windows: int = 12,
) -> List[Dict]:
    """100% deterministic reel candidates: prefer `story.chapters` when present,
    otherwise grow windows around the highest-salience segments. Never overlap,
    always within [min_len, max_len], sorted by descending score, capped at
    `max_windows`."""
    segs = list((understanding.get("speech") or {}).get("segments") or [])
    if not segs:
        return []
    segs = sorted(segs, key=lambda s: s["start"])

    chapters = list((understanding.get("story") or {}).get("chapters") or [])
    if chapters:
        raw = _from_chapters(segs, chapters, min_len, max_len)
    else:
        raw = _from_salience(segs, min_len, max_len)

    raw.sort(key=lambda w: w["score"], reverse=True)
    accepted: List[Dict] = []
    for w in raw:
        if _overlaps(w, accepted):
            continue
        accepted.append(w)
        if len(accepted) >= max_windows:
            break
    # no-op in practice (the walk above already consumes `raw` score-descending,
    # so `accepted` is already sorted) — kept explicit as a defensive invariant
    # rather than relying on the walk order silently staying that way.
    accepted.sort(key=lambda w: w["score"], reverse=True)
    return accepted
