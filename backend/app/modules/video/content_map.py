"""Content Map — the AI Director's perception layer (deterministic, free).

Turns the transcript's word timings + the existing offline analysis (vision scenes,
highlight salience, on-screen emotion, audio beats) into a COMPACT segment menu that
the LLM can read and choose from — one row per "idea", not a raw word dump. The LLM
never sees pixels; it sees this map and decides which segments to keep, the hook, etc.

Pure/deterministic and degrades gracefully: with no vision/beats it still returns the
segments, just with neutral salience/emotion. See docs/superpowers/specs/2026-07-30-ai-director-design.md.
"""
from __future__ import annotations

from typing import Dict, List, Optional

_SENT_END = "؟!?.،"


def segment_words(words: List[Dict], max_segments: int = 120, min_pause: float = 0.6) -> List[Dict]:
    """Group timed words into coarse 'idea' segments on sentence-ends / pauses.

    Each returned item = {"start", "end", "text", "word_idxs"}. Splits after a word
    that ends a sentence OR when the gap to the next word ≥ min_pause; tiny fragments
    (<0.8s) merge into the previous segment; the count is hard-capped at max_segments
    by repeatedly merging the pair with the smallest inter-segment gap.
    """
    ws = [w for w in (words or []) if str(w.get("word", "")).strip()]
    if not ws:
        return []
    segs: List[List[int]] = []
    cur: List[int] = []
    for i, w in enumerate(ws):
        cur.append(i)
        end_here = str(w["word"]).rstrip()[-1:] in _SENT_END
        gap = (float(ws[i + 1]["start"]) - float(w["end"])) if i + 1 < len(ws) else 1e9
        if end_here or gap >= min_pause:
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    # merge tiny fragments (<0.8s) into the previous segment
    merged: List[List[int]] = []
    for idxs in segs:
        dur = float(ws[idxs[-1]]["end"]) - float(ws[idxs[0]]["start"])
        if merged and dur < 0.8:
            merged[-1].extend(idxs)
        else:
            merged.append(idxs)
    # cap count: repeatedly merge the pair with the smallest inter-gap
    while len(merged) > max_segments:
        gaps = [float(ws[merged[i + 1][0]]["start"]) - float(ws[merged[i][-1]]["end"])
                for i in range(len(merged) - 1)]
        j = gaps.index(min(gaps))
        merged[j].extend(merged[j + 1])
        del merged[j + 1]
    return [{"start": float(ws[idxs[0]]["start"]), "end": float(ws[idxs[-1]]["end"]),
             "text": " ".join(str(ws[k]["word"]).strip() for k in idxs).strip(),
             "word_idxs": idxs} for idxs in merged]


def build_content_map(
    words: List[Dict], duration: float, language: str = "ar", *,
    scenes: Optional[List[float]] = None,
    highlights: Optional[List[Dict]] = None,
    emotions: Optional[List[Dict]] = None,
    beats: Optional[List[float]] = None,
    max_segments: int = 120,
) -> Dict:
    """Compact, LLM-ready map: {duration, language, segments:[{id,start,end,text,
    salience(0..1),scene_id,emotion,on_beat}]}. Enrichment sources are all optional
    (they come from the existing vision/analysis passes) — absent ones degrade to
    salience 0 / emotion 'neutral' / on_beat False.
    """
    segs = segment_words(words, max_segments=max_segments)
    scenes = sorted(float(s) for s in (scenes or []))
    beats = [float(b) for b in (beats or [])]
    hl = [{"t": float(h["t"]), "score": float(h["score"])} for h in (highlights or [])]
    max_score = max((h["score"] for h in hl), default=0.0) or 1.0
    emos = [{"t": float(e["t"]), "emotion": str(e.get("emotion", "neutral"))} for e in (emotions or [])]
    out: List[Dict] = []
    for i, s in enumerate(segs):
        a, b = s["start"], s["end"]
        mid = (a + b) / 2.0
        in_win = [h["score"] for h in hl if a <= h["t"] <= b]
        emo = min((e for e in emos if a <= e["t"] <= b),
                  key=lambda e: abs(e["t"] - mid), default=None)
        out.append({
            "id": i, "start": round(a, 3), "end": round(b, 3), "text": s["text"],
            "salience": round((max(in_win) / max_score) if in_win else 0.0, 3),
            "scene_id": sum(1 for c in scenes if c <= mid),
            "emotion": emo["emotion"] if emo else "neutral",
            "on_beat": any(a <= bt <= b for bt in beats),
        })
    return {"duration": round(float(duration), 3), "language": language, "segments": out}
