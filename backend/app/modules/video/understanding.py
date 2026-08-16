"""Understanding — the one cached artifact everything downstream reads.

Today the pipeline's grasp of a clip is shallow and scattered across five modules
(transcript segmentation, silence/emphasis detection, scene/person/highlight vision,
emotion probing, and — as of Task 5 — frame captioning); every output re-derives its
own view of the source. `build_understanding` runs each of those existing detectors
ONCE against the ORIGINAL video and assembles the result into a single artifact
(spec §6). Everything downstream (full montage, reels, hooks — Tasks 7, 8, 10) reads
this artifact instead of re-analysing the clip.

Every layer is best-effort: a missing model, a bad path or a dead LLM key degrades
that ONE layer to an empty/neutral default and is recorded in `layers_ok` — never a
silent lie, never a broken render. `speech` is built straight from the words the
caller already transcribed (transcription itself stays in the service, which owns
the Whisper lifecycle) and is the one layer expected to always survive.

Thin module-level wrappers (`_scenes`, `_persons`, `_highlights`, `_emotions`,
`_beats`, `_story`) delegate to the existing detectors and are imported/looked-up
by name at call time — same trick `director.py`'s tests use on `get_llm_gateway` —
so a test can monkeypatch exactly one layer without touching the real detector.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Dict, List, Optional

from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.modules.video import emotion as _emotion_lib
from app.modules.video import vision as _vision_lib
from app.modules.video.content_map import segment_words
from app.providers.llm.gateway import get_llm_gateway
from app.providers.vision import get_captioner
from app.providers.video import reframe as _reframe_lib
from app.providers.video import silence as _silence_lib

logger = get_logger(__name__)

ArtifactCallback = Optional[Callable[[str, int], Awaitable[None]]]

# ── thin per-layer wrappers — delegate to the real detectors, exist so tests can
#    monkeypatch a single name per layer (mirrors director.py / test_director_plan.py) ──


def _scenes(video_path: str) -> List[float]:
    return _vision_lib.detect_scenes(video_path)


def _persons(video_path: str) -> Dict:
    return _vision_lib.detect_persons(video_path)


def _highlights(words: List[Dict], duration: float, **kw) -> List[Dict]:
    return _vision_lib.detect_highlights(words, duration, **kw)


def _emotions(video_path: str, **kw) -> List[Dict]:
    return _emotion_lib.detect_emotions(video_path, **kw)


def _beats(audio_path: str, duration: float) -> List[float]:
    return _reframe_lib.find_emphasis_beats(audio_path, duration)


def _silences(audio_path: str, duration: float) -> List[Dict]:
    """The gaps NOT in `silence.detect_keep_segments`'s keep list — i.e. the dead air
    the montage engine would cut. Not a monkeypatch target per the brief (only the six
    named layers are); folded under the same `audio` try/except as `_beats`."""
    res = _silence_lib.detect_keep_segments(audio_path)
    if not res:
        return []
    keep, dur, _removed = res
    dur = min(dur, duration) if duration else dur
    out: List[Dict] = []
    cur = 0.0
    for s, e in keep:
        if s > cur + 0.01:
            out.append({"start": round(cur, 2), "end": round(min(s, dur), 2)})
        cur = max(cur, e)
    if cur < dur - 0.01:
        out.append({"start": round(cur, 2), "end": round(dur, 2)})
    return out


# ── story layer (NEW, spec §6.4) — one LLM call over the merged understanding ──
_STORY_SYSTEM = (
    "إنت محلل محتوى مصري شاطر بيفهم الفيديوهات عشان فريق المونتاج يقدر يقصّ منها ريلز. "
    "هتاخد نص الكلام في الفيديو (مقسم لجمل بأرقام id)، ووصف بعض اللقطات لو موجود، "
    "أماكن قطع المشاهد، والمشاعر اللي ظهرت على الوش لو اتصورت. طلّعلي فهم منظم "
    "للفيديو بالعربي المصري (العناوين والأسباب لازم تبقى مصري كلامي، مش فصحى):\n"
    "- topics: أهم 2-5 مواضيع اتكلم فيها\n"
    "- claims: أهم الجمل/الادعاءات اللي ليها وزن (لو فيه)\n"
    "- questions: أي سؤال اتسأل أو اتطرح\n"
    "- ctas: أي دعوة لفعل حاجة (follow/subscribe/لينك في البايو..) بتوقيتها\n"
    "- chapters: تقسيم منطقي للفيديو لفصول\n"
    "- hook_candidates: أقوى الجمل اللي تصلح تفتح بيها ريل (بالـ id بتاعها) مع سبب قصير وscore من 0 لـ1\n"
    "رجّع JSON بس من غير أي كلام تاني، بالظبط الشكل ده:\n"
    '{"topics":["..."],"claims":["..."],"questions":["..."],'
    '"ctas":[{"t":<s>,"text":"..."}],'
    '"chapters":[{"start":<s>,"end":<s>,"title":"..."}],'
    '"hook_candidates":[{"segment_id":<id>,"why":"...","score":<0..1>}]}'
)


def _empty_story() -> Dict:
    """The `story` layer's schema-complete empty shape — every downstream `for x in
    story[key]` stays safe even when the layer produced nothing (I1 fix)."""
    return {"topics": [], "claims": [], "questions": [], "ctas": [], "chapters": [],
            "hook_candidates": []}


def _story_context(
    segments: List[Dict], frames: List[Dict], scenes: List[float],
    emotions: List[Dict], language: str,
) -> str:
    lines = [f'{s["id"]} | {s["start"]:.1f}-{s["end"]:.1f} | {s["text"]}' for s in segments[:120]]
    parts = [f"اللغة: {language}", "الكلام:\n" + ("\n".join(lines) or "(مفيش كلام واضح)")]
    if frames:
        cap_lines = [f'{float(f.get("t", 0.0)):.1f}s: {f.get("caption", "")}' for f in frames[:40]]
        parts.append("وصف اللقطات:\n" + "\n".join(cap_lines))
    if scenes:
        parts.append("قطعات المشاهد (ثانية): " + ", ".join(f"{float(s):.1f}" for s in scenes[:40]))
    if emotions:
        emo_lines = [f'{float(e.get("t", 0.0)):.1f}s: {e.get("emotion", "")}' for e in emotions[:40]]
        parts.append("المشاعر اللي ظهرت:\n" + "\n".join(emo_lines))
    return "\n\n".join(parts)


async def _story(
    segments: List[Dict], frames: List[Dict], scenes: List[float],
    emotions: List[Dict], language: str = "ar", *, timeout: float = 25.0,
) -> Dict:
    """One LLM call over transcript segments + frame captions + scene/emotion markers
    → the `story` layer (spec §6.4). Raises on any failure (no key, timeout, junk
    reply parsing to a non-dict) — the caller's try/except records `layers_ok.story`;
    this function does not swallow its own errors.

    A silent/music-only clip (no transcript) is not a *failure* of this layer — it
    genuinely has nothing to analyse — so it returns the full six-key EMPTY shape
    rather than `{}`. `layers_ok.story` stays `True` and every downstream `for x in
    story["hook_candidates"]`-style read stays safe instead of KeyError-ing."""
    if not segments:
        return _empty_story()
    user = _story_context(segments, frames, scenes, emotions, language)
    res = await asyncio.wait_for(
        get_llm_gateway().prompt(user, system=_STORY_SYSTEM, temperature=0.3),
        timeout=timeout,
    )
    raw = extract_json(getattr(res, "text", ""), default={}) or {}
    if not isinstance(raw, dict):
        raise ValueError("story layer: LLM reply was not a JSON object")
    return {
        "topics": [str(t) for t in (raw.get("topics") or [])][:8],
        "claims": [str(t) for t in (raw.get("claims") or [])][:12],
        "questions": [str(t) for t in (raw.get("questions") or [])][:8],
        "ctas": [
            {"t": float(c.get("t", 0.0)), "text": str(c.get("text", ""))[:120]}
            for c in (raw.get("ctas") or []) if isinstance(c, dict)
        ],
        "chapters": [
            {"start": float(c.get("start", 0.0)), "end": float(c.get("end", 0.0)),
             "title": str(c.get("title", ""))[:80]}
            for c in (raw.get("chapters") or []) if isinstance(c, dict)
        ],
        "hook_candidates": [
            {"segment_id": int(h["segment_id"]), "why": str(h.get("why", ""))[:160],
             "score": max(0.0, min(1.0, float(h.get("score", 0.0))))}
            for h in (raw.get("hook_candidates") or [])
            if isinstance(h, dict) and "segment_id" in h
        ],
    }


# ── keyframe sampling (pure) ────────────────────────────────────────────────
def keyframe_times(scenes, highlights, duration, n: int = 32):
    """Sample where the picture is likely to CHANGE or MATTER — scene cuts and
    highlight peaks first, then an even spread to fill the budget."""
    duration = float(duration or 0.0)
    if duration <= 0 or n <= 0:
        return []
    want = [min(duration - 0.05, float(s) + 0.4) for s in (scenes or [])]
    want += [min(duration - 0.05, float(h["t"])) for h in (highlights or [])]
    spread = [duration * (i + 0.5) / n for i in range(n)]
    out = []
    for t in sorted({round(max(0.0, x), 2) for x in want} | set()) + sorted(spread):
        t = round(max(0.0, min(duration - 0.05, t)), 2)
        if all(abs(t - u) >= 1.0 for u in out):
            out.append(t)
        if len(out) >= n:
            break
    return sorted(out)


async def _tick(on_progress: ArtifactCallback, stage: str, pct: int) -> None:
    if on_progress is None:
        return
    try:
        await on_progress(stage, pct)
    except Exception as exc:  # noqa: BLE001 — progress reporting must never break the pipeline
        logger.info("understanding: on_progress callback failed (%s)", exc)


# ── the artifact ─────────────────────────────────────────────────────────────
async def build_understanding(
    source_path: str, duration: float, words: List[Dict], *,
    language: str = "ar", audio_path: Optional[str] = None,
    on_progress: ArtifactCallback = None,
) -> Dict:
    """Assemble the one cached understanding artifact (spec §6.1) from the existing
    detectors + the Task 5 captioner + one story-layer LLM call. `words` is the
    already-transcribed `[{"word","start","end"}]` — transcription itself is the
    service's job. Every layer is independently best-effort; `layers_ok` records
    exactly what ran, so `speech` alone is always trustworthy."""
    duration = float(duration or 0.0)
    words = list(words or [])
    layers_ok: Dict[str, bool] = {
        "speech": False, "audio": False, "visual": False, "frames": False, "story": False,
    }

    # ── speech: sentence/pause-split segments over the already-transcribed words ──
    await _tick(on_progress, "بيسمع الكلام", 10)
    try:
        coerced_words = [
            {"word": str(w.get("word", "")), "start": float(w.get("start", 0.0)),
             "end": float(w.get("end", 0.0))}
            for w in words
        ]
    except Exception as exc:  # noqa: BLE001 — malformed word dict; keep going with none
        logger.info("understanding: word coercion failed (%s)", exc)
        coerced_words = []
    try:
        # Only segment_words() can realistically fail here (it's the one non-trivial
        # step); the caller-supplied words themselves are already coerced above, so a
        # segmentation failure doesn't have to throw away valid input too (m2 fix).
        segs = segment_words(words)
        speech = {
            "words": coerced_words,
            "segments": [
                {"id": i, "start": round(float(s["start"]), 3),
                 "end": round(float(s["end"]), 3), "text": s["text"]}
                for i, s in enumerate(segs)
            ],
        }
        layers_ok["speech"] = True
    except Exception as exc:  # noqa: BLE001
        logger.info("understanding: speech layer failed (%s)", exc)
        speech = {"words": coerced_words, "segments": []}

    # ── audio: emphasis beats + silence gaps ──────────────────────────────────
    await _tick(on_progress, "بيحس بإيقاع الصوت", 25)
    audio_src = audio_path or source_path
    beats: List[float] = []
    try:
        beats = _beats(audio_src, duration)
        silences = _silences(audio_src, duration)
        audio = {"emphasis_beats": beats, "silences": silences}
        layers_ok["audio"] = True
    except Exception as exc:  # noqa: BLE001
        logger.info("understanding: audio layer failed (%s)", exc)
        beats = []
        audio = {"emphasis_beats": [], "silences": []}

    # ── visual: scenes + person presence + highlights (transient) + emotions ──
    await _tick(on_progress, "بيبص على الصورة", 45)
    scenes: List[float] = []
    highlights: List[Dict] = []
    emotions: List[Dict] = []
    try:
        scenes = _scenes(source_path)
        persons = _persons(source_path)
        highlights = _highlights(words, duration, emphasis_beats=beats, scenes=scenes)
        emotions = _emotions(source_path)
        visual = {
            "scenes": scenes, "person_present": bool(persons.get("present")),
            "emotions": emotions, "frames": [],
        }
        layers_ok["visual"] = True
    except Exception as exc:  # noqa: BLE001
        logger.info("understanding: visual layer failed (%s)", exc)
        visual = {"scenes": [], "person_present": False, "emotions": [], "frames": []}

    # ── frames: Task 5's VisionCaptioner over keyframe_times() (best-effort) ──
    # GPU budget: 8 GB, sequential — unload() ALWAYS runs whenever a captioner was
    # obtained, even if selecting it, sampling, or captioning itself raised. Nothing
    # here — including get_captioner() — sits outside the try: a future adapter
    # registry that raises while SELECTING a captioner (bad VISION_CAPTIONER value,
    # a torch import blowing up) must not lose the artifact's already-good layers.
    await _tick(on_progress, "بيتفرج على أهم اللقطات", 70)
    visual["frames"] = []
    captioner = None
    try:
        captioner = get_captioner()
        if captioner is not None:
            times = keyframe_times(scenes, highlights, duration)
            if times:
                visual["frames"] = list(captioner.caption_frames(source_path, times))
                layers_ok["frames"] = True
            # times == [] (e.g. duration <= 0): nothing was actually sampled, so the
            # flag stays False — a bare "ran" claim with zero frames is the same
            # contract-lie class as I1, just without the crash (m1 fix).
    except Exception as exc:  # noqa: BLE001
        logger.info("understanding: frames layer failed (%s)", exc)
        visual["frames"] = []
    finally:
        if captioner is not None:
            try:
                captioner.unload()
            except Exception as exc:  # noqa: BLE001
                logger.info("understanding: captioner unload failed (%s)", exc)

    # ── story: one LLM call over everything gathered so far ───────────────────
    await _tick(on_progress, "بيفهم القصة", 90)
    try:
        story = await _story(speech["segments"], visual["frames"], scenes, emotions, language)
        layers_ok["story"] = True
    except Exception as exc:  # noqa: BLE001
        logger.info("understanding: story layer failed (%s)", exc)
        story = {}

    return {
        "version": 1,
        "duration": duration,
        "language": language,
        "speech": speech,
        "audio": audio,
        "visual": visual,
        "story": story,
        "layers_ok": layers_ok,
    }
