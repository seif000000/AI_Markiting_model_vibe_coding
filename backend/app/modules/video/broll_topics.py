"""Deterministic Arabic-topic → English stock-footage queries for b-roll cutaways.

The AI Director (LLM) can turn a transcript into rich scene queries, but it needs a
working key. This module is the FREE, always-available fallback that keeps b-roll
CONTENT-MATCHED: it scans the transcript for known concept stems (Egyptian/MSA) and
maps them to Pexels search phrases — so a clip about exams shows students studying,
not generic "office" footage. Pure/deterministic, no network, no key.

Extend `_TOPICS` freely: key = a de-affixed Arabic stem to look for, value = the
English stock-footage phrase to search. First stem that a word contains wins.
"""
from __future__ import annotations

from collections import Counter
from typing import Dict, List

# stem (de-affixed Arabic) -> English Pexels query. Ordered roughly by specificity.
_TOPICS: Dict[str, str] = {
    # ── education / studying ──────────────────────────────────────────────
    "امتحان": "student exam test paper",
    "اختبار": "student exam test",
    "مذاكر": "student studying books desk",
    "ذاكر": "student studying at desk",
    "دراس": "studying books notes",
    "درس": "student learning classroom",
    "مدرس": "teacher classroom school",
    "مدرسه": "school building children",
    "مدرسة": "school building children",
    "جامع": "university campus students",
    "طالب": "student teenager studying",
    "طلاب": "students classroom group",
    "كتاب": "open books reading",
    "قلم": "writing notebook pen",
    "شهاد": "graduation certificate success",
    "نجاح": "success celebration graduation",
    "متفوق": "top student success",
    "رسوب": "failed exam disappointed student",
    "فشل": "failure sad disappointed person",
    # ── emotion / stress / mind ───────────────────────────────────────────
    "توتر": "stressed anxious young person",
    "قلق": "anxious worried person",
    "خوف": "scared worried face",
    "خايف": "scared anxious person",
    "ضغط": "stress pressure headache",
    "عصبي": "frustrated angry person",
    "زعل": "sad upset person",
    "حزن": "sad depressed person",
    "فرح": "happy smiling people",
    "سعاد": "happy joyful person",
    "راح": "calm relaxed peaceful",
    "هدوء": "calm peaceful meditation",
    "ثقه": "confident young person",
    "عقل": "brain mind thinking",
    "مخ": "brain neurons science",
    "تفكير": "thoughtful thinking person",
    "فكر": "thinking idea lightbulb",
    # ── health / body / food ──────────────────────────────────────────────
    "اكل": "healthy food meal eating",
    "طعام": "healthy meal food",
    "وجب": "healthy meal plate",
    "فطار": "breakfast healthy morning",
    "هضم": "healthy food digestion",
    "معد": "stomach health food",
    "صح": "health wellness lifestyle",
    "رياض": "fitness exercise workout",
    "تمرين": "gym workout exercise",
    "نوم": "sleeping rest bedroom",
    "تعب": "tired exhausted person",
    "ارهاق": "exhausted tired person",
    "ماء": "drinking water glass",
    "مياه": "pouring water fresh",
    "دوا": "medicine pills health",
    "طبيب": "doctor clinic medical",
    # ── time / money / work ───────────────────────────────────────────────
    "وقت": "clock time ticking",
    "ساع": "clock time countdown",
    "دقيق": "clock seconds countdown",
    "بدري": "early morning sunrise",
    "فلوس": "money cash counting",
    "مال": "money finance cash",
    "سعر": "shopping price money",
    "شغل": "office work business",
    "عمل": "professional working office",
    "وظيف": "job interview office",
    "نجاح_شغل": "business success team",
    "هدف": "goal target success",
    # ── tech / lifestyle / family ─────────────────────────────────────────
    "موبايل": "smartphone scrolling hand",
    "تليفون": "smartphone phone call",
    "هاتف": "smartphone mobile phone",
    "انترنت": "internet laptop technology",
    "نت": "browsing laptop internet",
    "سوشيال": "social media phone apps",
    "كمبيوتر": "laptop computer working",
    "بيت": "cozy home family",
    "منزل": "home house family",
    "اسر": "family together home",
    "عيل": "family children home",
    "طفل": "child kid playing",
    "اطفال": "children playing happy",
    "ام": "mother child care",
    "اب": "father child parenting",
    "مدين": "city street lifestyle",
    "شارع": "city street people walking",
    "سياره": "car driving city",
    "سفر": "travel airport journey",
}

_STRIP = "،؛.,!؟?:\"'«»()…-—"
_PROCLITICS = ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ك", "ل")


def _norm(token: str) -> str:
    """Strip punctuation, tatweel and a leading proclitic so 'والامتحان' → 'امتحان'."""
    t = token.strip().strip(_STRIP).replace("ـ", "")
    for pre in _PROCLITICS:
        if t.startswith(pre) and len(t) > len(pre) + 2:
            return t[len(pre):]
    return t


def queries_for(words: List[dict], max_n: int = 3) -> List[str]:
    """Return up to `max_n` English stock-footage queries matched to the transcript,
    most-frequent concept first. Empty if nothing recognisable — caller then skips
    b-roll (or falls back to the LLM/generic path)."""
    counts: Counter = Counter()
    for w in words or []:
        n = _norm(str(w.get("word", "")))
        if len(n) < 3:
            continue
        for stem, query in _TOPICS.items():
            base = stem.split("_")[0]
            # require a distinctive (>=3 char) stem CONTAINED in the word — short stems
            # ("نت", "ام") match unrelated words (نتيجة, تمام) and mis-tag the b-roll.
            if len(base) >= 3 and base in n:
                counts[query] += 1
                break
    return [q for q, _ in counts.most_common(max_n)]
