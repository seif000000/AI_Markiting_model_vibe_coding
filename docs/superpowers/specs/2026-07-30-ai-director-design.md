# AI Director — Design Spec

- **Date:** 2026-07-30
- **Status:** Approved design → pending implementation plan
- **Owner:** founder + Claude
- **Related:** [[video-product-direction]], [[auto-montage]], [[timeline-editor]], `docs/VIDEO_AI_DIRECTOR.md`

## 1. Context & goal

The video product is **auto-first, editor-optional** on the **web** (decided 2026-07-30 — see `video-product-direction`). The moat is a server-side **AI Director**: given the user's filmed footage + a one-line goal, it decides the **whole edit** and produces a finished short — the "يفهم هو عايز إيه" the founder keeps asking for.

Today's montage is rule-based (`analysis.py` + `planner.py`): it decorates the *full* clip with captions/chips/b-roll but can't understand a goal or re-cut. This spec adds the brain that can.

## 2. Requirements (from brainstorming)

- **Input:** user footage + **one-line goal** (e.g. "promo for my chemistry course for teens") + optional **length hint** (30 / 60 / 90 / full). Empty goal allowed → infer.
- **Authority:** a real **creative cut** — keep / cut / trim segments, pick the **hook**, choose emphasis words, keyword chips, b-roll topics, music mood, caption style, pacing. **V1 reorder = move the hook to the front only** (no arbitrary shuffle — protects continuity).
- **Target length:** driven by goal + length hint.
- **Plan preview:** before a full render, show a fast outline (hook, kept segments, length, emphasis, music) → user **approves or nudges** → then render.
- **Constraints:** web, **free stack** (Gemini gateway now, Ollama-ready — no new paid deps), server-side, **never breaks a render** (safe fallback), Egyptian-colloquial context.
- **Output:** the existing **timeline recipe** → existing renderer → **editor-optional** timeline afterward.

## 3. Non-goals (YAGNI for V1)

Arbitrary segment reordering · agentic self-critique loop (that's the v2 "C" evolution) · AI avatar · brand kit/logo · dual short+full output · fancy preview UI (V1 = text outline + thumbnail strip) · new languages beyond what whisper/captions already do.

## 4. Architecture & data flow

The Director is **one new orchestration layer** between analysis and rendering. Existing transcription, timeline recipe, renderer, and editor are **reused unchanged**.

```
upload + one-line goal + length hint
  1. Transcribe            EXISTING (faster-whisper → words+timings)
  2. Build Content Map     NEW  content_map.py  (deterministic)
  3. Director (LLM)        NEW  director.py     (one structured Gemini call → Plan)
  4. Plan Preview          NEW  (cheap: text outline + thumbnail strip); job pauses for approval
  5. Compile Plan→Recipe   NEW  plan_compiler.py (cut base + remap timings + set layers)
  6. Render                EXISTING pipeline → finished video
  7. Timeline editor       EXISTING (editor-optional)
```

**Design principle:** the LLM never touches pixels or timing math — it only decides *what* and *why*. Perception and execution are deterministic code, so an LLM hallucinating a timestamp is contained by validation.

**New code = 3 focused, independently-testable units** (`content_map.py`, `director.py`, `plan_compiler.py`). Everything downstream is reused.

## 5. Data contracts

### 5.1 Content Map (input to the LLM)
```jsonc
{
  "duration": 221.0,
  "language": "ar",
  "segments": [
    { "id": 0, "start": 0.0, "end": 3.4, "text": "…",
      "salience": 0.62, "scene_id": 0, "emotion": "neutral", "on_beat": false },
    …                          // split on sentence/pause; capped ~120 for token budget
  ]
}
```
`salience`, `scene_id`, `emotion`, `on_beat` all come from **existing** analysis/vision/beats — no new models.

### 5.2 Plan (LLM output — the whole contract)
```jsonc
{
  "target_seconds": 58,
  "hook_segment_id": 12,                 // best opener, moved to front
  "keep": [ {"segment_id": 12, "reason": "strongest claim"},
            {"segment_id": 3,  "reason": "sets up the problem"}, … ],
  "emphasis_words": ["الامتحان", "نتيجة عكسية"],   // inline caption karaoke highlight
  "chip_words": ["٣ أخطاء"],             // solid keyword chips — rare, ≤4
  "broll_topics": ["exam stress"],
  "music_mood": "tense_uplift",
  "caption_style": "modern_dark",
  "reasoning": "one paragraph — shown in the preview"
}
```

### 5.3 Timeline recipe (compiler output) — EXISTING shape (see `timeline.py`), unchanged.

## 6. Components

### 6.1 `content_map.py` (perception, deterministic)
`build_content_map(words, duration, language, vision=None, beats=None) -> dict`
- Segment on sentence/pause boundaries (coarser than captions — ~one per idea), cap ~120.
- Attach salience (reuse highlight/keyword scoring), scene_id (vision scenes), emotion (existing), on_beat (existing beats).
- Pure/deterministic; degrades gracefully if vision/beats absent.

### 6.2 `director.py` (judgment, one LLM call) — grows the existing stub
`plan_edit(content_map, goal, length_hint, language) -> Plan`
- One structured Gemini call (JSON mode / function schema) via the existing provider gateway (no new key). System prompt = "expert Egyptian short-form editor."
- Returns a **validated + normalized** Plan (see §7 for validation).
- **Any failure → `None`**, caller falls back to today's rule-based planner.

### 6.3 `plan_compiler.py` (execution, deterministic)
`compile_plan(plan, content_map, source_video, base_params) -> (cut_video, timeline_recipe)`
- Validate/normalize the Plan (§7).
- **Cut** the base to kept segments in plan order (hook first) via ffmpeg concat.
- **Remap** word/caption timings onto the new cut timeline — *the trickiest, most-tested step* (§8).
- Emit the existing **timeline recipe**: captions (remapped words), emphasis marks, chips (`chip_words`), b-roll (topics → existing fetch), music mood, caption style.

## 7. Validation & fallback (never leave the user empty-handed)

- LLM down / invalid JSON / unknown segment ids → **rule-based planner** produces the video.
- Plan normalization: drop non-existent segment ids; clamp times to range; dedup; cap chips at 4; clamp `target_seconds` between a floor (e.g. 15s) and full length; fall back to a default `caption_style`; ensure `hook_segment_id` ∈ keep.
- Cut result too short / empty → safety net: keep the full clip, silence-cleaned only.
- Preview thumbnail failure → text-only outline; never blocks approval.

## 8. The critical risk: timing remap

Cutting + hook-to-front means every kept segment's words move to new positions on the output timeline. This is deterministic offset math:
- For kept segments in plan order, accumulate output offset; map each word `(start,end)` from source time to `output_offset + (word_time - segment_start)`.
- Invariants (property-tested): total output duration = Σ kept segment durations; hook segment's words occupy `[0, hook_dur)`; every kept word's new time is monotonic within its segment; no word maps outside its segment window.

## 9. Job flow & integration (two-phase)

The auto-montage job becomes two-phase to fit the preview gate, reusing the existing job/stage/progress model:
1. **Plan phase** — transcribe → content map → `plan_edit` → render cheap preview (outline + thumbnails); set job `status = awaiting_plan_approval`, store `recipe.plan` + `recipe.plan_preview`.
2. **Approve** — new endpoint `POST …/jobs/{id}/approve-plan` (body: optional nudges — length, regenerate) → compile → render → complete.
- If the account/flag disables preview, the two phases run back-to-back (auto).
- Frontend: a lightweight "Director plan" card (hook, kept segments, length, music) with Approve / change length / regenerate.

## 10. Testing

- `content_map` — segmentation boundaries, attachment of salience/emotion/beat, ~120 cap, empty input.
- `director` — mocked LLM Plan → assert validation/normalization; invalid-JSON → fallback path.
- `plan_compiler` — **heaviest**: timing-remap invariants (property tests in §8); Plan → valid timeline recipe; one tiny real integration (clip → plan → compile → render a few seconds → output valid).
- E2E smoke against the real Gemini gateway behind a manual flag.

## 11. Success criteria

Given a 3–4 min talking clip + a one-line goal, the Director produces a **coherent 30–90s cut** whose plan a human agrees is sensible, renders without error, and is **postable without editing** for most test clips — and the fallback guarantees a video every time.

## 12. Open questions

None blocking. Music-mood vocabulary and the exact preview-card fields will be finalized during implementation against the existing `music.py` moods and the timeline recipe.
