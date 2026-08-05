# AI Director Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the AI Director — given user footage + a one-line goal, one LLM call plans the whole edit (keep/cut/hook/emphasis/chips/b-roll/music/length); deterministic code compiles that plan into the existing timeline recipe + renderer, with a plan-preview approval gate and a rule-based fallback.

**Architecture:** Three new deterministic-vs-judgment units — `content_map.py` (perception) → `director.plan_edit` (one Gemini call → validated Plan) → `plan_compiler.py` (cut base, remap word timings, emit timeline recipe). The auto-montage job becomes two-phase (plan → approve → render). LLM never touches pixels or timing math.

**Tech Stack:** Python 3.10 (`backend/.venv310`), FastAPI, faster-whisper, ffmpeg (`FFMPEG_BINARY`), existing LLM gateway (`app.providers.llm.gateway.get_llm_gateway`), pytest. Frontend Next.js 16.

## Global Constraints

- **Free stack only.** No new paid deps. LLM = existing Gemini gateway (`get_llm_gateway().prompt(user, system=, temperature=)` → `.text`; parse with `app.core.json_utils.extract_json(text, default={})`). Ollama-ready via the same gateway.
- **Never break a render.** Every LLM/vision step is best-effort; on any failure fall back to the rule-based planner (`analysis.classify` + `planner.plan_montage`). User always gets a video.
- **Egyptian-colloquial context** in all LLM prompts; captions/voice stay Egyptian.
- **Downloads/models live inside the project folder** (portability).
- **Reuse, don't rewrite:** `timeline.build_timeline`/`normalize`, the renderer passes, `music.bed_for_mood`, `captioning.segment_captions`, `vision.*`, `emotion.detect_emotions` are consumed as-is.
- **Run backend without `--reload` while testing; build frontend via PowerShell (never Bash).**
- Python venv: run tests with `backend/.venv310/Scripts/python.exe -m pytest`.
- WordTiming (`app/domain/ports/media.py`) is a dataclass `{word: str, start: float, end: float}`. `words_data` in service is `List[Dict]` `{"word","start","end"}`.

---

### Task 1: `content_map.py` — segmentation

**Files:**
- Create: `backend/app/modules/video/content_map.py`
- Test: `backend/tests/video/test_content_map.py`

**Interfaces:**
- Produces: `segment_words(words: List[Dict], max_segments: int = 120, min_pause: float = 0.6) -> List[Dict]` where each item = `{"start": float, "end": float, "text": str, "word_idxs": List[int]}`. Splits on sentence-final punctuation (`.؟!?،` end) OR a gap ≥ `min_pause` to the next word; merges tiny (<0.8s) fragments into the previous; hard-caps count at `max_segments` by merging the lowest-gap boundaries.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_content_map.py
from app.modules.video.content_map import segment_words

def _w(word, s, e): return {"word": word, "start": s, "end": e}

def test_splits_on_long_pause():
    words = [_w("ازيك", 0.0, 0.4), _w("عامل", 0.5, 0.9),
             _w("ايه", 3.0, 3.4), _w("النهاردة", 3.5, 3.9)]  # 2.1s gap before "ايه"
    segs = segment_words(words, min_pause=0.6)
    assert len(segs) == 2
    assert segs[0]["text"] == "ازيك عامل"
    assert segs[1]["start"] == 3.0 and segs[1]["end"] == 3.9
    assert segs[0]["word_idxs"] == [0, 1] and segs[1]["word_idxs"] == [2, 3]

def test_caps_segment_count():
    words = [_w(str(i), i*2.0, i*2.0+0.3) for i in range(200)]  # all far apart
    segs = segment_words(words, max_segments=120)
    assert len(segs) <= 120

def test_empty_input():
    assert segment_words([]) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_content_map.py -v`
Expected: FAIL with `ModuleNotFoundError: content_map`.

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/content_map.py
from __future__ import annotations
from typing import Dict, List

_SENT_END = "؟!?.،"

def segment_words(words: List[Dict], max_segments: int = 120, min_pause: float = 0.6) -> List[Dict]:
    """Group timed words into coarse 'idea' segments on sentence-ends / pauses."""
    ws = [w for w in (words or []) if str(w.get("word", "")).strip()]
    if not ws:
        return []
    segs: List[Dict] = []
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
        merged[j].extend(merged[j + 1]); del merged[j + 1]
    return [{"start": float(ws[idxs[0]]["start"]), "end": float(ws[idxs[-1]]["end"]),
             "text": " ".join(str(ws[k]["word"]).strip() for k in idxs).strip(),
             "word_idxs": idxs} for idxs in merged]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_content_map.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/content_map.py backend/tests/video/test_content_map.py
git commit -m "feat(director): content_map segmentation"
```

---

### Task 2: `content_map.py` — enrich segments with analysis signals

**Files:**
- Modify: `backend/app/modules/video/content_map.py`
- Test: `backend/tests/video/test_content_map.py`

**Interfaces:**
- Consumes: `segment_words` (Task 1).
- Produces: `build_content_map(words, duration, language="ar", *, scenes=None, highlights=None, emotions=None, beats=None, max_segments=120) -> Dict` returning
  `{"duration": float, "language": str, "segments": [{"id": int, "start", "end", "text", "salience": float(0..1), "scene_id": int, "emotion": str, "on_beat": bool}]}`.
  - `scenes`: `List[float]` cut times (from `vision.detect_scenes`) → `scene_id` = count of cut times ≤ segment midpoint.
  - `highlights`: `List[{"t": float, "score": float}]` (from `vision.detect_highlights`) → `salience` = max score whose `t` ∈ [start,end], normalized by the max score across all; 0 if none.
  - `emotions`: `List[{"t": float, "emotion": str}]` (from `emotion.detect_emotions`) → nearest emotion within [start,end], else `"neutral"`.
  - `beats`: `List[float]` → `on_beat` = any beat ∈ [start,end].

- [ ] **Step 1: Write the failing test**

```python
from app.modules.video.content_map import build_content_map

def test_build_content_map_enriches():
    words = [_w("ازيك", 0.0, 0.4), _w("عامل.", 0.5, 0.9),
             _w("ايه", 3.0, 3.4), _w("ياعم", 3.5, 3.9)]
    cm = build_content_map(
        words, duration=4.2, language="ar",
        scenes=[2.0], highlights=[{"t": 3.2, "score": 8.0}, {"t": 0.2, "score": 2.0}],
        emotions=[{"t": 3.6, "emotion": "happiness"}], beats=[0.5])
    assert cm["duration"] == 4.2 and cm["language"] == "ar"
    s0, s1 = cm["segments"]
    assert s0["id"] == 0 and s1["id"] == 1
    assert s0["scene_id"] == 0 and s1["scene_id"] == 1        # cut at 2.0
    assert s1["salience"] == 1.0 and s0["salience"] < s1["salience"]  # 8.0 is the max
    assert s1["emotion"] == "happiness" and s0["emotion"] == "neutral"
    assert s0["on_beat"] is True and s1["on_beat"] is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_content_map.py::test_build_content_map_enriches -v`
Expected: FAIL with `AttributeError`/`ImportError` (build_content_map missing).

- [ ] **Step 3: Write minimal implementation**

```python
# append to backend/app/modules/video/content_map.py
def build_content_map(words, duration, language="ar", *, scenes=None,
                      highlights=None, emotions=None, beats=None, max_segments=120):
    segs = segment_words(words, max_segments=max_segments)
    scenes = sorted(float(s) for s in (scenes or []))
    beats = [float(b) for b in (beats or [])]
    hl = [{"t": float(h["t"]), "score": float(h["score"])} for h in (highlights or [])]
    max_score = max((h["score"] for h in hl), default=0.0) or 1.0
    emos = [{"t": float(e["t"]), "emotion": str(e.get("emotion", "neutral"))} for e in (emotions or [])]
    out = []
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_content_map.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/content_map.py backend/tests/video/test_content_map.py
git commit -m "feat(director): enrich content map with salience/scene/emotion/beat"
```

---

### Task 3: `director.plan_edit` — Plan validation/normalization (no network)

**Files:**
- Modify: `backend/app/modules/video/director.py`
- Test: `backend/tests/video/test_director_plan.py`

**Interfaces:**
- Produces: `normalize_plan(raw: Dict, content_map: Dict, length_hint: Optional[int]) -> Optional[Dict]`.
  Valid segment ids = `{s["id"] for s in content_map["segments"]}`. Returns a Plan dict:
  `{"target_seconds": float, "hook_segment_id": int, "keep": [{"segment_id": int, "reason": str}], "emphasis_words": [str], "chip_words": [str(≤4)], "broll_topics": [str], "music_mood": one of calm|neutral|upbeat, "caption_style": one of bold_yellow|modern_dark|clean_white, "reasoning": str}`.
  Rules: drop keep items with unknown/duplicate ids (preserve order); if `hook_segment_id` valid, move it to the front of `keep` (inserting if absent); `target_seconds` = `length_hint` if given else clamp(sum of kept durations, 5, duration); cap `chip_words` at 4; fallback `music_mood`→"neutral", `caption_style`→"modern_dark". Return `None` if `keep` ends up empty.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_director_plan.py
from app.modules.video.director import normalize_plan

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "a", "salience": 0.2, "scene_id": 0, "emotion": "neutral", "on_beat": False},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "b", "salience": 0.9, "scene_id": 0, "emotion": "happiness", "on_beat": True},
    {"id": 2, "start": 8.0, "end": 12.0, "text": "c", "salience": 0.5, "scene_id": 1, "emotion": "neutral", "on_beat": False},
]}

def test_moves_hook_first_and_drops_bad_ids():
    raw = {"hook_segment_id": 1, "keep": [{"segment_id": 0, "reason": "x"},
           {"segment_id": 9, "reason": "bad"}, {"segment_id": 2, "reason": "y"}],
           "chip_words": ["a", "b", "c", "d", "e"], "music_mood": "weird",
           "caption_style": "nope", "emphasis_words": ["k"], "broll_topics": ["t"],
           "reasoning": "because"}
    plan = normalize_plan(raw, CM, length_hint=None)
    assert [k["segment_id"] for k in plan["keep"]] == [1, 0, 2]   # hook first, bad id dropped
    assert len(plan["chip_words"]) == 4
    assert plan["music_mood"] == "neutral" and plan["caption_style"] == "modern_dark"
    assert plan["target_seconds"] == 12.0                          # 3 kept * 4s

def test_length_hint_wins():
    raw = {"hook_segment_id": 0, "keep": [{"segment_id": 0, "reason": "x"}]}
    assert normalize_plan(raw, CM, length_hint=30)["target_seconds"] == 30

def test_empty_keep_returns_none():
    assert normalize_plan({"keep": [{"segment_id": 99}]}, CM, None) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_plan.py -v`
Expected: FAIL (`normalize_plan` missing).

- [ ] **Step 3: Write minimal implementation**

```python
# append to backend/app/modules/video/director.py
_MOODS = {"calm", "neutral", "upbeat"}
_STYLES = {"bold_yellow", "modern_dark", "clean_white"}

def normalize_plan(raw, content_map, length_hint):
    if not isinstance(raw, dict):
        return None
    segs = {s["id"]: s for s in content_map.get("segments", [])}
    seen, keep = set(), []
    for item in (raw.get("keep") or []):
        try:
            sid = int(item.get("segment_id"))
        except (TypeError, ValueError):
            continue
        if sid in segs and sid not in seen:
            seen.add(sid)
            keep.append({"segment_id": sid, "reason": str(item.get("reason", ""))[:120]})
    try:
        hook = int(raw.get("hook_segment_id"))
    except (TypeError, ValueError):
        hook = None
    if hook in segs:
        keep = [k for k in keep if k["segment_id"] != hook]
        keep.insert(0, {"segment_id": hook, "reason": "hook"})
    if not keep:
        return None
    kept_dur = sum(segs[k["segment_id"]]["end"] - segs[k["segment_id"]]["start"] for k in keep)
    dur = float(content_map.get("duration", kept_dur))
    target = float(length_hint) if length_hint else max(5.0, min(kept_dur, dur))
    mood = str(raw.get("music_mood", "")).strip().lower()
    style = str(raw.get("caption_style", "")).strip().lower()
    return {
        "target_seconds": round(target, 1),
        "hook_segment_id": keep[0]["segment_id"],
        "keep": keep,
        "emphasis_words": [str(w).strip() for w in (raw.get("emphasis_words") or [])][:12],
        "chip_words": [str(w).strip() for w in (raw.get("chip_words") or []) if str(w).strip()][:4],
        "broll_topics": [str(w).strip() for w in (raw.get("broll_topics") or [])][:6],
        "music_mood": mood if mood in _MOODS else "neutral",
        "caption_style": style if style in _STYLES else "modern_dark",
        "reasoning": str(raw.get("reasoning", ""))[:600],
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_plan.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/director.py backend/tests/video/test_director_plan.py
git commit -m "feat(director): Plan validation/normalization"
```

---

### Task 4: `director.plan_edit` — the LLM call (mocked in tests)

**Files:**
- Modify: `backend/app/modules/video/director.py`
- Test: `backend/tests/video/test_director_plan.py`

**Interfaces:**
- Consumes: `normalize_plan` (Task 3), `get_llm_gateway().prompt`, `extract_json`.
- Produces: `async plan_edit(content_map: Dict, goal: str, length_hint: Optional[int] = None, *, timeout: float = 25.0) -> Optional[Dict]`. Builds a compact segment menu (`id | start-end | salience | emotion | text`), calls the gateway once, parses JSON, runs `normalize_plan`. Returns `None` on any exception/empty (caller falls back).

- [ ] **Step 1: Write the failing test** (mock the gateway; no network)

```python
import asyncio, app.modules.video.director as director

class _Res: 
    def __init__(self, text): self.text = text
class _GW:
    def __init__(self, text): self._t = text
    async def prompt(self, user, system=None, temperature=0.3): return _Res(self._t)

def test_plan_edit_parses_and_normalizes(monkeypatch):
    fake = '{"hook_segment_id":1,"keep":[{"segment_id":1,"reason":"strong"},{"segment_id":0,"reason":"setup"}],"chip_words":["نتيجة"],"music_mood":"upbeat","caption_style":"bold_yellow","emphasis_words":["a"],"broll_topics":["x"],"reasoning":"r"}'
    monkeypatch.setattr(director, "get_llm_gateway", lambda: _GW(fake))
    plan = asyncio.run(director.plan_edit(CM, "promo for teens", length_hint=30))
    assert plan["target_seconds"] == 30
    assert [k["segment_id"] for k in plan["keep"]] == [1, 0]
    assert plan["music_mood"] == "upbeat"

def test_plan_edit_llm_failure_returns_none(monkeypatch):
    class _Boom:
        async def prompt(self, *a, **k): raise RuntimeError("no key")
    monkeypatch.setattr(director, "get_llm_gateway", lambda: _Boom())
    assert asyncio.run(director.plan_edit(CM, "x")) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_plan.py -k plan_edit -v`
Expected: FAIL (`plan_edit` missing).

- [ ] **Step 3: Write minimal implementation**

```python
# append to backend/app/modules/video/director.py
_DIRECTOR_SYSTEM = (
    "You are an expert Egyptian (colloquial) short-form video editor cutting a REEL from a "
    "talking-head clip. You get the clip's SEGMENTS (id | start-end | salience 0-1 | emotion | "
    "text) and the creator's GOAL. Choose the strongest HOOK segment (opens the reel), then the "
    "few segments to KEEP for a tight cut toward the target length; drop rambling/weak bits. "
    "Pick emphasis_words (words to highlight inline), up to 4 chip_words (big on-screen accents, "
    "must be words actually said), b-roll topics, music_mood (calm|neutral|upbeat) and "
    "caption_style (bold_yellow|modern_dark|clean_white).\n"
    "Return ONLY JSON, no prose:\n"
    '{"target_seconds":<n>,"hook_segment_id":<id>,"keep":[{"segment_id":<id>,"reason":"<short>"}],'
    '"emphasis_words":["..."],"chip_words":["..."],"broll_topics":["..."],'
    '"music_mood":"...","caption_style":"...","reasoning":"<one paragraph>"}'
)

async def plan_edit(content_map, goal, length_hint=None, *, timeout=25.0):
    segs = content_map.get("segments") or []
    if not segs:
        return None
    menu = "\n".join(
        f'{s["id"]} | {s["start"]:.1f}-{s["end"]:.1f} | sal {s["salience"]:.2f} | '
        f'{s["emotion"]} | {s["text"]}' for s in segs)
    user = (f"GOAL: {goal or '(none — infer a strong marketing reel)'}\n"
            f"TARGET LENGTH: {length_hint or 'you decide (30-90s)'} seconds\n"
            f"CLIP LENGTH: {content_map.get('duration', 0):.0f}s\n\nSEGMENTS:\n{menu}")
    try:
        res = await asyncio.wait_for(
            get_llm_gateway().prompt(user, system=_DIRECTOR_SYSTEM, temperature=0.3),
            timeout=timeout)
        raw = extract_json(getattr(res, "text", ""), default={}) or {}
    except Exception as exc:  # noqa: BLE001
        logger.info("plan_edit skipped (%s)", exc)
        return None
    plan = normalize_plan(raw, content_map, length_hint)
    if plan:
        logger.info("plan_edit: keep=%d hook=%s target=%ss", len(plan["keep"]),
                    plan["hook_segment_id"], plan["target_seconds"])
    return plan
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_plan.py -v`
Expected: PASS (all).

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/director.py backend/tests/video/test_director_plan.py
git commit -m "feat(director): plan_edit LLM call (mocked in tests)"
```

---

### Task 5: `plan_compiler.py` — timing remap (the critical unit)

**Files:**
- Create: `backend/app/modules/video/plan_compiler.py`
- Test: `backend/tests/video/test_plan_compiler.py`

**Interfaces:**
- Produces:
  - `ordered_segments(plan: Dict, content_map: Dict) -> List[Dict]` → kept segments in plan order (hook first), each `{"id", "src_start", "src_end", "out_start", "out_end"}`, output offsets accumulated.
  - `remap_words(words: List[Dict], ordered: List[Dict]) -> List[Dict]` → for each source word fully inside a kept segment, emit `{"word", "start", "end"}` at output time `out_start + (word.start - src_start)`; drop words in no kept segment; preserve order.
- Invariants (property-tested): total output duration == Σ kept durations; hook occupies `[0, hook_dur)`; every emitted word time ≥ 0 and monotonic non-decreasing; no emitted word beyond total duration.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_plan_compiler.py
from app.modules.video.plan_compiler import ordered_segments, remap_words

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "a"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "b"},
    {"id": 2, "start": 8.0, "end": 12.0, "text": "c"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1}

def test_ordered_segments_hook_first_with_offsets():
    o = ordered_segments(PLAN, CM)
    assert [s["id"] for s in o] == [1, 0]
    assert o[0]["out_start"] == 0.0 and o[0]["out_end"] == 4.0   # hook seg 1 (4s)
    assert o[1]["out_start"] == 4.0 and o[1]["out_end"] == 8.0   # seg 0 next

def test_remap_words_lands_at_new_times():
    words = [{"word": "hook", "start": 5.0, "end": 5.5},   # in seg1 → out 1.0
             {"word": "drop", "start": 9.0, "end": 9.5},   # in seg2 (not kept) → dropped
             {"word": "intro", "start": 1.0, "end": 1.4}]  # in seg0 → out 4.0+1.0=5.0
    o = ordered_segments(PLAN, CM)
    rw = remap_words(words, o)
    assert [w["word"] for w in rw] == ["hook", "intro"]
    assert abs(rw[0]["start"] - 1.0) < 1e-6
    assert abs(rw[1]["start"] - 5.0) < 1e-6
    assert all(rw[i]["start"] <= rw[i+1]["start"] for i in range(len(rw)-1))

def test_total_duration_invariant():
    o = ordered_segments(PLAN, CM)
    total = o[-1]["out_end"]
    assert abs(total - sum(s["src_end"] - s["src_start"] for s in o)) < 1e-6
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_plan_compiler.py -v`
Expected: FAIL (module missing).

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/plan_compiler.py
from __future__ import annotations
from typing import Dict, List

def ordered_segments(plan: Dict, content_map: Dict) -> List[Dict]:
    segs = {s["id"]: s for s in content_map.get("segments", [])}
    out, off = [], 0.0
    for k in plan.get("keep", []):
        s = segs.get(k["segment_id"])
        if not s:
            continue
        dur = float(s["end"]) - float(s["start"])
        out.append({"id": s["id"], "src_start": float(s["start"]), "src_end": float(s["end"]),
                    "out_start": round(off, 3), "out_end": round(off + dur, 3)})
        off += dur
    return out

def remap_words(words: List[Dict], ordered: List[Dict]) -> List[Dict]:
    out = []
    for seg in ordered:                       # emit in OUTPUT order (hook first)
        for w in words:
            ws, we = float(w["start"]), float(w["end"])
            if ws >= seg["src_start"] and we <= seg["src_end"]:
                shift = seg["out_start"] - seg["src_start"]
                out.append({"word": str(w["word"]), "start": round(ws + shift, 3),
                            "end": round(we + shift, 3)})
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_plan_compiler.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/plan_compiler.py backend/tests/video/test_plan_compiler.py
git commit -m "feat(director): timing remap after cut (critical unit)"
```

---

### Task 6: `plan_compiler.compile_plan` — cut the base + emit timeline recipe

**Files:**
- Modify: `backend/app/modules/video/plan_compiler.py`
- Test: `backend/tests/video/test_plan_compiler_compile.py`

**Interfaces:**
- Consumes: `ordered_segments`, `remap_words` (Task 5); `timeline.build_timeline`; ffmpeg via `FFMPEG_BINARY`.
- Produces: `compile_plan(plan, content_map, source_video, words, base, out_dir) -> Dict` returning `{"cut_video": str, "timeline": Dict, "words": List[Dict]}`.
  - Cut: for each ordered segment, `ffmpeg -ss src_start -to src_end -i source -c:v h264_nvenc … part_i.mp4`, then concat via a demuxer list file into `cut_video`. On ffmpeg failure raise `CompileError` (caller falls back).
  - Remap `words`; build captions with `captioning.group_into_phrases` on remapped `WordTiming`s.
  - `timeline` via `timeline.build_timeline(source_video=cut_video, duration=total, base={**base, "caption_style": plan["caption_style"], "source_video": cut_video}, captions=…, graphics=chips_from(plan["chip_words"]), sfx=[], music={"mood": plan["music_mood"], "gain_db": -20.0, "enabled": True}, broll=[])`.
  - `chip_words` → graphic clips `{"gtype":"keyword","text":w,"palette":"yellow","start":t,"end":t+1.4,"x":0.5,"y":0.24,"width":0.4,"scale":1.0,"anim":"pop","opacity":1.0,"rotate":0.0}` where `t` = first remapped-word time whose text contains `w` (skip if not found).

- [ ] **Step 1: Write the failing test** (unit — monkeypatch ffmpeg concat + build_timeline; assert wiring)

```python
# backend/tests/video/test_plan_compiler_compile.py
import app.modules.video.plan_compiler as pc

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "نتيجة"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1,
        "caption_style": "modern_dark", "music_mood": "upbeat",
        "chip_words": ["نتيجة"], "emphasis_words": []}
WORDS = [{"word": "نتيجة", "start": 5.0, "end": 5.5}, {"word": "مقدمة", "start": 1.0, "end": 1.4}]

def test_compile_plan_wires_timeline(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "_ffmpeg_cut_concat", lambda ordered, src, out: out)  # skip real ffmpeg
    captured = {}
    def fake_build(**kw): captured.update(kw); return {"version": 1, "tracks": [], **kw}
    monkeypatch.setattr(pc, "build_timeline", fake_build)
    res = pc.compile_plan(PLAN, CM, "src.mp4", WORDS, base={"quality": "fast"}, out_dir=str(tmp_path))
    assert res["timeline"]["base"]["caption_style"] == "modern_dark"
    assert abs(captured["duration"] - 8.0) < 1e-6                 # 2 kept * 4s
    chips = [g for g in captured["graphics"] if g["gtype"] == "keyword"]
    assert chips and chips[0]["text"] == "نتيجة" and abs(chips[0]["start"] - 1.0) < 1e-6
    assert [w["word"] for w in res["words"]] == ["نتيجة", "مقدمة"]  # hook-first order
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_plan_compiler_compile.py -v`
Expected: FAIL (`compile_plan`/`_ffmpeg_cut_concat`/`build_timeline` import missing).

- [ ] **Step 3: Write minimal implementation**

```python
# append to backend/app/modules/video/plan_compiler.py
import os, subprocess, uuid
from app.core.logging import get_logger
from app.modules.video.timeline import build_timeline
from app.modules.video.captioning import group_into_phrases
from app.domain.ports.media import WordTiming

logger = get_logger(__name__)

class CompileError(Exception):
    pass

def _ffmpeg_cut_concat(ordered, source_video, out_path):
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    d = os.path.dirname(out_path) or "."
    os.makedirs(d, exist_ok=True)
    parts, listfile = [], os.path.join(d, f"_cut_{uuid.uuid4().hex[:8]}.txt")
    for i, seg in enumerate(ordered):
        part = os.path.join(d, f"_part_{i}_{uuid.uuid4().hex[:6]}.mp4")
        cmd = [exe, "-hide_banner", "-y", "-ss", f'{seg["src_start"]:.3f}',
               "-to", f'{seg["src_end"]:.3f}', "-i", os.path.abspath(source_video),
               "-c:v", "h264_nvenc", "-c:a", "aac", "-pix_fmt", "yuv420p", part]
        if subprocess.run(cmd, capture_output=True, text=True).returncode != 0:
            raise CompileError(f"cut failed for segment {seg['id']}")
        parts.append(part)
    with open(listfile, "w", encoding="utf-8") as fh:
        for p in parts:
            fh.write(f"file '{os.path.abspath(p)}'\n")
    cc = [exe, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", listfile,
          "-c", "copy", "-movflags", "+faststart", os.path.abspath(out_path)]
    if subprocess.run(cc, capture_output=True, text=True).returncode != 0:
        raise CompileError("concat failed")
    return out_path

def _chips(chip_words, words):
    out = []
    for w in (chip_words or []):
        hit = next((x for x in words if w and w in str(x["word"])), None)
        if hit:
            out.append({"gtype": "keyword", "text": w, "palette": "yellow",
                        "start": round(float(hit["start"]), 3), "end": round(float(hit["start"]) + 1.4, 3),
                        "x": 0.5, "y": 0.24, "width": 0.4, "scale": 1.0,
                        "anim": "pop", "opacity": 1.0, "rotate": 0.0})
    return out

def compile_plan(plan, content_map, source_video, words, base, out_dir):
    ordered = ordered_segments(plan, content_map)
    if not ordered:
        raise CompileError("no kept segments")
    total = ordered[-1]["out_end"]
    cut_video = os.path.join(out_dir, f"director_cut_{uuid.uuid4().hex[:8]}.mp4")
    _ffmpeg_cut_concat(ordered, source_video, cut_video)
    rw = remap_words(words, ordered)
    phrases = group_into_phrases([WordTiming(w["word"], w["start"], w["end"]) for w in rw], 3)
    timeline = build_timeline(
        source_video=cut_video, duration=total,
        base={**base, "source_video": cut_video, "duration": total,
              "caption_style": plan.get("caption_style", "modern_dark")},
        captions=[{"start": p["start"], "end": p["end"], "text": p["text"]} for p in phrases],
        graphics=_chips(plan.get("chip_words"), rw), sfx=[],
        music={"mood": plan.get("music_mood", "neutral"), "gain_db": -20.0, "enabled": True},
        broll=[])
    return {"cut_video": cut_video, "timeline": timeline, "words": rw}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_plan_compiler_compile.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/plan_compiler.py backend/tests/video/test_plan_compiler_compile.py
git commit -m "feat(director): compile_plan cuts base + emits timeline recipe"
```

---

### Task 7: Schemas + API — submit with goal/length, approve-plan endpoint

**Files:**
- Modify: `backend/app/modules/video/schemas.py`
- Modify: `backend/app/modules/video/router.py:171-210` (add endpoint near render-timeline)
- Test: `backend/tests/video/test_director_api.py`

**Interfaces:**
- `schemas.py`: add `class DirectorGoal(BaseModel): goal: str = ""; length_hint: Optional[int] = None` and `class ApprovePlanRequest(BaseModel): length_hint: Optional[int] = None; regenerate: bool = False`.
- `router.py`: add `@router.post("/jobs/{job_id}/approve-plan", response_model=VideoJobOut, status_code=202)` → `service.approve_plan(workspace_id, project_id, job_id, req)`. The upload endpoint (`/upload`) gains optional form fields `goal: str = Form("")`, `length_hint: Optional[int] = Form(None)`, passed into the existing submit path.
- Consumes: `service.approve_plan` (Task 8).

- [ ] **Step 1: Write the failing test** (route registered + schema accepts fields)

```python
# backend/tests/video/test_director_api.py
from app.modules.video import schemas
def test_schemas_exist():
    schemas.DirectorGoal(goal="promo", length_hint=30)
    schemas.ApprovePlanRequest(length_hint=60, regenerate=True)

def test_route_registered():
    from app.modules.video.router import router
    paths = {r.path for r in router.routes}
    assert any(p.endswith("/approve-plan") for p in paths)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_api.py -v`
Expected: FAIL (schema/route missing).

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/schemas.py — add:
class DirectorGoal(BaseModel):
    goal: str = ""
    length_hint: Optional[int] = None

class ApprovePlanRequest(BaseModel):
    length_hint: Optional[int] = None
    regenerate: bool = False
```

```python
# backend/app/modules/video/router.py — add near render-timeline (import ApprovePlanRequest):
@router.post("/jobs/{job_id}/approve-plan", response_model=VideoJobOut, status_code=202)
async def approve_plan_endpoint(
    project_id: str, job_id: str, req: ApprovePlanRequest,
    ctx: AuthContext = Depends(get_auth_context),
    service: VideoService = Depends(get_video_service),
):
    return await service.approve_plan(ctx.workspace_id, project_id, job_id, req)
```
(Add `goal`/`length_hint` `Form(...)` params to `/upload` and thread into the recipe dict passed to the existing submit function — follow the existing Form-field pattern in that handler.)

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_api.py -v`
Expected: PASS. (`service.approve_plan` stub added in Task 8; if import fails, add the method signature returning `NotImplementedError` first, then implement in Task 8.)

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/schemas.py backend/app/modules/video/router.py backend/tests/video/test_director_api.py
git commit -m "feat(director): goal/length upload fields + approve-plan endpoint"
```

---

### Task 8: service.py — two-phase job (plan → approve → render)

**Files:**
- Modify: `backend/app/modules/video/service.py` (auto path in `_execute_caption_upload`; add `approve_plan`, `_execute_director_plan`, `_execute_director_render`)
- Test: `backend/tests/video/test_director_service.py`

**Interfaces:**
- Consumes: `content_map.build_content_map`, `director.plan_edit`, `plan_compiler.compile_plan`, existing `_progress`, `run_job`, `vision.*`, `emotion.detect_emotions`.
- Behaviour:
  - When `recipe.get("director")` is truthy AND `recipe.get("goal") is not None` and not yet planned: after transcription+vision, build content map, call `plan_edit`. On a Plan → store `job.recipe["plan"]`, `job.recipe["content_map"]`, render preview thumbnails (`_director_preview`), set `job.status = "awaiting_plan_approval"`, `job.stage = "Plan ready"`, `progress = 50`, commit, and **return** (do not render).
  - On `plan_edit` → None: log, fall back to the existing rule-based auto path unchanged (user still gets a video).
  - `approve_plan(workspace, project, job_id, req)`: load job; if `regenerate`, re-run `plan_edit` with `req.length_hint` and re-store; else compile the stored plan via `compile_plan`, then drive the existing render passes on `cut_video` (caption → chips/overlays → music), set `status="completed"`. Reuse the timeline-render execution path where possible.
- Produces: statuses `"awaiting_plan_approval"` (new) and normal `"completed"`. `VideoJobOut.recipe` already surfaces `plan`/`content_map`/`plan_preview` to the UI.

- [ ] **Step 1: Write the failing test** (planning phase sets awaiting status; fallback on None)

```python
# backend/tests/video/test_director_service.py  (async, mock plan_edit + compile)
import asyncio, app.modules.video.service as service

def test_director_plan_sets_awaiting(monkeypatch, director_job_fixture):
    monkeypatch.setattr(service, "plan_edit", _fake_async(return_value={"keep":[{"segment_id":0}],
        "hook_segment_id":0,"target_seconds":30,"caption_style":"modern_dark","music_mood":"upbeat",
        "chip_words":[],"emphasis_words":[],"broll_topics":[],"reasoning":"r"}))
    job = asyncio.run(_run_plan_phase(director_job_fixture))
    assert job.status == "awaiting_plan_approval"
    assert job.recipe["plan"]["hook_segment_id"] == 0

def test_director_plan_none_falls_back(monkeypatch, director_job_fixture):
    monkeypatch.setattr(service, "plan_edit", _fake_async(return_value=None))
    job = asyncio.run(_run_plan_phase(director_job_fixture))
    assert job.status in ("completed", "processing")   # took the rule-based path, never awaiting
    assert "plan" not in (job.recipe or {})
```
(Provide `director_job_fixture`, `_fake_async`, `_run_plan_phase` helpers in the test file, following existing `backend/tests/video/` harness patterns — reuse the in-memory repo/session used by other service tests.)

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_service.py -v`
Expected: FAIL (director branch/`approve_plan` missing).

- [ ] **Step 3: Write minimal implementation** — add the director branch in the auto section of `_execute_caption_upload`, plus `approve_plan`. (Wire into `run_job` dispatch like `timeline_render`. Import `content_map`, `director.plan_edit`, `plan_compiler`.) Keep the rule-based path as the else/fallback branch untouched.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/service.py backend/tests/video/test_director_service.py
git commit -m "feat(director): two-phase job — plan → approve → render + fallback"
```

---

### Task 9: `_director_preview` — cheap outline + thumbnail strip

**Files:**
- Modify: `backend/app/modules/video/service.py` (add `_director_preview` staticmethod)
- Test: `backend/tests/video/test_director_preview.py`

**Interfaces:**
- Produces: `_director_preview(source_video, plan, content_map, out_dir) -> Dict` = `{"outline": [{"segment_id","start","end","text"}], "target_seconds", "reasoning", "thumbnails": [urls]}`. Thumbnails = one ffmpeg frame at each kept segment midpoint (best-effort; empty list on failure — never raises).

- [ ] **Step 1: Write the failing test** (outline built from plan; thumbnails tolerate ffmpeg absence)

```python
def test_preview_outline(monkeypatch):
    monkeypatch.setattr(service, "_extract_thumb", lambda *a, **k: None)  # force no thumbs
    prev = service.VideoService._director_preview("src.mp4", PLAN, CM, "/tmp")
    assert prev["target_seconds"] == PLAN["target_seconds"]
    assert [o["segment_id"] for o in prev["outline"]] == [k["segment_id"] for k in PLAN["keep"]]
    assert prev["thumbnails"] == []
```

- [ ] **Step 2: Run test to verify it fails** → FAIL (`_director_preview` missing).
- [ ] **Step 3: Write minimal implementation** (build outline from `plan["keep"]` + segment lookup; call `_extract_thumb` per kept midpoint inside try/except).
- [ ] **Step 4: Run test to verify it passes** → PASS.
- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/video/service.py backend/tests/video/test_director_preview.py
git commit -m "feat(director): plan preview outline + thumbnail strip"
```

---

### Task 10: Frontend — Director plan card (goal input + preview + approve)

**Files:**
- Modify: `frontend/src/lib/api.ts` (add `approvePlan(projectId, jobId, body)`; add `goal`/`length_hint` to the upload call; extend job `recipe` type with `plan`/`plan_preview`)
- Create: `frontend/src/components/director-plan.tsx`
- Modify: `frontend/src/components/video-tab.tsx` (render `<DirectorPlan>` when `job.status === "awaiting_plan_approval"`)

**Interfaces:**
- `DirectorPlan` props: `{ job, onApprove(lengthHint?), onRegenerate(lengthHint?) }`. Shows reasoning, target length, the kept-segment outline + thumbnail strip, a length control (30/60/90/full), and Approve / Regenerate buttons wired to `api.approvePlan`.
- A goal text input + length pick on the upload form, sent with the auto-montage upload.

- [ ] **Step 1: Add the API method + types** in `api.ts` (`approvePlan` → `POST …/jobs/{id}/approve-plan`; upload gains `goal`,`length_hint`).
- [ ] **Step 2: Build `director-plan.tsx`** rendering the preview + approve/regenerate.
- [ ] **Step 3: Gate it in `video-tab.tsx`** on `status === "awaiting_plan_approval"` (mirror the existing timeline gating).
- [ ] **Step 4: Verify** — `cd frontend; $env:NEXT_PUBLIC_API_URL="/api/v1"; npx tsc --noEmit; npx eslint src/components/director-plan.tsx src/components/video-tab.tsx src/lib/api.ts; npm run build` (PowerShell; Next 16 build does NOT run eslint — run it separately). Expected: tsc 0, eslint clean, build success.
- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/components/director-plan.tsx frontend/src/components/video-tab.tsx
git commit -m "feat(director): frontend goal input + plan-approval card"
```

---

### Task 11: End-to-end integration + real-clip smoke

**Files:**
- Test: `backend/tests/video/test_director_e2e.py` (marked `@pytest.mark.integration`, uses a tiny generated clip + mocked `plan_edit`)

**Interfaces:** Consumes all prior tasks. No new production code unless a wiring bug surfaces.

- [ ] **Step 1: Write the integration test** — generate a 12s lavfi clip; build a content map from synthetic words; feed a canned Plan (mock `plan_edit`); run `compile_plan`; assert `cut_video` exists, ffprobe duration ≈ Σ kept, and the timeline recipe passes `timeline.normalize` without dropping the base.
- [ ] **Step 2: Run it** → `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_director_e2e.py -v -m integration`. Expected: PASS.
- [ ] **Step 3: Run the full video suite** → `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`. Expected: all green.
- [ ] **Step 4: Commit**

```bash
git add backend/tests/video/test_director_e2e.py
git commit -m "test(director): end-to-end cut→compile→timeline integration"
```

---

## Self-Review

**Spec coverage:**
- §4 architecture (3 units) → Tasks 1–2 (content_map), 3–4 (director), 5–6 (plan_compiler). ✅
- §5.1 Content Map → Task 2. §5.2 Plan schema → Tasks 3–4. §5.3 timeline reuse → Task 6. ✅
- §6 components → Tasks 1–6. ✅
- §7 validation/fallback → Task 3 (normalize) + Task 8 (fallback to rule-based on None). ✅
- §8 timing remap + invariants → Task 5 (property tests). ✅
- §9 two-phase job flow + endpoint → Tasks 7–8. §9 preview → Task 9. Frontend → Task 10. ✅
- §10 testing → each task is TDD; Task 11 = integration. ✅
- §11 success criteria → validated by Task 11 + manual smoke after Task 10. ✅

**Placeholder scan:** Tasks 8 and 10 describe wiring steps at a higher level than 1–7 (they thread into large existing files following established patterns — `timeline_render` for service, timeline gating for the frontend) rather than pasting the full 200-line diff; every new signature they introduce (`approve_plan`, `_director_preview`, `DirectorPlan` props, `approvePlan`) is named with types. Acceptable — no `TBD`/"handle edge cases".

**Type consistency:** `build_content_map` → dict with `segments[].id` consumed by `normalize_plan`/`ordered_segments`; Plan keys (`keep[].segment_id`, `hook_segment_id`, `chip_words`, `caption_style`, `music_mood`, `target_seconds`) are identical across Tasks 3/4/5/6; `compile_plan` returns `{cut_video, timeline, words}` consumed by Task 8. Consistent. ✅
