"""Pure caption/timeline logic — no MoviePy, no I/O, fully testable.

- group_into_phrases: turn word timings into short caption cards (Reels/TikTok style)
- detect_silence_gaps: find dead air (for auto silence-removal on uploaded footage)
- mark_fillers: flag filler words ("um", "يعني", ...) for optional removal

The silence/filler outputs describe an EDIT PLAN. Applying it to real footage
happens in the composer; here we compute *what* to cut, deterministically.
"""
from __future__ import annotations

from typing import Dict, List

from app.domain.ports.media import WordTiming

# Common filler words — English + Egyptian/MSA Arabic.
FILLER_WORDS = {
    "um", "uh", "erm", "hmm", "like", "you know", "basically", "actually", "so",
    "يعني", "اه", "ااه", "امم", "يعنى", "بقى", "كده", "زي", "ماشي",
}


def group_into_phrases(words: List[WordTiming], words_per_phrase: int = 3) -> List[Dict]:
    phrases: List[Dict] = []
    if words_per_phrase < 1:
        words_per_phrase = 1
    for i in range(0, len(words), words_per_phrase):
        chunk = words[i : i + words_per_phrase]
        if not chunk:
            continue
        phrases.append({
            "text": " ".join(w.word for w in chunk).strip(),
            "start": round(chunk[0].start, 3),
            "end": round(chunk[-1].end, 3),
        })
    return phrases


def detect_silence_gaps(words: List[WordTiming], min_gap: float = 0.6) -> List[Dict]:
    """Gaps between consecutive words longer than min_gap = removable silence."""
    gaps: List[Dict] = []
    for a, b in zip(words, words[1:]):
        gap = b.start - a.end
        if gap >= min_gap:
            gaps.append({"start": round(a.end, 3), "end": round(b.start, 3), "duration": round(gap, 3)})
    return gaps


def mark_fillers(words: List[WordTiming], fillers: set | None = None) -> List[int]:
    fillers = {f.lower() for f in (fillers or FILLER_WORDS)}
    out: List[int] = []
    for i, w in enumerate(words):
        token = w.word.strip().lower().strip(".,!؟?،")
        if token in fillers:
            out.append(i)
    return out


def plan_keep_segments(
    words: List[WordTiming], remove_silence: bool, remove_fillers: bool,
    min_gap: float = 0.6, pad: float = 0.05,
) -> List[Dict]:
    """Compute the time ranges to KEEP after removing silence/fillers — the timeline
    a video editor would apply to uploaded footage. Empty list = keep everything."""
    if not words:
        return []
    filler_idx = set(mark_fillers(words)) if remove_fillers else set()
    keep: List[Dict] = []
    for i, w in enumerate(words):
        if i in filler_idx:
            continue
        start = max(0.0, w.start - pad)
        end = w.end + pad
        if keep and (not remove_silence or (w.start - words[i - 1].end) < min_gap) and (i - 1) not in filler_idx:
            keep[-1]["end"] = round(end, 3)  # merge into previous kept range
        else:
            keep.append({"start": round(start, 3), "end": round(end, 3)})
    return keep
