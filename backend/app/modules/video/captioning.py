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


_SENTENCE_END = tuple(".؟!?…")
_CLAUSE_END = tuple("،؛,:")


def _mk_phrase(chunk: List[WordTiming]) -> Dict:
    return {
        "text": " ".join(w.word for w in chunk).strip(),
        "start": round(chunk[0].start, 3),
        "end": round(chunk[-1].end, 3),
        # Per-word timings kept so the renderer can karaoke-highlight each word as
        # it's spoken (the ASS \kf sweep). Empty-safe for callers that ignore it.
        "words": [
            {"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3)}
            for w in chunk
        ],
    }


def segment_captions(
    words: List[WordTiming],
    *,
    max_words: int = 5,
    max_chars: int = 42,
    max_dur: float = 2.6,
    min_dur: float = 0.5,
    gap_split: float = 0.35,
) -> List[Dict]:
    """Reels/TikTok-grade caption segmentation.

    Splits on the strongest available cue in priority order: sentence punctuation →
    a speech pause (word gap) → length limits (words/chars/duration). This keeps
    phrases semantically whole and readable instead of chopping blindly every N
    words. Single-word orphans are merged back so no caption is one lonely word.
    """
    if not words:
        return []
    segs: List[List[WordTiming]] = []
    cur: List[WordTiming] = []
    for w in words:
        if cur:
            gap = w.start - cur[-1].end
            chars = sum(len(x.word) + 1 for x in cur) + len(w.word)
            dur = w.end - cur[0].start
            prev = cur[-1].word.rstrip()
            hard = prev.endswith(_SENTENCE_END)
            soft = (
                gap >= gap_split
                or len(cur) >= max_words
                or chars > max_chars
                or dur > max_dur
                or prev.endswith(_CLAUSE_END)
            )
            if hard or soft:
                segs.append(cur)
                cur = []
        cur.append(w)
    if cur:
        segs.append(cur)

    # Merge one-word orphans / too-short flashes into the shorter neighbour so no
    # caption is a single lonely word or blinks past faster than it can be read.
    i = 0
    while i < len(segs):
        seg = segs[i]
        too_short = (seg[-1].end - seg[0].start) < min_dur
        orphan = len(seg) == 1
        if (orphan or too_short) and len(segs) > 1:
            prev_len = len(segs[i - 1]) if i > 0 else 1e9
            next_len = len(segs[i + 1]) if i + 1 < len(segs) else 1e9
            if i > 0 and prev_len <= next_len:
                segs[i - 1] = segs[i - 1] + seg
                segs.pop(i)
                continue
            if i + 1 < len(segs):
                segs[i + 1] = seg + segs[i + 1]
                segs.pop(i)
                continue
        i += 1

    return [_mk_phrase(s) for s in segs]


def group_into_phrases(words: List[WordTiming], words_per_phrase: int = 3) -> List[Dict]:
    """Backwards-compatible entry point. Now delegates to the smart segmenter, using
    words_per_phrase as the max-words cap (kept for callers/tests that pass it)."""
    return segment_captions(words, max_words=max(1, words_per_phrase + 2))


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
