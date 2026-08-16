# Video Understanding + Multi-Output (Full Montage & Reels) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One upload produces a cached deep *understanding* of the video, and from it a **full montage plus up to 4 reels** (each with its own hook, animations and SFX) — all previewable with zero rendering, and all cut on an **editable video track** instead of a burned file.

**Architecture:** Three new pure modules (`ripple.py` timing math, `understanding.py` perception assembly, `reels.py` candidate+plan) plus a `VisionCaptioner` port with a Florence-2 adapter. The timeline gains a sixth track kind, `video`; every cut — the AI's and the human's — becomes clips on that track, and the renderer cuts from it with a content-hash cache. A new `VideoSource` row owns the file + understanding; each output is a `VideoJob` in the new `planned` status holding its own timeline.

**Tech Stack:** Python 3.10 (`backend/.venv310`), FastAPI, SQLAlchemy 2.0 async, faster-whisper, ffmpeg (`FFMPEG_BINARY`), OpenCV (headless), Florence-2 via transformers, the existing LLM gateway, pytest. Frontend Next.js 16 / React 19 / Tailwind v4.

## Global Constraints

- **Commit only on the feature branch `feat/video-understanding-reels`; NEVER push, NEVER touch `main`.** (Decided 2026-08-16: the founder first asked for no commits at all, then approved committing inside an isolated branch so the per-task review loop has real diffs to read.) One commit per task at the end of its green test run, message ending with the project's `Co-Authored-By` trailer. `git push` is forbidden without an explicit new request.
- **Never break a render.** Every model/LLM/vision step is best-effort; on failure fall back and record it in `understanding["layers_ok"]`. The user always gets outputs.
- **The LLM decides *what* and *why*; deterministic code owns timing math and pixels.** No LLM output reaches the renderer without a `normalize_*` pass.
- **Understanding always runs on the ORIGINAL video. Every cut lives on the timeline, never in a file.**
- **Egyptian-colloquial** for every user-facing string and every LLM prompt.
- **Free/local models only** (no paid cloud APIs). GPU ceiling is an **RTX 3070, 8 GB** — models run sequentially with an explicit `unload()` between stages, never co-resident.
- **Model weights live inside the project** (`backend/models/…`, gitignored) for portability.
- Run tests with `backend/.venv310/Scripts/python.exe -m pytest`. `pytest.ini` sets `testpaths = tests` and defines an `integration` marker for real-ffmpeg/GPU/network tests.
- **Schema:** `backend/alembic/versions/` is empty — there are no migrations. New tables appear via `database.create_all()`; new columns on existing tables MUST be added to `_DEV_COLUMNS` in `backend/app/core/database.py` or existing installs break.
- `WordTiming` (`app/domain/ports/media.py`) is a dataclass `{word: str, start: float, end: float}`. Word dicts passed around the video module are `{"word","start","end"}`.
- **Run the backend without `--reload` while testing. Build the frontend from PowerShell, never Git Bash** (MSYS2 mangles `/api/v1` into a filesystem path and every fetch throws).

---

## File Structure

**New backend files**
| File | Responsibility |
|---|---|
| `backend/app/modules/video/ripple.py` | Pure video-track timing math: output↔source mapping, `ripple()`. Zero I/O. |
| `backend/app/modules/video/understanding.py` | Assembles the one cached understanding artifact from existing detectors + the captioner. |
| `backend/app/modules/video/reels.py` | Deterministic candidate windows + the LLM reel planner + plan normalization. |
| `backend/app/providers/vision/__init__.py` | `get_captioner()` factory (returns `None` when disabled/unavailable). |
| `backend/app/providers/vision/florence.py` | Florence-2-large adapter implementing `VisionCaptioner`. |
| `backend/app/infrastructure/repositories/video_source_repo.py` | `VideoSourceRepository`. |

**Modified backend files**
| File | Change |
|---|---|
| `app/modules/video/timeline.py` | `video` track kind, `_norm_video`, `video_clips()` accessor, duration derived from the video track |
| `app/modules/video/plan_compiler.py` | `compile_plan` emits video clips instead of cutting a file; `_ffmpeg_cut_concat` stays, now called by the renderer |
| `app/modules/video/service.py` | source flow (understand → plan → `planned` jobs), renderer step 0 (cut from the video track, cached), delete `_execute_director_render` |
| `app/modules/video/router.py`, `schemas.py` | `/sources` endpoints, `/jobs/{id}/render` |
| `app/infrastructure/models/video.py` | `VideoSource` model + new `VideoJob` columns |
| `app/core/database.py` | `_DEV_COLUMNS["video_jobs"]` gains the new columns |
| `app/domain/ports/media.py` | `VisionCaptioner` protocol |

**Modified frontend files**
| File | Change |
|---|---|
| `src/components/video-outputs.tsx` *(new)* | Outputs grid + inline render-free preview player |
| `src/components/timeline-editor.tsx` | Video lane + seek-jumping preview |
| `src/components/video-tab.tsx` | Render the outputs grid after upload |
| `src/lib/api.ts` | Source/output types + the new endpoints |

**Test files:** `backend/tests/video/test_timeline_video_track.py`, `test_ripple.py`, `test_plan_compiler_video_track.py`, `test_understanding.py`, `test_reels.py`, `test_source_api.py`, `test_reels_e2e.py`.

---

### Task 1: `timeline.py` — the `video` track kind

**Files:**
- Modify: `backend/app/modules/video/timeline.py`
- Test: `backend/tests/video/test_timeline_video_track.py`

**Interfaces:**
- Produces: `_norm_video(clips: List[Dict], default_src: str) -> List[Dict]` — each clip `{src, src_start, src_end, out_start, out_end, reason?}`. **Output offsets are ALWAYS recomputed from clip order**, never trusted from input; that single rule is what makes Task 2 simple. Drops clips shorter than 0.15 s or with no resolvable `src`.
- Produces: `video_clips(tl: Dict) -> List[Dict]` — the video track, or a **back-compat synthetic single clip** `[0, duration)` over `base.source_video` when a timeline has no video track.
- Changes: `normalize()` gains `"video"` as the FIRST track in the output list, and when an explicit video track exists the timeline `duration` becomes the sum of its clip durations.
- Consumed by: Tasks 2, 3, 4, 12.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_timeline_video_track.py
from app.modules.video import timeline as tl

BASE = {"source_video": "src.mp4"}

def test_norm_video_recomputes_offsets_and_drops_tiny():
    clips = [
        {"src": "a.mp4", "src_start": 10.0, "src_end": 14.0, "out_start": 99.0, "out_end": 99.0},
        {"src_start": 0.0, "src_end": 0.05},                      # too short → dropped
        {"src_start": 2.0, "src_end": 5.0, "reason": "setup"},    # inherits default src
    ]
    out = tl._norm_video(clips, "src.mp4")
    assert [c["src"] for c in out] == ["a.mp4", "src.mp4"]
    assert out[0]["out_start"] == 0.0 and out[0]["out_end"] == 4.0   # offsets ignored, recomputed
    assert out[1]["out_start"] == 4.0 and out[1]["out_end"] == 7.0
    assert out[1]["reason"] == "setup"

def test_normalize_duration_comes_from_video_track():
    raw = {"duration": 999.0, "base": BASE, "tracks": [
        {"kind": "video", "clips": [{"src_start": 0.0, "src_end": 4.0},
                                    {"src_start": 10.0, "src_end": 16.0}]},
        {"kind": "caption", "clips": [{"start": 1.0, "end": 2.0, "text": "hi"}]},
    ]}
    norm = tl.normalize(raw)
    assert norm["duration"] == 10.0                    # 4 + 6, not 999
    assert norm["tracks"][0]["kind"] == "video"
    assert len(tl.track(norm, "video")) == 2

def test_video_clips_backcompat_for_legacy_timeline():
    legacy = tl.normalize({"duration": 12.5, "base": BASE, "tracks": [
        {"kind": "caption", "clips": []}]})
    vc = tl.video_clips(legacy)
    assert len(vc) == 1
    assert vc[0] == {"src": "src.mp4", "src_start": 0.0, "src_end": 12.5,
                     "out_start": 0.0, "out_end": 12.5}

def test_video_clips_returns_empty_when_no_source():
    assert tl.video_clips({"duration": 0.0, "base": {}, "tracks": []}) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_timeline_video_track.py -v`
Expected: FAIL with `AttributeError: module 'app.modules.video.timeline' has no attribute '_norm_video'`.

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/timeline.py

# 1) extend the tuple near the top of the file
_TRACK_KINDS = ("video", "caption", "graphic", "sfx", "music", "broll")

# 2) add the normalizer (place it above _norm_captions)
_MIN_CLIP = 0.15


def _norm_video(clips: List[Dict], default_src: str) -> List[Dict]:
    """Video-track clips with output offsets RECOMPUTED from order. Input out_* is
    ignored on purpose — order is the single source of truth for placement."""
    out: List[Dict] = []
    off = 0.0
    for c in (clips or []):
        src = str(c.get("src") or default_src or "").strip()
        if not src:
            continue
        ss = max(0.0, _f(c.get("src_start")))
        se = _f(c.get("src_end"), ss)
        if se - ss < _MIN_CLIP:
            continue
        d = se - ss
        clip = {"src": src, "src_start": round(ss, 3), "src_end": round(se, 3),
                "out_start": round(off, 3), "out_end": round(off + d, 3)}
        if c.get("reason"):
            clip["reason"] = str(c["reason"])[:160]
        out.append(clip)
        off += d
    return out


def video_clips(tl: Dict) -> List[Dict]:
    """The video track, or a synthetic whole-file clip for legacy timelines that
    have none. Empty only when there is genuinely no source."""
    clips = track(tl, "video")
    if clips:
        return clips
    src = str((tl.get("base") or {}).get("source_video") or "")
    dur = _f(tl.get("duration"), 0.0)
    if not src or dur <= 0:
        return []
    return [{"src": src, "src_start": 0.0, "src_end": round(dur, 3),
             "out_start": 0.0, "out_end": round(dur, 3)}]
```

Then rewire `normalize()` so the video track is resolved **before** everything else clamps to `dur`:

```python
    tracks_in = {t.get("kind"): (t.get("clips") or []) for t in (raw.get("tracks") or [])}
    vids = _norm_video(tracks_in.get("video", []), str(base.get("source_video") or ""))
    if vids:
        dur = max(0.1, vids[-1]["out_end"])      # the cut IS the duration
    out_tracks: List[Dict] = [{"kind": "video", "clips": vids}]
    out_tracks.append({"kind": "caption", "clips": _norm_captions(tracks_in.get("caption", []), dur)})
    # …the remaining four appends stay exactly as they are…
```

Note `base["fx"] = _norm_fx(fx, dur)` currently runs before this; move that line to just after `dur` is finalised so beat times clamp against the real duration.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_timeline_video_track.py backend/tests/video/ -v`
Expected: PASS (4 new tests) and all 18 pre-existing tests still green.

- [ ] **Step 5: Checkpoint (no commit)**

State which files changed and paste the pytest summary line. Do **not** run `git add` or `git commit`.

---

### Task 2: `ripple.py` — output↔source mapping (the critical unit)

**Files:**
- Create: `backend/app/modules/video/ripple.py`
- Test: `backend/tests/video/test_ripple.py`

**Interfaces:**
- Consumes: `timeline.video_clips`, `timeline._norm_video` (Task 1).
- Produces:
  - `total_duration(vclips: List[Dict]) -> float`
  - `out_to_src(vclips: List[Dict], t: float) -> Optional[Tuple[str, float]]` — output time → `(src, src_time)`; `None` when `t` lands in no clip.
  - `src_to_out(vclips: List[Dict], src: str, st: float) -> Optional[float]` — first clip containing `(src, st)`; `None` if the footage was removed.
  - `ripple(timeline: Dict, new_video_clips: List[Dict]) -> Dict` — returns a new timeline whose `video` track is `new_video_clips` (normalized) and whose `caption`/`graphic`/`sfx`/`broll` clips have been re-timed; unmappable clips are dropped. The `music` track passes through untouched. `base` is **deep-copied**, and its `fx.glitch_beats` / `fx.shake_beats` / `fx.blur_cuts` — which are output times, not track clips — are re-timed the same way, dropping beats whose footage is gone; every other `base` key is unchanged. Clip output ranges are **half-open** `[out_start, out_end)` (last clip inclusive) so a clip starting exactly on a cut belongs to the incoming piece.
- Invariants (property-tested): total duration == Σ video-clip durations · no clip outside `[0, total]` · removing a video clip removes exactly the layer clips inside it · order preserved within a surviving video clip · unchanged video track ⇒ identity.
- Consumed by: Tasks 4, 12.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_ripple.py
from app.modules.video import ripple as rp
from app.modules.video import timeline as tl

SRC = "src.mp4"

def _tl(vclips, caps=(), gfx=()):
    return tl.normalize({
        "duration": 0.0, "base": {"source_video": SRC},
        "tracks": [
            {"kind": "video", "clips": list(vclips)},
            {"kind": "caption", "clips": [{"start": s, "end": e, "text": t} for s, e, t in caps]},
            {"kind": "graphic", "clips": [{"gtype": "sticker", "file": "fire",
                                           "start": s, "end": e} for s, e in gfx]},
        ]})

# whole clip 0-30 kept as three 10s pieces, in order
THREE = [{"src_start": 0.0, "src_end": 10.0},
         {"src_start": 10.0, "src_end": 20.0},
         {"src_start": 20.0, "src_end": 30.0}]

def test_total_duration():
    assert rp.total_duration(tl._norm_video(THREE, SRC)) == 30.0

def test_out_to_src_and_back_roundtrip():
    v = tl._norm_video(THREE, SRC)
    assert rp.out_to_src(v, 12.0) == (SRC, 12.0)
    assert rp.src_to_out(v, SRC, 12.0) == 12.0
    assert rp.out_to_src(v, 999.0) is None

def test_reorder_moves_layer_clips_with_their_footage():
    before = _tl(THREE, caps=[(1.0, 2.0, "first"), (21.0, 22.0, "third")])
    reordered = [THREE[2], THREE[0], THREE[1]]          # hook-to-front
    after = rp.ripple(before, reordered)
    caps = tl.track(after, "caption")
    assert {c["text"] for c in caps} == {"first", "third"}
    by = {c["text"]: c for c in caps}
    assert by["third"]["start"] == 1.0       # 21.0 was 1s into the 20-30 piece, now at 0-10
    assert by["first"]["start"] == 11.0      # 1.0 was 1s into 0-10, now the second piece
    assert after["duration"] == 30.0

def test_removing_footage_drops_exactly_its_layer_clips():
    before = _tl(THREE, caps=[(1.0, 2.0, "a"), (12.0, 13.0, "b"), (22.0, 23.0, "c")],
                 gfx=[(12.5, 13.5)])
    after = rp.ripple(before, [THREE[0], THREE[2]])     # middle piece removed
    assert [c["text"] for c in tl.track(after, "caption")] == ["a", "c"]
    assert tl.track(after, "graphic") == []             # the sticker lived in the removed piece
    assert tl.track(after, "caption")[1]["start"] == 12.0   # 22.0 → 2s into the new 2nd piece
    assert after["duration"] == 20.0

def test_identity_when_video_track_unchanged():
    before = _tl(THREE, caps=[(1.0, 2.0, "a"), (25.0, 26.0, "b")])
    after = rp.ripple(before, tl.track(before, "video"))
    assert tl.track(after, "caption") == tl.track(before, "caption")
    assert after["duration"] == before["duration"]

def test_no_clip_lands_outside_the_new_duration():
    before = _tl(THREE, caps=[(s / 2.0, s / 2.0 + 0.9, f"c{s}") for s in range(0, 58)])
    after = rp.ripple(before, [THREE[1]])               # keep only 10-20
    total = after["duration"]
    assert total == 10.0
    for c in tl.track(after, "caption"):
        assert 0.0 <= c["start"] <= total and c["end"] <= total

def test_trimming_a_clip_shortens_and_shifts():
    before = _tl(THREE, caps=[(25.0, 26.0, "late")])
    trimmed = [{"src_start": 0.0, "src_end": 5.0}, THREE[1], THREE[2]]
    after = rp.ripple(before, trimmed)
    assert after["duration"] == 25.0
    assert tl.track(after, "caption")[0]["start"] == 20.0   # 25.0 → 5s into the 20-30 piece
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_ripple.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.modules.video.ripple'`.

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/ripple.py
"""Video-track timing math — the one place a cut is allowed to move other clips.

`ripple` re-times every caption / graphic / sfx / broll clip when the video track
changes (trim, delete, reorder). It maps each clip's OUTPUT time back to SOURCE time
through the OLD video track, then forward to a new output time through the NEW one.
Footage that no longer survives takes its layer clips with it.

Pure and deterministic — no I/O, no ffmpeg, no LLM. This generalises
plan_compiler.remap_words from words to every track. See the spec §8.2.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app.modules.video.timeline import _norm_video, track, video_clips

_EPS = 1e-6
_RIPPLED_KINDS = ("caption", "graphic", "sfx", "broll")


def total_duration(vclips: List[Dict]) -> float:
    return round(float(vclips[-1]["out_end"]), 3) if vclips else 0.0


def out_to_src(vclips: List[Dict], t: float) -> Optional[Tuple[str, float]]:
    """Output time → (src, source time). None when t falls in no clip."""
    for c in vclips:
        if c["out_start"] - _EPS <= t <= c["out_end"] + _EPS:
            return c["src"], round(c["src_start"] + (t - c["out_start"]), 4)
    return None


def src_to_out(vclips: List[Dict], src: str, st: float) -> Optional[float]:
    """(src, source time) → output time, using the FIRST clip that contains it.
    None when that footage is no longer on the track."""
    for c in vclips:
        if c["src"] == src and c["src_start"] - _EPS <= st <= c["src_end"] + _EPS:
            return round(c["out_start"] + (st - c["src_start"]), 4)
    return None


def _remap_point(old: List[Dict], new: List[Dict], t: float) -> Optional[float]:
    hit = out_to_src(old, t)
    if hit is None:
        return None
    return src_to_out(new, hit[0], hit[1])


def ripple(timeline: Dict, new_video_clips: List[Dict]) -> Dict:
    """Return a new timeline with `new_video_clips` as its video track and every other
    timed clip re-timed onto it. Never raises; never mutates the input."""
    old = video_clips(timeline)
    default_src = str((timeline.get("base") or {}).get("source_video") or "")
    new = _norm_video(new_video_clips, default_src)
    total = total_duration(new)

    out_tracks: List[Dict] = [{"kind": "video", "clips": new}]
    for kind in _RIPPLED_KINDS:
        moved: List[Dict] = []
        for clip in track(timeline, kind):
            ns = _remap_point(old, new, float(clip.get("start", 0.0)))
            if ns is None:
                continue                       # its footage was removed
            c = dict(clip)
            c["start"] = round(ns, 3)
            if clip.get("end") is not None:
                ne = _remap_point(old, new, float(clip["end"]))
                length = float(clip["end"]) - float(clip.get("start", 0.0))
                # A clip spanning a cut boundary can map its end before its start
                # (or nowhere). Keep it whole by re-deriving the end from its length,
                # clamped to the piece it now sits in.
                if ne is None or ne <= ns:
                    piece_end = next((v["out_end"] for v in new
                                      if v["out_start"] - _EPS <= ns <= v["out_end"] + _EPS), total)
                    ne = min(piece_end, ns + length)
                c["end"] = round(min(total, max(ns + 0.05, ne)), 3)
            moved.append(c)
        moved.sort(key=lambda x: x["start"])
        out_tracks.append({"kind": kind, "clips": moved})
    out_tracks.append({"kind": "music", "clips": [dict(m) for m in track(timeline, "music")]})

    order = {"video": 0, "caption": 1, "graphic": 2, "sfx": 3, "music": 4, "broll": 5}
    out_tracks.sort(key=lambda t: order[t["kind"]])
    return {"version": timeline.get("version", 1), "duration": total,
            "base": dict(timeline.get("base") or {}), "tracks": out_tracks}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_ripple.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Checkpoint (no commit)**

Report the pytest summary. This is the highest-risk unit in the plan — if any invariant test fails, fix `ripple.py`, never the test.

---

### Task 3: `plan_compiler` emits video clips instead of cutting a file

**Files:**
- Modify: `backend/app/modules/video/plan_compiler.py:101-125` (`compile_plan`)
- Test: `backend/tests/video/test_plan_compiler_video_track.py`

**Interfaces:**
- Consumes: `ordered_segments`, `remap_words`, `_chips` (all already in the file, unchanged); `timeline.build_timeline`.
- Produces: `compile_plan(plan, content_map, source_video, words, base, out_dir) -> Dict` returning **`{"timeline": Dict, "words": List[Dict]}`** — the `cut_video` key is **gone**. The timeline's video track is built from `ordered_segments`, carrying each keep's `reason`. `base["source_video"]` stays the ORIGINAL source.
- `_ffmpeg_cut_concat` stays in this module untouched; Task 4's renderer imports it.
- Consumed by: Tasks 4, 10.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_plan_compiler_video_track.py
import app.modules.video.plan_compiler as pc
from app.modules.video import timeline as tl

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "نتيجة"}]}
PLAN = {"keep": [{"segment_id": 1, "reason": "أقوى ادعاء"}, {"segment_id": 0, "reason": "تأسيس"}],
        "hook_segment_id": 1, "caption_style": "modern_dark", "music_mood": "upbeat",
        "chip_words": ["نتيجة"], "emphasis_words": []}
WORDS = [{"word": "نتيجة", "start": 5.0, "end": 5.5}, {"word": "مقدمة", "start": 1.0, "end": 1.4}]

def test_compile_plan_writes_a_video_track_and_never_cuts(monkeypatch, tmp_path):
    def _boom(*a, **k):
        raise AssertionError("compile_plan must NOT invoke ffmpeg any more")
    monkeypatch.setattr(pc, "_ffmpeg_cut_concat", _boom)
    res = pc.compile_plan(PLAN, CM, "src.mp4", WORDS,
                          base={"quality": "fast"}, out_dir=str(tmp_path))
    assert "cut_video" not in res
    vids = tl.track(res["timeline"], "video")
    assert [(v["src_start"], v["src_end"]) for v in vids] == [(4.0, 8.0), (0.0, 4.0)]
    assert vids[0]["out_start"] == 0.0 and vids[1]["out_start"] == 4.0
    assert vids[0]["reason"] == "أقوى ادعاء"
    assert res["timeline"]["duration"] == 8.0
    assert res["timeline"]["base"]["source_video"] == "src.mp4"   # ORIGINAL, not a cut file
    assert [w["word"] for w in res["words"]] == ["نتيجة", "مقدمة"]

def test_compile_plan_raises_on_empty_keep(tmp_path):
    import pytest
    with pytest.raises(pc.CompileError):
        pc.compile_plan({"keep": [{"segment_id": 99}]}, CM, "src.mp4", WORDS, {}, str(tmp_path))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_plan_compiler_video_track.py -v`
Expected: FAIL — the current `compile_plan` calls `_ffmpeg_cut_concat` (the monkeypatched `_boom` raises).

- [ ] **Step 3: Write minimal implementation**

Replace the body of `compile_plan` (keep the rest of the file as-is):

```python
def compile_plan(plan: Dict, content_map: Dict, source_video: str, words: List[Dict],
                 base: Dict, out_dir: str) -> Dict:
    """Turn an approved Plan into a timeline whose VIDEO TRACK is the cut. Nothing is
    encoded here — the renderer materialises the cut from the track, so every decision
    stays editable. Returns {timeline, words}; raises CompileError on an empty plan."""
    ordered = ordered_segments(plan, content_map)
    if not ordered:
        raise CompileError("no kept segments")
    total = ordered[-1]["out_end"]
    reasons = {k["segment_id"]: str(k.get("reason", "")) for k in plan.get("keep", [])}
    video = [{"src": source_video, "src_start": s["src_start"], "src_end": s["src_end"],
              "reason": reasons.get(s["id"], "")} for s in ordered]
    rw = remap_words(words, ordered)
    phrases = group_into_phrases([WordTiming(w["word"], w["start"], w["end"]) for w in rw], 3)
    timeline = build_timeline(
        source_video=source_video, duration=total,
        base={**base, "source_video": source_video, "duration": total,
              "caption_style": plan.get("caption_style", "modern_dark")},
        captions=[{"start": p["start"], "end": p["end"], "text": p["text"]} for p in phrases],
        graphics=_chips(plan.get("chip_words"), rw), sfx=[],
        music={"mood": plan.get("music_mood", "neutral"), "gain_db": -20.0, "enabled": True},
        broll=[], video=video)
    logger.info("compile_plan: %d seg → %.1fs on the video track, %d phrases",
                len(ordered), total, len(phrases))
    return {"timeline": timeline, "words": rw}
```

`build_timeline` needs the new keyword. In `timeline.py`, add `video: Optional[List[Dict]] = None` to its signature and prepend the track:

```python
    tracks: List[Dict] = [
        {"kind": "video", "clips": _norm_video(video or [], source_video)},
        {"kind": "caption", "clips": [...]},   # …the existing five entries unchanged…
    ]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`
Expected: PASS. `test_plan_compiler_compile.py` asserts `res["timeline"]["base"]["caption_style"]` and the chip/word wiring — all still true. If it asserts on `cut_video`, update that assertion to the new contract.

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 4: Renderer materialises the cut from the video track (with a cache)

**Files:**
- Modify: `backend/app/modules/video/service.py` — `_execute_timeline_render` (add step 0), delete `_execute_director_render`, drop the `director_render` branch in `run_job`
- Test: `backend/tests/video/test_render_source_prep.py`

**Interfaces:**
- Consumes: `timeline.video_clips` (Task 1), `plan_compiler._ffmpeg_cut_concat` (unchanged).
- Produces: `VideoService._prepare_source(tl: Dict, cuts_dir: str) -> str` (staticmethod) — returns the path the render passes should read. If the timeline has **no explicit** `video` track it returns `base["source_video"]` unchanged (legacy, zero cost). Otherwise it cuts+concats into `cuts_dir/cut_<sha1>.mp4`, keyed by a SHA-1 of the video clips, and **reuses the file when it already exists**.
- Consumed by: Tasks 10, 13.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_render_source_prep.py
import os
import app.modules.video.service as service
from app.modules.video import timeline as tl
from app.modules.video.service import VideoService

def _tl(vclips):
    return tl.normalize({"duration": 0.0, "base": {"source_video": "src.mp4"},
                         "tracks": [{"kind": "video", "clips": vclips}]})

def test_legacy_timeline_uses_the_source_untouched(tmp_path):
    legacy = tl.normalize({"duration": 9.0, "base": {"source_video": "src.mp4"}, "tracks": []})
    assert VideoService._prepare_source(legacy, str(tmp_path)) == "src.mp4"

def test_cut_is_cached_by_video_track_hash(monkeypatch, tmp_path):
    calls = []
    def fake_cut(ordered, source, out_path):
        calls.append(out_path)
        open(out_path, "wb").write(b"x")
        return out_path
    monkeypatch.setattr(service, "_ffmpeg_cut_concat", fake_cut)
    t = _tl([{"src_start": 0.0, "src_end": 2.0}, {"src_start": 8.0, "src_end": 10.0}])
    first = VideoService._prepare_source(t, str(tmp_path))
    second = VideoService._prepare_source(t, str(tmp_path))
    assert first == second and os.path.exists(first)
    assert len(calls) == 1                       # second call hit the cache

def test_a_different_cut_gets_a_different_file(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_ffmpeg_cut_concat",
                        lambda o, s, p: (open(p, "wb").write(b"x"), p)[1])
    a = VideoService._prepare_source(_tl([{"src_start": 0.0, "src_end": 2.0}]), str(tmp_path))
    b = VideoService._prepare_source(_tl([{"src_start": 3.0, "src_end": 5.0}]), str(tmp_path))
    assert a != b
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_render_source_prep.py -v`
Expected: FAIL — `_prepare_source` does not exist and `service._ffmpeg_cut_concat` is not importable.

- [ ] **Step 3: Write minimal implementation**

Add the module-level import near the other video imports in `service.py` so tests can monkeypatch it on the service module:

```python
from app.modules.video.plan_compiler import _ffmpeg_cut_concat
```

Add the staticmethod to `VideoService`:

```python
    @staticmethod
    def _prepare_source(tl: dict, cuts_dir: str) -> str:
        """The file the render passes should read. A timeline WITH a video track is
        materialised by cutting+concatenating its clips, cached under a hash of the
        track so a caption-only edit never re-cuts. Legacy timelines (no video track)
        return their source untouched."""
        import hashlib
        import json as _json

        from app.modules.video import timeline as tl_lib

        explicit = tl_lib.track(tl, "video")
        if not explicit:
            return str((tl.get("base") or {}).get("source_video") or "")
        clips = tl_lib.video_clips(tl)
        key = hashlib.sha1(
            _json.dumps([[c["src"], c["src_start"], c["src_end"]] for c in clips],
                        sort_keys=True).encode()).hexdigest()[:16]
        os.makedirs(cuts_dir, exist_ok=True)
        out_path = os.path.join(cuts_dir, f"cut_{key}.mp4")
        if os.path.exists(out_path):
            logger.info("cut cache hit: %s", out_path)
            return out_path
        ordered = [{"id": i, "src_start": c["src_start"], "src_end": c["src_end"],
                    "out_start": c["out_start"], "out_end": c["out_end"]}
                   for i, c in enumerate(clips)]
        return _ffmpeg_cut_concat(ordered, clips[0]["src"], out_path)
```

In `_execute_timeline_render`, replace the source resolution:

```python
        # was: source = base.get("source_video")
        cuts_dir = os.path.join(settings.storage_dir, "cuts")
        try:
            source = VideoService._prepare_source(tl, cuts_dir)
        except Exception as exc:  # noqa: BLE001 — a failed cut must not lose the render
            logger.warning("cut failed (%s); rendering the full source", exc)
            source = str(base.get("source_video") or "")
        if not source or not os.path.exists(source):
            raise BadRequestError("The source video for this timeline is no longer available.")
```

Then delete `_execute_director_render` entirely and remove its `elif mode == "director_render":` branch from `run_job`. `_execute_director_replan` stays (Task 10 retires it).

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`
Expected: PASS. `test_director_api.py` / `test_director_e2e.py` may reference `director_render` — update them to the new single `timeline_render` path rather than reinstating the deleted method.

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 5: `VisionCaptioner` port + Florence-2 adapter

**Files:**
- Modify: `backend/app/domain/ports/media.py`
- Create: `backend/app/providers/vision/__init__.py`, `backend/app/providers/vision/florence.py`
- Test: `backend/tests/video/test_vision_captioner.py`

**Interfaces:**
- Produces (port): `VisionCaptioner` Protocol with `name: str`, `caption_frames(video_path: str, times: List[float]) -> List[Dict]` returning `[{"t": float, "caption": str, "objects": List[str]}]`, and `unload() -> None`.
- Produces (factory): `app.providers.vision.get_captioner() -> Optional[VisionCaptioner]` — returns `None` when `VISION_CAPTIONER=none` **or** when torch/transformers/the weights are unavailable. It must **never raise**.
- Env: `VISION_CAPTIONER` (`florence` default | `none`), `VISION_MODEL_DIR` (default `backend/models/vision`), `VISION_MAX_FRAMES` (default `32`).
- Consumed by: Task 6.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_vision_captioner.py
import app.providers.vision as vision

def test_factory_returns_none_when_disabled(monkeypatch):
    monkeypatch.setenv("VISION_CAPTIONER", "none")
    assert vision.get_captioner() is None

def test_factory_returns_none_when_deps_missing(monkeypatch):
    monkeypatch.setenv("VISION_CAPTIONER", "florence")
    monkeypatch.setattr(vision, "_load_florence", lambda: (_ for _ in ()).throw(ImportError("no torch")))
    assert vision.get_captioner() is None          # never raises

def test_port_shape_is_satisfied_by_a_stub():
    from app.domain.ports.media import VisionCaptioner

    class Stub:
        name = "stub"
        def caption_frames(self, video_path, times):
            return [{"t": t, "caption": "a person talking", "objects": ["person"]} for t in times]
        def unload(self):
            pass

    assert isinstance(Stub(), VisionCaptioner)
    assert Stub().caption_frames("x.mp4", [1.0])[0]["objects"] == ["person"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_vision_captioner.py -v`
Expected: FAIL — `app.providers.vision` does not exist.

- [ ] **Step 3: Write minimal implementation**

Append the port to `backend/app/domain/ports/media.py`:

```python
@runtime_checkable
class VisionCaptioner(Protocol):
    """Describes WHAT IS ON SCREEN at sampled times — the perception layer the
    audio-only pipeline lacks. Adapters are best-effort and must never raise."""
    name: str

    def caption_frames(self, video_path: str, times: List[float]) -> List[dict]:
        """[{t, caption, objects}] for each sampled time; may return fewer than asked."""
        ...

    def unload(self) -> None:
        """Free GPU memory. The 8 GB budget requires models run sequentially."""
        ...
```

`backend/app/providers/vision/__init__.py`:

```python
"""Vision captioner factory — free/local only, best-effort, never raises.

Mirrors the LLM gateway's shape: business logic depends on the VisionCaptioner port,
not on Florence. Swapping in Qwen2.5-VL is a new adapter plus one env var.
"""
from __future__ import annotations

import os
from typing import Optional

from app.core.logging import get_logger
from app.domain.ports.media import VisionCaptioner

logger = get_logger(__name__)


def _load_florence():
    from app.providers.vision.florence import FlorenceCaptioner
    return FlorenceCaptioner()


def get_captioner() -> Optional[VisionCaptioner]:
    """The configured captioner, or None when disabled/unavailable. Callers treat
    None as 'skip the visual-description layer'."""
    which = os.getenv("VISION_CAPTIONER", "florence").strip().lower()
    if which in ("none", "off", "0", ""):
        return None
    try:
        return _load_florence()
    except Exception as exc:  # noqa: BLE001 — missing torch/weights/VRAM
        logger.info("vision captioner unavailable (%s) — visual descriptions skipped", exc)
        return None
```

`backend/app/providers/vision/florence.py`: a `FlorenceCaptioner` class whose `__init__` lazily imports `torch` + `transformers` and loads `microsoft/Florence-2-large` from `VISION_MODEL_DIR` (`local_files_only` first, downloading into that dir when absent), `caption_frames` grabs each requested frame with OpenCV (`cv2.CAP_PROP_POS_MSEC`), runs the `<MORE_DETAILED_CAPTION>` and `<OD>` tasks, and returns `[{t, caption, objects}]` — skipping any frame that fails rather than raising. `unload()` deletes the model and calls `torch.cuda.empty_cache()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_vision_captioner.py -v`
Expected: PASS (3 tests). The real model is **not** exercised here — that lands in Task 13's integration test behind `-m integration`.

- [ ] **Step 5: Checkpoint (no commit)**

Also add `torch`, `transformers`, `timm`, `einops` to `backend/requirements-media.txt` (Florence-2 needs `timm`+`einops`), and note in the checkpoint that they are heavy optional deps.

---

### Task 6: `understanding.py` — the one cached artifact

**Files:**
- Create: `backend/app/modules/video/understanding.py`
- Test: `backend/tests/video/test_understanding.py`

**Interfaces:**
- Consumes: `WhisperTranscriber`, `captioning.segment_captions`, `reframe.find_emphasis_beats`, `vision.detect_scenes/detect_persons/detect_highlights`, `emotion.detect_emotions`, `providers.vision.get_captioner` (Task 5), the LLM gateway.
- Produces:
  - `keyframe_times(scenes: List[float], highlights: List[Dict], duration: float, n: int = 32) -> List[float]` — pure; scene cuts (+0.4 s) and highlight peaks first, padded with an even spread, deduped ≥1.0 s apart, sorted, capped at `n`.
  - `async build_understanding(source_path, duration, words, *, language="ar", audio_path=None, on_progress=None) -> Dict` — the artifact in spec §6.1. `words` is the already-transcribed `[{"word","start","end"}]` (transcription stays in the service, which owns the Whisper lifecycle). Every layer is wrapped in try/except and recorded in `layers_ok`.
- **Segment ids:** `speech.segments[].id` is the only segment id space; `story.hook_candidates[].segment_id` and reel plans refer to it.
- Consumed by: Tasks 7, 8, 10.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_understanding.py
import asyncio
import app.modules.video.understanding as U

WORDS = [{"word": "أهلا", "start": 0.0, "end": 0.4}, {"word": "بيكو.", "start": 0.5, "end": 0.9},
         {"word": "النهارده", "start": 3.0, "end": 3.5}, {"word": "درس.", "start": 3.6, "end": 4.0}]

def test_keyframe_times_prefers_scenes_and_highlights_then_pads():
    ts = U.keyframe_times(scenes=[10.0], highlights=[{"t": 25.0, "score": 9.0}],
                          duration=60.0, n=6)
    assert 10.4 in ts and 25.0 in ts
    assert len(ts) == 6 and ts == sorted(ts)
    assert all(b - a >= 1.0 for a, b in zip(ts, ts[1:]))

def test_keyframe_times_handles_zero_duration():
    assert U.keyframe_times([], [], 0.0, 8) == []

def _run(**kw):
    return asyncio.run(U.build_understanding("src.mp4", 4.5, WORDS, **kw))

def test_all_layers_failing_still_returns_a_usable_artifact(monkeypatch):
    for name in ("_scenes", "_persons", "_highlights", "_emotions", "_beats"):
        monkeypatch.setattr(U, name, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("nope")))
    monkeypatch.setattr(U, "get_captioner", lambda: None)
    monkeypatch.setattr(U, "_story", _fail_async)
    u = _run()
    assert u["duration"] == 4.5 and u["language"] == "ar"
    assert [s["id"] for s in u["speech"]["segments"]] == [0, 1]      # speech always survives
    assert u["layers_ok"] == {"speech": True, "audio": False, "visual": False,
                              "frames": False, "story": False}
    assert u["visual"]["frames"] == [] and u["story"] == {}

def test_frames_layer_records_captioner_output(monkeypatch):
    class Cap:
        name = "stub"
        unloaded = False
        def caption_frames(self, path, times):
            return [{"t": t, "caption": "man at a whiteboard", "objects": ["person"]} for t in times]
        def unload(self):
            Cap.unloaded = True
    monkeypatch.setattr(U, "get_captioner", lambda: Cap())
    monkeypatch.setattr(U, "_scenes", lambda p: [2.0])
    monkeypatch.setattr(U, "_story", _fail_async)
    u = _run()
    assert u["layers_ok"]["frames"] is True
    assert u["visual"]["frames"][0]["caption"] == "man at a whiteboard"
    assert Cap.unloaded is True                    # VRAM released after the pass

def test_story_layer_parsed_from_the_gateway(monkeypatch):
    class _Res:
        text = ('{"topics":["الجرامر"],"claims":[],"questions":[],"ctas":[],'
                '"chapters":[{"start":0,"end":4.5,"title":"مقدمة"}],'
                '"hook_candidates":[{"segment_id":1,"why":"أقوى جملة","score":0.9}]}')
    class _GW:
        async def prompt(self, user, system=None, temperature=0.3):
            return _Res()
    monkeypatch.setattr(U, "get_llm_gateway", lambda: _GW())
    monkeypatch.setattr(U, "get_captioner", lambda: None)
    u = _run()
    assert u["layers_ok"]["story"] is True
    assert u["story"]["hook_candidates"][0]["segment_id"] == 1

async def _fail_async(*a, **k):
    raise RuntimeError("no key")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_understanding.py -v`
Expected: FAIL with `ModuleNotFoundError: app.modules.video.understanding`.

- [ ] **Step 3: Write minimal implementation**

`understanding.py` defines thin module-level wrappers (`_scenes`, `_persons`, `_highlights`, `_emotions`, `_beats`, `_story`) delegating to the existing detectors — **these exist so tests can monkeypatch a single name per layer**, matching how `test_director_plan.py` patches `director.get_llm_gateway`. It imports `get_captioner` and `get_llm_gateway` at module level for the same reason.

```python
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
```

`build_understanding` then, in order: builds `speech` from `segment_captions`-style segmentation of `words` (reusing `content_map.segment_words` and assigning `id = index`), runs `_beats` → `audio`, `_scenes`/`_persons`/`_highlights`/`_emotions` → `visual`, samples `keyframe_times` and runs the captioner (calling `unload()` in a `finally`) → `visual.frames`, and finally `_story` → `story`. Each block sets its `layers_ok` flag and swallows exceptions with `logger.info`. `on_progress(stage, pct)` is awaited before each block with the Egyptian strings from spec §10.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_understanding.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 7: `reels.candidate_windows` — deterministic candidates (works with no LLM)

**Files:**
- Create: `backend/app/modules/video/reels.py`
- Test: `backend/tests/video/test_reels.py`

**Interfaces:**
- Consumes: the understanding artifact (Task 6).
- Produces: `candidate_windows(understanding: Dict, *, min_len: float = 15.0, max_len: float = 60.0, max_windows: int = 12) -> List[Dict]` — each `{"start","end","segment_ids","score","source"}` where `source ∈ {"chapter","highlight"}`. Prefers `story.chapters` when present; otherwise grows windows around the highest-salience segments. Windows never overlap, are sorted by descending `score`, and are all within `[min_len, max_len]`.
- Produces: `max_reels_for(duration: float) -> int` — `0` under 60 s, `2` under 180 s, else `4` (spec §7.4).
- Consumed by: Tasks 8, 10.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_reels.py
from app.modules.video import reels

def _u(n_segments=20, seg=10.0, chapters=None, salience=None):
    segs = [{"id": i, "start": i * seg, "end": (i + 1) * seg, "text": f"s{i}",
             "salience": (salience or {}).get(i, 0.1), "emotion": "neutral"}
            for i in range(n_segments)]
    return {"duration": n_segments * seg, "language": "ar",
            "speech": {"words": [], "segments": segs},
            "audio": {"emphasis_beats": [], "silences": []},
            "visual": {"scenes": [], "person_present": True, "emotions": [], "frames": []},
            "story": {"chapters": chapters or [], "hook_candidates": [], "ctas": []},
            "layers_ok": {"speech": True, "audio": True, "visual": True,
                          "frames": False, "story": bool(chapters)}}

def test_max_reels_by_duration():
    assert reels.max_reels_for(45.0) == 0
    assert reels.max_reels_for(120.0) == 2
    assert reels.max_reels_for(400.0) == 4

def test_windows_come_from_chapters_when_available():
    u = _u(chapters=[{"start": 0.0, "end": 40.0, "title": "أ"},
                     {"start": 40.0, "end": 90.0, "title": "ب"}])
    w = reels.candidate_windows(u)
    assert [x["source"] for x in w] == ["chapter", "chapter"]
    assert w[0]["end"] - w[0]["start"] <= 60.0
    assert all(x["segment_ids"] for x in w)

def test_windows_fall_back_to_salience_peaks():
    u = _u(salience={7: 0.95, 15: 0.8})
    w = reels.candidate_windows(u)
    assert w and all(x["source"] == "highlight" for x in w)
    assert w[0]["score"] >= w[-1]["score"]                       # ranked
    assert any(7 in x["segment_ids"] for x in w)

def test_windows_never_overlap_and_respect_length_bounds():
    u = _u(n_segments=40, salience={i: 0.9 - i * 0.01 for i in range(40)})
    w = sorted(reels.candidate_windows(u), key=lambda x: x["start"])
    for a, b in zip(w, w[1:]):
        assert a["end"] <= b["start"]
    for x in w:
        assert 15.0 <= x["end"] - x["start"] <= 60.0

def test_no_segments_returns_no_windows():
    assert reels.candidate_windows(_u(n_segments=0)) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_reels.py -v`
Expected: FAIL with `ModuleNotFoundError: app.modules.video.reels`.

- [ ] **Step 3: Write minimal implementation**

```python
# backend/app/modules/video/reels.py  (part 1 — deterministic)
"""Reels — pick the windows worth cutting, then let the LLM shape them.

candidate_windows() is 100% deterministic: with no LLM key at all the user still gets
reels, ranked by the salience/emotion signals the understanding pass already produced.
plan_reels() (part 2) only ever RANKS and DECORATES these candidates.
"""
from __future__ import annotations

from typing import Dict, List, Optional

MIN_LEN, MAX_LEN = 15.0, 60.0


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
```

`candidate_windows` then: take `speech.segments`; if `story.chapters` exist, map each chapter to the segments inside it and clamp to `[min_len, max_len]` with `source="chapter"`; otherwise sort segment indices by `salience` descending and `_grow` around each anchor. In both branches, drop a window that overlaps one already accepted, sort by `score` descending, and cap at `max_windows`.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_reels.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 8: `reels.plan_reels` + `normalize_reel_plan` — the LLM layer

**Files:**
- Modify: `backend/app/modules/video/reels.py`
- Test: `backend/tests/video/test_reels.py` (append)

**Interfaces:**
- Consumes: `candidate_windows` (Task 7), `get_llm_gateway`, `core.json_utils.extract_json`.
- Produces: `normalize_reel_plan(raw: Dict, understanding: Dict) -> Optional[Dict]` — one validated reel: `{"title","keep":[{"segment_id","reason"}],"hook":{"type","segment_id","text"},"target_seconds","profile","music_mood","caption_style","emphasis_words","chip_words","why"}`. Rules mirror `director.normalize_plan`: unknown/duplicate segment ids dropped in order; `hook.segment_id` (when the type is `spoken`/`visual`) forced to the front of `keep`; `hook.type` falls back to `spoken`; `profile` ∈ `educational|promo|hype|talk` else `talk`; `music_mood` ∈ `calm|neutral|upbeat` else `neutral`; `caption_style` ∈ `bold_yellow|modern_dark|clean_white` else `bold_yellow`; `chip_words` capped at 4, `emphasis_words` at 12; `target_seconds` clamped to `[MIN_LEN, MAX_LEN]`; returns `None` when `keep` is empty.
- Produces: `async plan_reels(understanding: Dict, goal: str, max_reels: int, *, timeout: float = 30.0) -> List[Dict]` — one gateway call over the candidates; on ANY failure returns `_fallback_reels(understanding, max_reels)`, a deterministic list built from the top candidate windows with a `spoken` hook on their highest-salience segment. **Never returns an empty list when candidates exist.**
- Consumed by: Task 10.

- [ ] **Step 1: Write the failing test**

```python
# append to backend/tests/video/test_reels.py
import asyncio
from app.modules.video import reels

U = _u(n_segments=30, salience={i: 0.9 - i * 0.02 for i in range(30)})

RAW = {"title": "٣ أخطاء", "keep": [{"segment_id": 3, "reason": "أ"}, {"segment_id": 99},
                                     {"segment_id": 4, "reason": "ب"}, {"segment_id": 3}],
       "hook": {"type": "text_card", "segment_id": 4, "text": "الغلطة اللي بتضيّع درجاتك"},
       "target_seconds": 300, "profile": "wat", "music_mood": "wat", "caption_style": "wat",
       "emphasis_words": ["x"] * 20, "chip_words": ["a", "b", "c", "d", "e"], "why": "لأن"}

def test_normalize_drops_bad_ids_forces_hook_and_clamps():
    p = reels.normalize_reel_plan(RAW, U)
    assert [k["segment_id"] for k in p["keep"]] == [4, 3]        # hook first, 99 + dup dropped
    assert p["target_seconds"] == reels.MAX_LEN
    assert p["profile"] == "talk" and p["music_mood"] == "neutral"
    assert p["caption_style"] == "bold_yellow"
    assert len(p["chip_words"]) == 4 and len(p["emphasis_words"]) == 12
    assert p["hook"]["type"] == "text_card" and p["hook"]["text"]

def test_normalize_returns_none_for_empty_keep():
    assert reels.normalize_reel_plan({"keep": [{"segment_id": 999}]}, U) is None

def test_unknown_hook_type_falls_back_to_spoken():
    p = reels.normalize_reel_plan({**RAW, "hook": {"type": "interpretive_dance", "segment_id": 3}}, U)
    assert p["hook"]["type"] == "spoken"

def test_plan_reels_parses_the_gateway(monkeypatch):
    payload = ('{"reels":[{"title":"ريل","keep":[{"segment_id":2,"reason":"x"}],'
               '"hook":{"type":"spoken","segment_id":2},"target_seconds":30,'
               '"profile":"educational","music_mood":"upbeat","caption_style":"bold_yellow",'
               '"emphasis_words":[],"chip_words":[],"why":"قوي"}]}')
    class _Res: text = payload
    class _GW:
        async def prompt(self, user, system=None, temperature=0.4): return _Res()
    monkeypatch.setattr(reels, "get_llm_gateway", lambda: _GW())
    out = asyncio.run(reels.plan_reels(U, "برومو لكورس", max_reels=2))
    assert len(out) == 1 and out[0]["profile"] == "educational"
    assert out[0]["keep"][0]["segment_id"] == 2

def test_plan_reels_falls_back_deterministically_when_the_llm_dies(monkeypatch):
    class _Boom:
        async def prompt(self, *a, **k): raise RuntimeError("no key")
    monkeypatch.setattr(reels, "get_llm_gateway", lambda: _Boom())
    out = asyncio.run(reels.plan_reels(U, "", max_reels=2))
    assert 1 <= len(out) <= 2                       # user still gets reels
    assert all(r["hook"]["type"] == "spoken" for r in out)
    assert all(r["keep"] for r in out)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_reels.py -k "normalize or plan_reels or hook" -v`
Expected: FAIL — `normalize_reel_plan` / `plan_reels` missing.

- [ ] **Step 3: Write minimal implementation**

Append to `reels.py`: `_PROFILES`, `_MOODS`, `_STYLES`, `_HOOK_TYPES` sets; `normalize_reel_plan` per the rules above; `_REELS_SYSTEM` (an Egyptian short-form editor prompt that receives the candidate windows plus each window's segment texts and must return `{"reels":[…]}` only); `plan_reels` building the user message from `candidate_windows`, awaiting one `asyncio.wait_for(get_llm_gateway().prompt(...), timeout)`, parsing with `extract_json`, normalizing each entry, dropping `None`s, capping at `max_reels`, and returning `_fallback_reels(...)` whenever the result is empty or anything raised.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_reels.py -v`
Expected: PASS (10 tests total in the file).

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 9: `VideoSource` model, new `VideoJob` columns, repository

**Files:**
- Modify: `backend/app/infrastructure/models/video.py`
- Modify: `backend/app/core/database.py:128-133` (`_DEV_COLUMNS`)
- Create: `backend/app/infrastructure/repositories/video_source_repo.py`
- Test: `backend/tests/video/test_video_source_model.py`

**Interfaces:**
- Produces: `VideoSource(UUIDPrimaryKey, Timestamps, Base)`, `__tablename__ = "video_sources"`, columns exactly as spec §5.1: `workspace_id: str(36) index`, `project_id: str(36) FK projects.id ondelete=CASCADE index`, `path: str(500)`, `duration: float default 0.0`, `language: str(8) default "ar"`, `goal: Text default ""`, `status: str(20) default "pending" index`, `stage: str(60) nullable`, `progress: int default 0`, `error: Text nullable`, `understanding: JSON nullable`.
- Produces: `VideoJob` gains `source_id: str(36) FK video_sources.id ondelete=CASCADE nullable index`, `kind: str(10) default "manual"`, `hook_text: Text nullable`, `title: str(200) nullable`, `plan_reason: Text nullable`.
- Produces: `VideoSourceRepository(BaseRepository[VideoSource])` with `list_for_project(project_id) -> List[VideoSource]` ordered by `created_at desc`, mirroring `VideoJobRepository`.
- `_DEV_COLUMNS["video_jobs"]` gains: `("source_id", "VARCHAR(36)")`, `("kind", "VARCHAR(10) NOT NULL DEFAULT 'manual'")`, `("hook_text", "TEXT")`, `("title", "VARCHAR(200)")`, `("plan_reason", "TEXT")`.
- Consumed by: Tasks 10, 11.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_video_source_model.py
from app.core.database import _DEV_COLUMNS
from app.infrastructure.models.video import VideoJob, VideoSource
from app.infrastructure.repositories.video_source_repo import VideoSourceRepository

def test_video_source_columns():
    cols = VideoSource.__table__.columns
    for name in ("workspace_id", "project_id", "path", "duration", "language",
                 "goal", "status", "stage", "progress", "error", "understanding"):
        assert name in cols, name
    assert VideoSource.__tablename__ == "video_sources"

def test_video_job_gains_output_columns():
    cols = VideoJob.__table__.columns
    for name in ("source_id", "kind", "hook_text", "title", "plan_reason"):
        assert name in cols, name
    assert cols["source_id"].nullable is True          # legacy rows keep working

def test_new_columns_are_registered_for_dev_backfill():
    registered = {name for name, _ddl in _DEV_COLUMNS["video_jobs"]}
    assert {"source_id", "kind", "hook_text", "title", "plan_reason"} <= registered

def test_repository_is_wired():
    assert VideoSourceRepository.model is VideoSource
    assert hasattr(VideoSourceRepository, "list_for_project")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_video_source_model.py -v`
Expected: FAIL with `ImportError: cannot import name 'VideoSource'`.

- [ ] **Step 3: Write minimal implementation**

Add the model and columns as specified above, add the repository file mirroring `video_repo.py`, extend `_DEV_COLUMNS`, and make sure `VideoSource` is imported by `app/infrastructure/models/__init__.py` so `create_all()` sees it.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint (no commit)**

Delete `backend/*.db` / the dev SQLite file if the app is running against a stale schema, or confirm `_ensure_dev_columns` added the columns on next boot.

---

### Task 10: Service — understand → plan → `planned` outputs, and render-on-demand

**Files:**
- Modify: `backend/app/modules/video/service.py`
- Test: `backend/tests/video/test_source_service.py`

**Interfaces:**
- Consumes: Tasks 1–9.
- Produces on `VideoService`:
  - `async submit_source(workspace_id, project_id, file, opts: dict) -> VideoSource` — saves the upload (reusing the validation in today's `submit_upload`), creates the row with `status="pending"`, stores `goal`/`language`/base params in a new `params` key on the row's `understanding` placeholder (`{"params": {...}}`) so the planner can read them.
  - `@staticmethod async run_source(source_id: str) -> None` — the background job: probe duration → transcribe (Whisper, then **unload**) → `build_understanding` → `max_reels_for` → `plan_reels` → build one `full` timeline (existing auto-montage planner path, now emitting a video track from the silence map) and one timeline per reel via `plan_compiler.compile_plan` → insert a `VideoJob` per output with `status="planned"`, `kind`, `title`, `hook_text`, `plan_reason`, and `recipe = {"mode": "timeline_render", "timeline": …}` → `source.status = "ready"`.
  - `async list_outputs(workspace_id, source_id) -> List[VideoJob]` — tenant-checked, ordered `full` first then reels.
  - `async submit_render(workspace_id, project_id, job_id) -> VideoJob` — a `planned` job flips to `status="pending"`; anything else raises `BadRequestError`. The caller schedules the existing `run_job`.
- Removed: `_execute_director_replan` and the `director_replan` branch (the outputs grid replaces regenerate-one-plan).
- Consumed by: Tasks 11, 13.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_source_service.py
import asyncio
import pytest
from app.core.errors import BadRequestError
from app.infrastructure.models.video import VideoJob
from app.modules.video.service import VideoService

def test_submit_render_only_accepts_planned_jobs(monkeypatch):
    svc = VideoService.__new__(VideoService)
    planned = VideoJob(id="j1", workspace_id="w", project_id="p", status="planned",
                       recipe={"mode": "timeline_render", "timeline": {}})
    done = VideoJob(id="j2", workspace_id="w", project_id="p", status="completed", recipe={})

    async def _get(ws, jid):
        return planned if jid == "j1" else done
    monkeypatch.setattr(svc, "get_scoped", _get)

    job = asyncio.run(svc.submit_render("w", "p", "j1"))
    assert job.status == "pending" and job.progress == 0
    with pytest.raises(BadRequestError):
        asyncio.run(svc.submit_render("w", "p", "j2"))

def test_outputs_put_the_full_montage_first():
    jobs = [VideoJob(id="r1", workspace_id="w", project_id="p", status="planned", kind="reel", recipe={}),
            VideoJob(id="f", workspace_id="w", project_id="p", status="planned", kind="full", recipe={}),
            VideoJob(id="r2", workspace_id="w", project_id="p", status="planned", kind="reel", recipe={})]
    assert [j.id for j in VideoService._order_outputs(jobs)] == ["f", "r1", "r2"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_source_service.py -v`
Expected: FAIL — `submit_render` / `_order_outputs` missing.

- [ ] **Step 3: Write minimal implementation**

Implement `_order_outputs` (a `staticmethod` sorting `kind != "full"` then `created_at`) and `submit_render`:

```python
    async def submit_render(self, workspace_id: str, project_id: str, job_id: str) -> VideoJob:
        """Move a `planned` output onto the existing render path. Idempotent-safe:
        anything not `planned` is rejected rather than silently re-rendered."""
        job = await self.get_scoped(workspace_id, job_id)
        if job.status != "planned":
            raise BadRequestError("This output is not waiting to be rendered.")
        job.status = "pending"
        job.stage = "Queued"
        job.progress = 0
        job.error = None
        return job
```

Then `submit_source`, `run_source` and `list_outputs` per the Interfaces block, following the existing `run_job` shape: own `AsyncSessionLocal()` session, `_progress`-style stage/percent commits, every AI stage wrapped best-effort, and the whole body in a try/except that sets `source.status = "failed"` with `_friendly_error(exc)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 11: API — `/sources` endpoints and `/jobs/{id}/render`

**Files:**
- Modify: `backend/app/modules/video/schemas.py`, `backend/app/modules/video/router.py`
- Test: `backend/tests/video/test_source_api.py`

**Interfaces:**
- `schemas.py`: `VideoSourceOut(BaseModel)` with `id, project_id, status, stage, progress, error, duration, goal, layers_ok: Dict[str, bool] = {}` (`from_attributes = True`); `VideoOutputOut(VideoJobOut)` adding `kind: str`, `title: Optional[str]`, `hook_text: Optional[str]`, `plan_reason: Optional[str]`.
- `router.py`:
  - `POST /sources` → `202`, multipart: `file`, `goal: str = Form("")`, `language: str = Form("ar")`, plus the same base-param form fields `/upload` already accepts (`style`, `reframe`, `orientation`, `quality`, `music`) → `service.submit_source` then `background.add_task(VideoService.run_source, source.id)`.
  - `GET /sources/{source_id}` → `VideoSourceOut`.
  - `GET /sources/{source_id}/outputs` → `List[VideoOutputOut]`.
  - `POST /jobs/{job_id}/render` → `202`, `VideoJobOut`, calls `service.submit_render` then `background.add_task(VideoService.run_job, job.id)`.
  - Writes require `require_role(Role.EDITOR)`; reads use `get_current_context` — matching every existing route in the file.
- Consumed by: Task 12.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/video/test_source_api.py
from app.modules.video import schemas
from app.modules.video.router import router

def test_schemas_exist():
    schemas.VideoSourceOut(id="s", project_id="p", status="ready", stage=None,
                           progress=100, error=None, duration=12.0, goal="", layers_ok={"speech": True})
    assert "kind" in schemas.VideoOutputOut.model_fields

def test_routes_registered():
    paths = {(r.path, tuple(sorted(r.methods))) for r in router.routes}
    flat = {p for p, _ in paths}
    assert any(p.endswith("/sources") for p in flat)
    assert any(p.endswith("/sources/{source_id}") for p in flat)
    assert any(p.endswith("/sources/{source_id}/outputs") for p in flat)
    assert any(p.endswith("/jobs/{job_id}/render") for p in flat)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_source_api.py -v`
Expected: FAIL — schemas and routes missing.

- [ ] **Step 3: Write minimal implementation**

Add the schemas and the four routes exactly as in the Interfaces block, copying the `BackgroundTasks` + `Location` header pattern from `upload_video_for_captions`.

- [ ] **Step 4: Run test to verify it passes**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/ -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint (no commit)**

---

### Task 12: Frontend — outputs grid, render-free preview, video lane

**Files:**
- Modify: `frontend/src/lib/api.ts`
- Create: `frontend/src/components/video-outputs.tsx`
- Modify: `frontend/src/components/timeline-editor.tsx`
- Modify: `frontend/src/components/video-tab.tsx`

**Interfaces:**
- `api.ts` adds: `TrackKind` gains `"video"`; `interface VideoClip { src: string; src_start: number; src_end: number; out_start: number; out_end: number; reason?: string }`; `interface VideoSource { id, project_id, status: "pending"|"understanding"|"planning"|"ready"|"failed", stage, progress, error, duration, goal, layers_ok }`; `interface VideoOutput_ extends VideoJob { kind: "full"|"reel"|"manual"; title: string|null; hook_text: string|null; plan_reason: string|null }`; methods `createSource(projectId, form)`, `getSource(projectId, sourceId)`, `listOutputs(projectId, sourceId)`, `renderOutput(projectId, jobId)`.
- `video-outputs.tsx` exports `VideoOutputs({ projectId, source, outputs, onOpen })` — a responsive card grid (full montage first). Each card shows a thumbnail, duration, `hook_text`, `plan_reason`, and `[معاينة] [افتح في المحرر] [رندر وحمّل]`. **Preview renders nothing:** it mounts a `<video>` on `timeline.base.source_video`'s media URL and seek-jumps the video track (§9), overlaying active caption/graphic clips as DOM layers — the same technique `timeline-editor.tsx` already uses.
- `timeline-editor.tsx`: `KINDS` becomes `["video","caption","graphic","sfx","music","broll"]`; `TRACK_META` gains `video: { label: "فيديو", icon: <Film/>, color: "bg-sky-600/80" }`; the hardcoded "base video lane" is replaced by the real track; `clipLabel` returns `c.reason || "لقطة"` for `video`; the preview `<video>` gains a `timeupdate` handler that jumps to the next clip's `src_start` when `currentTime >= clip.src_end`; the inspector shows `src_start`/`src_end` for a selected video clip.
- `video-tab.tsx`: on upload call `api.createSource`, poll `getSource` until `ready`/`failed`, then render `<VideoOutputs>`; opening a card mounts the existing `<TimelineEditor>` with that output's timeline. The "🎬 المخرج الذكي" checkbox is removed and the goal input becomes always-visible.

- [ ] **Step 1: Add the types and API methods** in `api.ts` per the Interfaces block.
- [ ] **Step 2: Build `video-outputs.tsx`** — the grid plus the render-free preview player.
- [ ] **Step 3: Add the video lane + seek-jumping** to `timeline-editor.tsx`.
- [ ] **Step 4: Wire `video-tab.tsx`** to the source flow and the grid.
- [ ] **Step 5: Verify (PowerShell — never Git Bash)**

```powershell
cd frontend
$env:NEXT_PUBLIC_API_URL="/api/v1"
npx tsc --noEmit
npx eslint src/components/video-outputs.tsx src/components/timeline-editor.tsx src/components/video-tab.tsx src/lib/api.ts
npm run build
```
Expected: tsc 0 errors, eslint clean, build succeeds. (Next 16 does **not** run eslint during build — run it separately, as above.)

- [ ] **Step 6: Checkpoint (no commit)**

---

### Task 13: End-to-end integration

**Files:**
- Test: `backend/tests/video/test_reels_e2e.py` (marked `@pytest.mark.integration`)

**Interfaces:** Consumes every prior task. No new production code unless a wiring bug surfaces.

- [ ] **Step 1: Write the integration test**

Generate a ~40 s lavfi clip with ffmpeg. Build synthetic `words` (no Whisper). Call `build_understanding` with `VISION_CAPTIONER=none`. Feed a canned reel plan by monkeypatching `reels.get_llm_gateway`. Assert: `candidate_windows` is non-empty; `compile_plan` yields a timeline whose `video` track sums to the plan's kept duration; `ripple(timeline, clips_without_the_middle_one)` keeps every invariant; `VideoService._prepare_source` produces a real file; `ffprobe` reports a duration within 0.4 s of `timeline["duration"]`.

- [ ] **Step 2: Run it**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/video/test_reels_e2e.py -v -m integration`
Expected: PASS.

- [ ] **Step 3: Run the whole suite**

Run: `backend/.venv310/Scripts/python.exe -m pytest backend/tests/ -v`
Expected: all green — the 18 pre-existing tests plus roughly 40 new ones.

- [ ] **Step 4: Manual smoke**

Start the backend **without `--reload`**, build the frontend from PowerShell, upload a real 3–5 minute Egyptian talking-head clip, and confirm: real progress stages appear → a full montage plus 2–4 reel cards appear → each previews with **no** render → opening one shows a populated video lane → deleting a video clip drops the captions inside it and ripples the rest → "رندر وحمّل" produces a correct file.

- [ ] **Step 5: Checkpoint (no commit)**

---

## Self-Review

**Spec coverage**
| Spec section | Task(s) |
|---|---|
| §4 architecture / flow | 10 (service orchestration) |
| §5.1 `VideoSource` · §5.2 `VideoJob` columns + `planned` | 9, 10 |
| §6.1 artifact · §6.2 reuse · §6.5 VRAM sequencing | 6 |
| §6.3 visual frame understanding (port + Florence) | 5 |
| §6.4 story understanding | 6 |
| §7.1 full montage (silence → video clips) | 10 |
| §7.2 reels (candidates → LLM → normalize → compile) | 7, 8, 3 |
| §7.3 hooks · §7.4 counts | 8 (`hook`, `max_reels_for`), 12 (hook card render) |
| §8.1 video track schema · §8.2 `ripple` · §8.3 collapses | 1, 2, 3, 4 |
| §9 render cache + render-free preview | 4, 12 |
| §10 UI | 12 |
| §11 API | 11 |
| §12 fallbacks | 5 (captioner `None`), 6 (`layers_ok`), 8 (`_fallback_reels`), 4 (cut failure) |
| §13 testing | every task is TDD; 13 is integration |
| §14 success criteria | validated by 13 Step 4 |

**Placeholder scan:** no "TBD"/"handle edge cases"/"similar to Task N". Tasks 5 (Florence adapter body), 6 (`build_understanding` body), 7 (`candidate_windows` body), 8 (prompt + `_fallback_reels`), 10 (`run_source`) and 12 (React components) are specified at the interface level with exact signatures, return shapes and validation rules rather than full pasted bodies — the same latitude the accepted 2026-07-30 plan took for its Tasks 8 and 10, and justified here because each threads into a large existing file following an established pattern. Every symbol they introduce is named and typed. The two highest-risk units (`ripple`, `_norm_video`) and every contract change (`compile_plan`, `_prepare_source`) carry complete code.

**Type consistency:** `_norm_video` / `video_clips` (Task 1) are consumed with those exact names by Tasks 2, 3, 4 and 12. Video clip keys `{src, src_start, src_end, out_start, out_end, reason?}` are identical in Tasks 1, 2, 3, 4, 12, 13. `ripple(timeline, new_video_clips)` matches its callers. `compile_plan` returns `{timeline, words}` in Tasks 3, 10 and 13 — the removed `cut_video` key is asserted absent in Task 3. `understanding` keys (`speech.segments[].id`, `visual.frames`, `story.chapters`, `story.hook_candidates`, `layers_ok`) are identical across Tasks 6, 7, 8 and 13. `max_reels_for` / `candidate_windows` / `normalize_reel_plan` / `plan_reels` signatures match between Tasks 7, 8 and 10. `VideoJob.kind|title|hook_text|plan_reason` are the same names in Tasks 9, 10, 11 and 12.

**Known follow-ups deliberately left to Phase 2:** the in-editor AI chat, the Premiere-grade NLE upgrade, deleting the legacy `{!timeline}` caption-editor branch (`sfx-timeline.tsx`, `overlay-editor.tsx`, `timeline-layers.tsx` — ~845 lines), and retiring `/upload` + `/approve-plan` + `director-plan.tsx` once nothing calls them.
