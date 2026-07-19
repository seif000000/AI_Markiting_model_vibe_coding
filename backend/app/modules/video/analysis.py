"""Content analysis → an edit PROFILE, so every video is montaged to ITS content.

The user's rule: don't apply one fixed template to every clip — analyse each video and
edit it the way its content deserves. A calm podcast, a hype product ad and a class
explainer should NOT get the same treatment.

This module reads three cheap, free signals and classifies the clip:
  • speech      – word rate, pause ratio (from Whisper word timings)
  • audio       – loudness + how dynamic it is (RMS envelope, reframe.py)
  • language    – CTA / promo / educational / hype cue words in the transcript

…then maps the winning profile to a parameter set the planner/service obey (caption
style, keyword density, SFX punch, music mood, whether to add CTA stickers, …). 100%
deterministic — works with no API key. The LLM Director can override these later.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

_DIGIT = re.compile(r"[0-9٠-٩]")
_STRIP = "،؛.,!؟?:\"'«»()…-—"


def _n(w: str) -> str:
    w = (w or "").strip().strip(_STRIP)
    return (w.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
             .replace("ى", "ي").replace("ة", "ه"))


# Cue-word banks for classification (broad on purpose — casts a wide net).
_CTA = {"اشترك", "اشتركوا", "تابع", "تابعنا", "تابعني", "تابعوا", "لايك", "شير", "الجرس",
        "فعل", "سجل", "سجلوا", "احجز", "احجزوا", "اطلب", "اطلبوا", "كلمنا", "اتصل", "رقم",
        "لينك", "الوصف", "سبسكرايب", "subscribe", "follow", "like", "share", "order", "link"}
_PROMO = {"عرض", "عروض", "خصم", "خصومات", "اوفر", "مجانا", "ببلاش", "فرصه", "سعر", "بسعر",
          "متاح", "دلوقتي", "النهارده", "لفتره", "محدوده", "اشتري", "هديه", "وفر", "رخيص",
          "بكام", "جنيه", "كاش", "قسط", "تقسيط", "منتج", "خدمه"}
_EDU = {"شرح", "نشرح", "درس", "دروس", "مذاكره", "امتحان", "اختبار", "ماده", "الفكره", "نقطه",
        "خطوه", "خطوات", "مثال", "معلومه", "الدرس", "المنهج", "نفهم", "تعلم", "الحل",
        "قاعده", "طريقه", "الفرق", "نتعلم", "هتعرف"}
_HYPE = {"نار", "جامد", "خطير", "رهيب", "مستحيل", "صدمه", "تخيل", "بجد", "وحش", "خرافي",
         "اسطوري", "هتتصدم", "متتخيلش", "ناار", "جااامد", "طحن", "قنبله"}


def _score_words(words: List[Dict]) -> Dict:
    cta = promo = edu = hype = numbers = 0
    for w in words:
        t = _n(str(w.get("word", "")))
        if not t:
            continue
        if _DIGIT.search(str(w.get("word", ""))):
            numbers += 1
        # de-affix a touch (leading و/ف/ب/ل/ال) for a fairer hit-rate
        stems = {t}
        for p in ("وال", "بال", "ال", "و", "ف", "ب", "ل"):
            if t.startswith(p) and len(t) - len(p) >= 2:
                stems.add(t[len(p):])
        if stems & _CTA:
            cta += 1
        if stems & _PROMO:
            promo += 1
        if stems & _EDU:
            edu += 1
        if stems & _HYPE:
            hype += 1
    return {"cta": cta, "promo": promo, "edu": edu, "hype": hype, "numbers": numbers}


def _audio_dynamics(audio_path: Optional[str]) -> Dict:
    """Mean loudness + coefficient-of-variation (how dynamic/punchy) from the RMS
    envelope. Returns zeros if audio can't be read."""
    if not audio_path:
        return {"energy": 0.0, "energy_cv": 0.0}
    try:
        from app.providers.video.reframe import _load_audio_envelope
        import numpy as np
        env = _load_audio_envelope(audio_path, hop_s=0.05)
        if not env:
            return {"energy": 0.0, "energy_cv": 0.0}
        a = np.asarray(env[0], dtype=np.float32)
        m = float(a.mean())
        cv = float(a.std() / (m + 1e-6))
        return {"energy": round(m, 4), "energy_cv": round(cv, 3)}
    except Exception as exc:  # noqa: BLE001
        logger.info("audio dynamics unavailable: %s", exc)
        return {"energy": 0.0, "energy_cv": 0.0}


# ── Profile parameter sets ──────────────────────────────────────────────────
# Each profile is a full recipe of "how a pro would cut THIS kind of clip".
PROFILES: Dict[str, Dict] = {
    "educational": {
        "caption_style": "bold_yellow", "keyword_palette": "yellow",
        "keyword_min_spacing": 2.4, "keyword_max": 9, "keywords_enabled": True,
        "sfx_enabled": True, "sfx_gain": 0.8, "whoosh_enabled": True,
        "semantic_enabled": True, "semantic_max": 8, "semantic_min_spacing": 2.2, "semantic_scale": 1.0,
        "music_mood": "neutral", "music_gain_db": -23.0, "music_enabled": True,
        "cta_stickers": False,
    },
    "promo": {
        "caption_style": "bold_yellow", "keyword_palette": "yellow",
        "keyword_min_spacing": 2.2, "keyword_max": 10, "keywords_enabled": True,
        "sfx_enabled": True, "sfx_gain": 1.0, "whoosh_enabled": True,
        "semantic_enabled": True, "semantic_max": 12, "semantic_min_spacing": 1.6, "semantic_scale": 1.05,
        "music_mood": "upbeat", "music_gain_db": -20.0, "music_enabled": True,
        "cta_stickers": True,
    },
    "hype": {
        "caption_style": "bold_yellow", "keyword_palette": "yellow",
        "keyword_min_spacing": 2.0, "keyword_max": 12, "keywords_enabled": True,
        "sfx_enabled": True, "sfx_gain": 1.15, "whoosh_enabled": True,
        "semantic_enabled": True, "semantic_max": 14, "semantic_min_spacing": 1.4, "semantic_scale": 1.1,
        "music_mood": "upbeat", "music_gain_db": -18.0, "music_enabled": True,
        "cta_stickers": True,
    },
    "talk": {
        "caption_style": "modern_dark", "keyword_palette": "yellow",
        "keyword_min_spacing": 3.6, "keyword_max": 5, "keywords_enabled": True,
        "sfx_enabled": True, "sfx_gain": 0.5, "whoosh_enabled": False,
        "semantic_enabled": True, "semantic_max": 5, "semantic_min_spacing": 3.5, "semantic_scale": 0.95,
        "music_mood": "calm", "music_gain_db": -24.0, "music_enabled": True,
        "cta_stickers": False,
    },
}


def classify(words: List[Dict], duration: float, audio_path: Optional[str] = None,
             beats: Optional[List[float]] = None) -> Dict:
    """Analyse the clip and return {"profile", "signals", "params"}.

    Never raises — on sparse input it defaults to the safe 'talk' profile.
    """
    words = [w for w in (words or []) if str(w.get("word", "")).strip()]
    beats = beats or []
    signals = {"words": len(words), "duration": round(duration, 2)}
    if not words or duration <= 0:
        prof = "talk"
        return {"profile": prof, "signals": signals, "params": dict(PROFILES[prof])}

    span = max(1e-3, float(words[-1].get("end", duration)) - float(words[0].get("start", 0.0)))
    speech_rate = len(words) / span
    pauses = sum(max(0.0, float(b["start"]) - float(a["end"]))
                 for a, b in zip(words, words[1:]) if float(b["start"]) - float(a["end"]) > 0.3)
    pause_ratio = min(1.0, pauses / max(1e-3, duration))
    beat_density = len(beats) / max(1e-3, duration / 60.0)   # beats per minute
    dyn = _audio_dynamics(audio_path)
    lex = _score_words(words)
    signals.update({
        "speech_rate": round(speech_rate, 2), "pause_ratio": round(pause_ratio, 2),
        "beat_bpm": round(beat_density, 1), **dyn, **lex,
    })

    # Weighted votes — the profile that best fits the evidence wins.
    energy_cv = dyn["energy_cv"]
    votes = {
        "promo": lex["cta"] * 2.0 + lex["promo"] * 2.0 + min(lex["numbers"], 4) * 0.7,
        "hype": lex["hype"] * 1.6 + max(0.0, energy_cv - 0.5) * 3.0
                + max(0.0, speech_rate - 3.0) * 1.5 + max(0.0, beat_density - 12) * 0.08,
        # rate bonus only counts when there's at least one real educational cue, so
        # ordinary conversational speech isn't mistaken for a lesson.
        "educational": lex["edu"] * 2.0 + (1.2 if (lex["edu"] >= 1 and 1.9 <= speech_rate <= 3.3) else 0.0),
        "talk": pause_ratio * 3.0 + (1.0 if speech_rate < 2.3 else 0.0)
                + (1.0 if energy_cv < 0.45 else 0.0) + 0.6,   # gentle default
    }
    profile = max(votes, key=votes.get)
    # A strong CTA always means promo, even if another profile edged ahead.
    if lex["cta"] >= 2 or (lex["cta"] >= 1 and lex["promo"] >= 1):
        profile = "promo"
    signals["votes"] = {k: round(v, 2) for k, v in votes.items()}

    params = dict(PROFILES[profile])
    # Fine-tune by raw signals so two 'promo' clips still differ a little.
    if duration < 12:                        # very short → fewer, tighter cues
        params["keyword_max"] = min(params["keyword_max"], 4)
        params["semantic_max"] = min(params["semantic_max"], 5)
    if energy_cv > 0.9 and profile in ("promo", "educational"):
        params["sfx_gain"] = round(params["sfx_gain"] * 1.1, 2)

    logger.info("content profile: %s  (signals: rate=%.1f pause=%.2f cv=%.2f cta=%d promo=%d edu=%d hype=%d)",
                profile, speech_rate, pause_ratio, energy_cv, lex["cta"], lex["promo"], lex["edu"], lex["hype"])
    return {"profile": profile, "signals": signals, "params": params}
