"""Content-adaptive auto-montage planner — the "editor's brain", no LLM required.

Given a clip's word timings, the content PROFILE (analysis.py) and the SEMANTIC cues
(semantics.py), it decides — like a short-form editor would — WHAT goes on screen and
WHEN, tuned to THIS clip's content:
  • keyword pops    – the punchy word from each beat, shown big & yellow (textcards.py)
  • semantic emojis – 🔥 on "نار", 💰 on "فلوس", 👀 on "بص", … each with a matched SFX
  • sound effects   – pop on keywords, a whoosh on each emphasis beat (the zoom punch)
  • CTA sticker     – a "تابعنا" outro on promo/hype clips
  • effects         – smart punch-in zoom on emphasis beats

Density, style, SFX punch and whether CTAs appear all come from the profile params, so
a calm podcast and a hype ad get genuinely different edits. 100% deterministic (no
network/API key). Pure logic (no MoviePy / no I/O) → unit-testable. The service turns
the plan into the overlay/sfx cue shapes the renderers already consume.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from app.modules.video.captioning import FILLER_WORDS

_STOPWORDS = {
    "في", "من", "على", "علي", "عن", "الى", "إلى", "مع", "ال", "اللي", "اللى",
    "ده", "دي", "دا", "هو", "هي", "انا", "أنا", "احنا", "إحنا", "انت", "إنت",
    "انتو", "انتم", "هم", "كان", "يكون", "ان", "أن", "إن", "انه", "إنه", "عشان",
    "علشان", "بس", "و", "يا", "ما", "لا", "مش", "كل", "اي", "أي", "ايه", "إيه",
    "ازاي", "إزاي", "كده", "كدا", "برضو", "خالص", "هنا", "هناك", "بقى", "بقا",
    "لو", "زي", "عند", "بعد", "قبل", "تاني", "شوية", "فيه", "فين", "ليه",
    "معانا", "معاك", "ليك", "ليكم", "له", "لها", "دى", "الي", "او", "أو", "ولا",
    "عشانك", "علشانك", "يعني", "يعنى", "عايز", "عاوز", "هيا", "خلي", "خلى",
}
_STRIP = "،؛.,!؟?:\"'«»()…-—"

# Defaults ≈ the 'educational' profile, so plan_montage still works with no params.
_DEFAULTS = {
    "keyword_palette": "yellow", "keyword_min_spacing": 2.4, "keyword_max": 9,
    "keywords_enabled": True, "sfx_enabled": True, "sfx_gain": 0.8, "whoosh_enabled": True,
    "semantic_enabled": True, "semantic_max": 8, "semantic_min_spacing": 2.2, "semantic_scale": 1.0,
    "cta_stickers": False,
}

# Rotating placement slots for side stickers — off-centre so they never cover the face.
_STICKER_SLOTS = [(0.82, 0.30), (0.18, 0.34), (0.80, 0.60), (0.20, 0.60), (0.83, 0.45)]
_STICKER_ANIMS = ["pop", "bounce", "slide-left", "slide-right", "pop"]


def _norm(token: str) -> str:
    return token.strip().strip(_STRIP).replace("ـ", "")


def _is_number(token: str) -> bool:
    return bool(re.fullmatch(r"[0-9٠-٩]+", token))


def _candidate_score(token: str, gap_after: float, at_phrase_end: bool) -> float:
    n = _norm(token)
    if len(n) < 3 or _is_number(n):
        return 0.0
    if n in _STOPWORDS or n.lower() in FILLER_WORDS:
        return 0.0
    score = float(len(n))
    if gap_after >= 0.35:
        score += 3.0
    if gap_after >= 0.6:
        score += 2.0
    if at_phrase_end:
        score += 1.5
    return score


def _near_beat(t: float, beats: List[float], tol: float = 0.3) -> bool:
    return any(abs(t - b) <= tol for b in beats)


def plan_montage(
    words: List[Dict],
    duration: float,
    *,
    params: Optional[Dict] = None,
    semantic_cues: Optional[List[Dict]] = None,
    beats: Optional[List[float]] = None,
    # legacy kwargs (kept so old callers/tests still work)
    palette: Optional[str] = None,
    min_spacing: Optional[float] = None,
    hold: float = 1.15,
    max_keywords: Optional[int] = None,
    hard_gap: float = 0.6,
) -> Dict:
    """Return a content-adaptive montage plan.

    params:        profile params from analysis.classify()["params"] (density/style/…)
    semantic_cues: hits from semantics.match_cues() (word → emoji sticker + sfx)
    beats:         audio emphasis times (reframe.find_emphasis_beats) — whooshes + pops
                   land on these, the SAME moments the smart-zoom punches in on.
    Returns {"keywords", "stickers", "sfx", "effects"}:
      keywords: {text, start, end, palette, x, y, anim}      (service renders a PNG)
      stickers: {file, start, end, x, y, width, anim, scale} (builtin overlay id)
      sfx:      {file, start, volume}                        (sfx library id)
      effects:  ["smart"]
    """
    p = {**_DEFAULTS, **(params or {})}
    if palette:
        p["keyword_palette"] = palette
    if min_spacing is not None:
        p["keyword_min_spacing"] = min_spacing
    words = [w for w in (words or []) if str(w.get("word", "")).strip()]
    beats = sorted(float(b) for b in (beats or []))
    gain = float(p.get("sfx_gain", 0.8))
    plan: Dict = {"keywords": [], "stickers": [], "sfx": [], "effects": ["smart"]}
    if not words or duration <= 0:
        return plan

    # Keyword pops are RARE accents, not constant clutter: on a talking-head clip a pop
    # on every beat just repeats the caption and looks noisy. Aim ~1 pop / 14s, hard-
    # capped low (≤ keyword_max) — the inline caption karaoke highlight carries the rest.
    if max_keywords is not None:
        kw_max = max_keywords
    else:
        kw_max = max(2, min(int(p.get("keyword_max", 6)), round(duration / 16.0), 6))
    kw_space = max(4.0, float(p.get("keyword_min_spacing", 2.4)))  # ≥4s apart, always
    kw_palette = p.get("keyword_palette", "yellow")

    # ---- 1) keyword pops: best word per beat, spaced out so they don't crowd ----
    if p.get("keywords_enabled", True) and kw_max > 0:
        scored = []
        for i, w in enumerate(words):
            nxt_start = float(words[i + 1]["start"]) if i + 1 < len(words) else duration
            gap_after = nxt_start - float(w.get("end", w.get("start", 0.0)))
            s = _candidate_score(str(w["word"]), gap_after, gap_after >= 0.28)
            if s > 0:
                if beats and _near_beat(float(w["start"]), beats):
                    s += 2.5
                scored.append((s, i, w))
        scored.sort(key=lambda t: (-t[0], t[1]))

        chosen, picks, seen_txt = [], [], set()
        for s, i, w in scored:
            start = max(0.0, float(w["start"]))
            if any(abs(start - t) < kw_space for t in chosen):
                continue
            txt = _norm(str(w["word"])) or str(w["word"]).strip()
            if txt in seen_txt:            # never pop the SAME word twice — reads as a bug
                continue
            chosen.append(start)
            seen_txt.add(txt)
            picks.append((start, w))
            if len(picks) >= kw_max:
                break
        picks.sort(key=lambda t: t[0])

        slots = [0.30, 0.24, 0.34]
        anims = ["pop", "bounce", "pop"]
        for idx, (start, w) in enumerate(picks):
            text = _norm(str(w["word"])) or str(w["word"]).strip()
            pop_start = max(0.0, start - 0.08)
            nxt = picks[idx + 1][0] if idx + 1 < len(picks) else duration
            end = min(duration, min(pop_start + hold, nxt - 0.15) if nxt > pop_start else pop_start + hold)
            if end - pop_start < 0.45:
                end = min(duration, pop_start + 0.6)
            plan["keywords"].append({
                "text": text, "start": round(pop_start, 3), "end": round(end, 3),
                "palette": kw_palette, "x": 0.5, "y": slots[idx % len(slots)],
                "anim": anims[idx % len(anims)],
            })
            if p.get("sfx_enabled", True):
                plan["sfx"].append({"file": "pop.wav", "start": round(pop_start, 3),
                                    "volume": round(0.5 * gain, 2)})

    # ---- 2) semantic emoji stickers + their matched SFX (the editor's instinct) ----
    if p.get("semantic_enabled", True):
        sem_max = min(40, max(int(p.get("semantic_max", 8)), round(duration / 8.0)))
        sem_space = float(p.get("semantic_min_spacing", 2.2))
        sem_scale = float(p.get("semantic_scale", 1.0))
        last_t = -1e9
        n = 0
        for c in (semantic_cues or []):
            start = float(c.get("start", 0.0))
            if start - last_t < sem_space or start >= duration:
                continue
            sx, sy = _STICKER_SLOTS[n % len(_STICKER_SLOTS)]
            plan["stickers"].append({
                "file": f"{c['sticker']}.png",
                "start": round(max(0.0, start - 0.05), 3),
                "end": round(min(duration, float(c.get("end", start + 1.2))), 3),
                "x": sx, "y": sy, "width": round(0.16 * sem_scale, 3),
                "scale": 1.0, "anim": _STICKER_ANIMS[n % len(_STICKER_ANIMS)],
            })
            if p.get("sfx_enabled", True) and c.get("sfx"):
                plan["sfx"].append({"file": f"{c['sfx']}.wav", "start": round(max(0.0, start - 0.03), 3),
                                    "volume": round(0.5 * gain, 2)})
            last_t = start
            n += 1
            if n >= sem_max:
                break

    # ---- 3) whoosh on the punch-in moments (sync with the zoom) ----
    if p.get("sfx_enabled", True) and p.get("whoosh_enabled", True):
        last_whoosh = -10.0
        count = 0
        whoosh_cap = min(40, max(10, round(duration / 12.0)))
        source = beats if beats else [
            float(b["start"]) for a, b in zip(words, words[1:])
            if float(b["start"]) - float(a["end"]) >= hard_gap
        ]
        for t0 in source:
            t = max(0.0, float(t0) - 0.10)
            if t - last_whoosh >= 1.4 and count < whoosh_cap:
                plan["sfx"].append({"file": "whoosh.wav", "start": round(t, 3),
                                    "volume": round(0.5 * gain, 2)})
                last_whoosh = t
                count += 1

    # ---- 4) CTA outro sticker on promo/hype clips ----
    if p.get("cta_stickers") and duration > 5:
        s0 = max(0.0, duration - 2.6)
        plan["stickers"].append({
            "file": "ar_follow.png", "start": round(s0, 3), "end": round(duration, 3),
            "x": 0.5, "y": 0.80, "width": 0.42, "scale": 1.0, "anim": "slide-up",
        })
        if p.get("sfx_enabled", True):
            plan["sfx"].append({"file": "bell.wav", "start": round(s0, 3), "volume": round(0.55 * gain, 2)})

    # De-dupe / sort sfx by time for a clean mix.
    seen, uniq = set(), []
    for c in sorted(plan["sfx"], key=lambda x: x["start"]):
        key = (c["file"], round(c["start"], 2))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    plan["sfx"] = uniq
    return plan
