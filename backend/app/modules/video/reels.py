"""Reels — pick the windows worth cutting, then let the LLM shape them.

candidate_windows() is 100% deterministic: with no LLM key at all the user still gets
reels, ranked by the salience/emotion signals the understanding pass already produced.
plan_reels() only ever RANKS and DECORATES these candidates — it can never invent a
segment id, a time, or an out-of-vocabulary enum value; normalize_reel_plan() is the
guard, exactly as director.normalize_plan is for the AI Director. On ANY failure (no
key, timeout, junk JSON, empty result) plan_reels falls back to _fallback_reels(), a
deterministic list built straight from the top candidate windows, so a user with no
LLM key configured still gets real reels.
"""
from __future__ import annotations

import asyncio
from typing import Dict, List, Optional

from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.providers.llm.gateway import get_llm_gateway

logger = get_logger(__name__)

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


# ── LLM layer: rank + decorate the deterministic candidates into reel plans ──
# ONE gateway call gets every candidate window (with its segments' text/salience/
# emotion) and returns a list of finished reel plans: title, which segments to
# keep, the hook, pacing profile, music mood, caption style, emphasis/chip words.
# normalize_reel_plan() is the guard — mirrors director.normalize_plan() exactly:
# the LLM can only pick among REAL segment ids and REAL enum values; anything else
# is dropped or falls back. On any failure plan_reels() falls back to
# _fallback_reels(), built straight from the top candidate windows, so a user with
# no LLM key configured still gets real, usable reels.
_PROFILES = {"educational", "promo", "hype", "talk"}
_MOODS = {"calm", "neutral", "upbeat"}
_STYLES = {"bold_yellow", "modern_dark", "clean_white"}
_HOOK_TYPES = {"spoken", "visual", "text_card"}

_REELS_SYSTEM = (
    "You are an expert Egyptian (colloquial) short-form video editor cutting REELS out of a "
    "longer talking-head video. You get a list of CANDIDATE WINDOWS — each already timed and "
    "scored — with their SEGMENTS (id | start-end | salience 0-1 | emotion | text). For each "
    "window worth turning into a reel, pick the strongest HOOK: the opening beat that stops the "
    "scroll in the first ~2 seconds — spoken by the person, a punchy on-screen text_card, or a "
    "striking visual beat. Then choose the segments to KEEP for a tight cut toward the target "
    "length: drop rambling or weak bits, keep what pays off the hook. Suggest emphasis_words "
    "(words to highlight inline), up to 4 chip_words (big on-screen accents — must be words "
    "actually said), a profile (educational|promo|hype|talk), a music_mood "
    "(calm|neutral|upbeat) and a caption_style (bold_yellow|modern_dark|clean_white). Give each "
    "reel a short punchy Egyptian-colloquial title and a one-line why it works.\n"
    "Return ONLY JSON, no prose:\n"
    '{"reels":[{"title":"...","keep":[{"segment_id":<id>,"reason":"<short>"}],'
    '"hook":{"type":"spoken|visual|text_card","segment_id":<id>,"text":"<short>"},'
    '"target_seconds":<n>,"profile":"...","music_mood":"...","caption_style":"...",'
    '"emphasis_words":["..."],"chip_words":["..."],"why":"<short>"}]}'
)


def normalize_reel_plan(raw: Dict, understanding: Dict) -> Optional[Dict]:
    """Validate/coerce one LLM-proposed reel against the video's REAL segment ids.
    Returns a safe reel dict or None when nothing usable survives (caller falls
    back). Mirrors director.normalize_plan(): drops unknown/duplicate segment ids
    (order preserved), forces the hook's segment to the front of keep, falls back
    unknown enum values to their defaults, caps list lengths, clamps target_seconds
    to [MIN_LEN, MAX_LEN]."""
    if not isinstance(raw, dict):
        return None
    valid_ids = {s["id"] for s in (understanding.get("speech") or {}).get("segments") or []}

    keep_raw = raw.get("keep")
    keep_raw = keep_raw if isinstance(keep_raw, list) else []
    seen, keep = set(), []
    for item in keep_raw:
        if not isinstance(item, dict):
            continue
        try:
            sid = int(item.get("segment_id"))
        except (TypeError, ValueError):
            continue
        if sid in valid_ids and sid not in seen:
            seen.add(sid)
            keep.append({"segment_id": sid, "reason": str(item.get("reason", ""))[:120]})

    hook_raw = raw.get("hook") if isinstance(raw.get("hook"), dict) else {}
    try:
        hook_sid = int(hook_raw.get("segment_id"))
    except (TypeError, ValueError):
        hook_sid = None
    if hook_sid in valid_ids:
        keep = [k for k in keep if k["segment_id"] != hook_sid]
        keep.insert(0, {"segment_id": hook_sid, "reason": "hook"})
    if not keep:
        return None

    hook_type = str(hook_raw.get("type", "")).strip().lower()
    if hook_type not in _HOOK_TYPES:
        hook_type = "spoken"

    profile = str(raw.get("profile", "")).strip().lower()
    mood = str(raw.get("music_mood", "")).strip().lower()
    style = str(raw.get("caption_style", "")).strip().lower()
    try:
        target = float(raw.get("target_seconds"))
    except (TypeError, ValueError):
        target = MIN_LEN
    target = max(MIN_LEN, min(MAX_LEN, target))

    emphasis_raw = raw.get("emphasis_words")
    emphasis_raw = emphasis_raw if isinstance(emphasis_raw, list) else []
    chip_raw = raw.get("chip_words")
    chip_raw = chip_raw if isinstance(chip_raw, list) else []

    return {
        "title": str(raw.get("title", ""))[:120],
        "keep": keep,
        "hook": {
            "type": hook_type,
            "segment_id": keep[0]["segment_id"],
            "text": str(hook_raw.get("text", ""))[:200],
        },
        "target_seconds": round(target, 1),
        "profile": profile if profile in _PROFILES else "talk",
        "music_mood": mood if mood in _MOODS else "neutral",
        "caption_style": style if style in _STYLES else "bold_yellow",
        "emphasis_words": [str(w).strip() for w in emphasis_raw][:12],
        "chip_words": [str(w).strip() for w in chip_raw if str(w).strip()][:4],
        "why": str(raw.get("why", ""))[:300],
    }


def _fallback_reels(understanding: Dict, max_reels: int) -> List[Dict]:
    """Deterministic reels straight from the top candidate windows — the guaranteed
    floor when the LLM is unavailable, dead, times out, or returns junk. Each reel
    keeps every segment of its window and hooks (spoken) on the window's
    highest-salience segment. Never raises; returns [] only when there are no
    candidates at all."""
    n = max(0, int(max_reels or 0))
    if n == 0:
        return []
    windows = candidate_windows(understanding, max_windows=n)
    segs_by_id = {s["id"]: s for s in (understanding.get("speech") or {}).get("segments") or []}
    out: List[Dict] = []
    for w in windows[:n]:
        ids = w["segment_ids"]
        if not ids:
            continue
        hook_id = max(ids, key=lambda i: float(segs_by_id.get(i, {}).get("salience", 0.0)))
        keep = [{"segment_id": hook_id, "reason": "hook"}]
        keep += [{"segment_id": i, "reason": ""} for i in ids if i != hook_id]
        out.append({
            "title": "",
            "keep": keep,
            "hook": {"type": "spoken", "segment_id": hook_id, "text": ""},
            "target_seconds": round(max(MIN_LEN, min(MAX_LEN, w["end"] - w["start"])), 1),
            "profile": "talk",
            "music_mood": "neutral",
            "caption_style": "bold_yellow",
            "emphasis_words": [],
            "chip_words": [],
            "why": "fallback: top-salience window",
        })
    return out


async def plan_reels(
    understanding: Dict, goal: str, max_reels: int, *, timeout: float = 30.0
) -> List[Dict]:
    """One LLM call that ranks/decorates the deterministic candidate windows into
    finished reel plans. Never raises: on no key, timeout, junk JSON, or an empty
    normalized result it falls back to _fallback_reels() — real reels built from the
    top candidates — so a user with no LLM key configured still gets reels. Never
    returns an empty list when candidates exist."""
    windows = candidate_windows(understanding)
    if not windows:
        return []
    n = max(0, int(max_reels or 0))
    if n == 0:
        # Legitimate empty return, NOT a failure path: max_reels_for(<60s) is 0 by
        # design, so a short video correctly gets zero reels even though candidate
        # windows exist. Every OTHER empty/exception route below falls back instead.
        return []
    segs_by_id = {s["id"]: s for s in (understanding.get("speech") or {}).get("segments") or []}

    menu = []
    for wi, w in enumerate(windows):
        lines = "\n".join(
            f'  {sid} | {segs_by_id[sid]["start"]:.1f}-{segs_by_id[sid]["end"]:.1f} | '
            f'sal {float(segs_by_id[sid].get("salience", 0.0)):.2f} | '
            f'{segs_by_id[sid].get("emotion", "neutral")} | {segs_by_id[sid].get("text", "")}'
            for sid in w["segment_ids"] if sid in segs_by_id
        )
        menu.append(
            f'WINDOW {wi}: {w["start"]:.1f}-{w["end"]:.1f}s (score {w["score"]:.2f}, {w["source"]})\n{lines}'
        )
    user = (
        f"GOAL: {goal or '(none — pick the strongest reels)'}\n"
        f"MAX REELS: {n}\n\nCANDIDATE WINDOWS:\n\n" + "\n\n".join(menu)
    )

    try:
        res = await asyncio.wait_for(
            get_llm_gateway().prompt(user, system=_REELS_SYSTEM, temperature=0.4),
            timeout=timeout,
        )
        data = extract_json(getattr(res, "text", ""), default={}) or {}
        raw_reels = data.get("reels") if isinstance(data, dict) else None
        raw_reels = raw_reels if isinstance(raw_reels, list) else []

        out: List[Dict] = []
        for r in raw_reels[:n]:
            plan = normalize_reel_plan(r, understanding)
            if plan:
                out.append(plan)
    except Exception as exc:  # noqa: BLE001 — no key / timeout / provider error / wrong-shaped JSON
        logger.info("plan_reels skipped (%s), falling back to top candidates", exc)
        return _fallback_reels(understanding, n)

    if not out:
        logger.info("plan_reels: LLM returned no usable reels, falling back to top candidates")
        return _fallback_reels(understanding, n)
    logger.info("plan_reels: %d reel(s) from the LLM", len(out))
    return out[:n]
