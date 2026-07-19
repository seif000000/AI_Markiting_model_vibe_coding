"""Semantic cue matching — the "20-year-editor instinct".

A professional editor doesn't drop the same sticker everywhere; they hear a WORD and
reach for the matching thing: "نار" → 🔥 + a boom, "فلوس" → 💰 + a cash ding, "بص" →
👀 + a swoosh. This module encodes that instinct as a deterministic map from Egyptian/
Arabic (and some English) trigger words to a matching emoji sticker + sound effect.

It's pure text logic (no LLM, no I/O) so it runs free on any machine and is unit-
testable; the LLM Director can enrich it when a key is present. The planner takes the
hits it returns, tastes them down to a tasteful density per the content profile, and
turns them into overlay + SFX cues the existing renderers consume.

Every sticker id below exists in the overlay starter pack (see modules/video/overlays)
and every sfx id in the SFX starter pack (see modules/video/sfx).
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

# ── Arabic normalisation ────────────────────────────────────────────────────
_TASHKEEL = re.compile(r"[ً-ْٰـ]")   # harakat + tatweel
_STRIP = "،؛.,!؟?:\"'«»()…-—[]{}"
# leading proclitics we peel to reach the stem: و ف ب ك ل + بال/لل/ال + بت/هـ/بي/حـ
_PROCLITICS = ("وال", "فال", "بال", "لل", "ال", "و", "ف", "ب", "ك", "ل", "بت", "هت", "بي", "ح")


def _norm(word: str) -> str:
    w = _TASHKEEL.sub("", (word or "").strip().strip(_STRIP))
    w = (w.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
           .replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))
    return w


def _variants(word: str) -> List[str]:
    """The normalised token plus a few de-affixed stems, so 'والنار'/'بالفلوس' still
    match 'نار'/'فلوس'. Cheap and good enough for spoken-word matching."""
    n = _norm(word)
    out = {n}
    for p in _PROCLITICS:
        if n.startswith(p) and len(n) - len(p) >= 2:
            out.add(n[len(p):])
    # common plural/suffix trims
    for suf in ("وا", "ين", "ها", "هم", "نا", "ك", "ه"):
        if n.endswith(suf) and len(n) - len(suf) >= 3:
            out.add(n[: -len(suf)])
    return list(out)


# ── The instinct map ────────────────────────────────────────────────────────
# Ordered by priority: earlier rules win when a word could match several. Each rule is
# (trigger_stems, emoji_sticker_id, sfx_id). Stems are already in normalised form.
_RULES: List[Dict] = [
    {"key": "fire", "sfx": "boom",
     "t": {"نار", "جامد", "خطير", "رهيب", "هايل", "خرافي", "اسطوري", "وحش", "تحفه", "قوي", "ناار", "جااامد"}},
    {"key": "money", "sfx": "ding",
     "t": {"فلوس", "سعر", "مجانا", "ببلاش", "خصم", "عرض", "عروض", "اوفر", "وفر", "رخيص",
           "بكام", "جنيه", "دولار", "اطلب", "اشتري", "كاش", "مبلغ", "تكلفه", "بسعر"}},
    {"key": "mindblown", "sfx": "boom",
     "t": {"مستحيل", "متتخيلش", "صدمه", "هتتصدم", "متصدقش", "هتنبهر", "مذهل", "مفاجاه", "صادم"}},
    {"key": "eyes", "sfx": "swoosh",
     "t": {"بص", "شوف", "تخيل", "ركز", "انتبه", "شايف", "لاحظ", "بصو", "شوفو", "خليبالك"}},
    {"key": "warning", "sfx": "riser",
     "t": {"خطر", "احذر", "حذاري", "متعملش", "غلط", "مشكله", "خساره", "بلاش", "احترس", "تجنب"}},
    {"key": "idea", "sfx": "ding",
     "t": {"فكره", "الحل", "معلومه", "نصيحه", "تريك", "سر", "سيكرت", "طريقه", "خطوه", "الخطوه", "حيله"}},
    {"key": "money", "sfx": "ding",  # promo/urgency money-adjacent
     "t": {"هديه", "مكسب", "ربح", "توفير"}},
    {"key": "bell", "sfx": "bell",
     "t": {"اشترك", "تابع", "تابعنا", "تابعني", "فعل", "الجرس", "سبسكرايب", "اشتركوا", "تابعوا"}},
    {"key": "like", "sfx": "pop",
     "t": {"لايك", "لايكات", "شير", "اعجاب", "شيرها"}},
    {"key": "party", "sfx": "bell",
     "t": {"مبروك", "احتفال", "فرحه", "عيد", "نجحت", "نجاح", "فزت", "مبسوط"}},
    {"key": "muscle", "sfx": "boom",
     "t": {"قوه", "اقدر", "تقدر", "هدف", "طموح", "اصر", "تحدي", "انجاز", "عزيمه", "اصرار"}},
    {"key": "star", "sfx": "ding",
     "t": {"افضل", "احسن", "ممتاز", "الاحسن", "الافضل", "الاول", "جوده", "احترافي", "متميز"}},
    {"key": "hundred", "sfx": "ding",
     "t": {"ميه", "مظبوط", "بالظبط", "مضمون", "يقين", "دقيق", "بالتفصيل", "كامل"}},
    {"key": "laugh", "sfx": "pop",
     "t": {"ههه", "هههه", "ضحك", "نكته", "هزار", "كوميدي", "تموت", "بجد"}},
    {"key": "love", "sfx": "pop",
     "t": {"بحب", "حب", "جميل", "حلو", "يجنن", "رائع", "روعه", "عشق"}},
    {"key": "rocket", "sfx": "whoosh",
     "t": {"انطلق", "نمو", "طور", "تطور", "مستقبل", "صاروخ", "طيران", "اسرع"}},
    {"key": "clock", "sfx": "click",
     "t": {"دلوقتي", "فورا", "النهارده", "لفتره", "محدوده", "استعجل", "بسرعه", "الوقت", "متاخر"}},
    {"key": "check", "sfx": "ding",
     "t": {"صح", "ايوه", "تمام", "خلاص", "اتفقنا", "اكيد", "بالتاكيد", "طبعا"}},
]

# Flatten to a lookup: stem -> (sticker, sfx, rule_index) with earliest rule winning.
_LOOKUP: Dict[str, tuple] = {}
for _i, _r in enumerate(_RULES):
    for _stem in _r["t"]:
        _LOOKUP.setdefault(_norm(_stem), (_r["key"], _r["sfx"], _i))


def match_word(word: str) -> Optional[tuple]:
    """Return (sticker_id, sfx_id, priority) for a word, or None. Tries de-affixed
    variants so prefixed/suffixed Egyptian forms still match."""
    best = None
    for v in _variants(word):
        hit = _LOOKUP.get(v)
        if hit and (best is None or hit[2] < best[2]):
            best = hit
    return best


def match_cues(
    words: List[Dict], *, min_spacing: float = 1.6, max_cues: int = 14,
) -> List[Dict]:
    """Scan word timings and return semantic cues a pro editor would place:
        {start, end, sticker, sfx, trigger}
    Spaced so stickers never pile up; capped so the edit stays tasteful (the planner
    may cap further per content profile).
    """
    cues: List[Dict] = []
    last_t = -1e9
    for w in words or []:
        token = str(w.get("word", ""))
        hit = match_word(token)
        if not hit:
            continue
        start = float(w.get("start", 0.0))
        if start - last_t < min_spacing:
            continue
        sticker, sfx, _ = hit
        cues.append({
            "start": round(start, 3),
            "end": round(float(w.get("end", start + 0.4)) + 1.0, 3),  # hold ~1s
            "sticker": sticker,
            "sfx": sfx,
            "trigger": _norm(token),
        })
        last_t = start
        if len(cues) >= max_cues:
            break
    return cues
