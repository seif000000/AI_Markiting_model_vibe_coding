# Video Understanding + Multi-Output (Full Montage & Reels) — Design Spec

- **Date:** 2026-08-16
- **Status:** Approved design → pending implementation plan
- **Owner:** founder + Claude
- **Phase:** 1 of 2. Phase 2 (`Premiere-grade editor + in-editor AI chat`) gets its own spec.
- **Related:** `docs/superpowers/specs/2026-07-30-ai-director-design.md`, `docs/AI_PIPELINE_AUDIT.md`,
  `docs/VIDEO_SILENCE_CUT.md`, `docs/VIDEO_AI_DIRECTOR.md`

---

## 1. Context & goal

The founder's restated vision (2026-08-16): the AI must **understand the uploaded video well
first**, and from that understanding produce **a full montage of the whole video AND several
specific reels — each with its own hook, animations and sound effects** — with an editable
timeline underneath so a human editor can change anything.

Today the pipeline is: one upload → one job → **one** output. Understanding is shallow and
scattered across `analysis.py` (keyword votes), `vision.py` (scenes/persons), `emotion.py`
and `content_map.py`, and every output re-derives its own view of the clip. The AI Director
produces exactly one cut, and it burns that cut into a **file** (`plan_compiler`), so the
decision is not reversible by the human.

This spec closes three gaps:
1. **One deep understanding pass**, computed once and cached on the source.
2. **Multiple outputs** from one upload: a full montage plus up to 4 reels with hooks.
3. **A video track on the timeline**, so every cut (the AI's or the human's) is data, not a
   burned file.

Phase 2 (separate spec) covers the in-editor AI chat, the Premiere-grade NLE upgrade, and
collapsing the old upload form / caption editor.

## 2. Requirements

- **Understanding first.** A single cached artifact describing speech, audio, visuals and
  story. Every downstream decision reads it; nothing re-derives.
- **The AI must actually see the frames** — not just hear audio and detect faces. This is the
  one genuinely new perception capability.
- **Two output classes:** one *full montage* (whole video, professionally edited) and up to
  four *reels*, each with its own hook, pacing, animations and SFX.
- **Reels are previewable without rendering.** The user judges all outputs before any GPU work.
- **Every cut is editable.** The human editor gets the same authority over the cut that the
  AI has.
- **Local models allowed** (founder approved installing models/skills in-project), but the
  hardware ceiling is an **RTX 3070 / 8 GB** — models run sequentially with explicit unload.
- **Never break a render.** Every AI/model layer is best-effort with a documented fallback.
- **Egyptian-colloquial** in all user-facing strings and LLM prompts.

## 3. Non-goals (YAGNI for this phase)

In-editor AI chat · Premiere-grade NLE upgrade (timeline zoom, waveform, snapping, multi-select,
keyboard map) · unifying the upload path and deleting the legacy caption editor · clip speed
changes · transitions · multiple source videos in one timeline · b-roll selection driven by
visual descriptions · anything outside the Video Studio (landing page, sidebar, SEO/GEO).

## 4. Architecture & data flow

```
upload (+ one-line goal)
   │
   ├─ VideoSource                       NEW   the file + its understanding, computed ONCE
   │     └─ understanding.json                §6
   │
   └─ planning pass (LLM, cheap, NO render)   §7
         ├─ VideoJob(kind="full", status="planned")   timeline for the full montage
         ├─ VideoJob(kind="reel", status="planned")   reel 1 (hook, animations, sfx)
         ├─ VideoJob(kind="reel", status="planned")   reel 2
         └─ …up to 4 reels

   user previews any output in the browser with ZERO render (§9)
   user opens any output in the existing TimelineEditor (now with a video lane, §8)
   user hits "render & download" → existing `timeline_render` path
```

**Design principle (inherited from the 2026-07-30 spec, extended):** the LLM decides *what*
and *why*; deterministic code owns perception plumbing, timing math and pixels. This spec adds
a second principle:

> **Understanding always runs on the ORIGINAL video. Every cut lives on the timeline, never in
> a file.**

That reverses today's silence-cut trick (`docs/VIDEO_SILENCE_CUT.md` cuts *before* Whisper so
caption timings land on the trimmed timeline for free). We pay one tested pure function
(`ripple`, §8.2) and gain that **every cut — including the AI's — is reversible by the human**.

## 5. Data model

### 5.1 New: `VideoSource`
`backend/app/infrastructure/models/video.py`.

**Schema creation reality check:** `backend/alembic/versions/` is **empty** — there are no
migrations. The schema comes from `database.create_all()` at startup, and columns added to an
*existing* table are backfilled additively by the `_DEV_COLUMNS` map in
`backend/app/core/database.py`. So: the new **table** appears automatically via `create_all`,
and the new **columns** on `video_jobs` (§5.2) must be registered in `_DEV_COLUMNS` or existing
installs break on first query.

| Column | Type | Notes |
|---|---|---|
| `id` | str PK | |
| `workspace_id`, `project_id` | str | tenant isolation, matches existing models |
| `path` | str | the uploaded file on disk |
| `duration` | float | probed once |
| `language` | str | `"ar"` default |
| `goal` | str | the one-line creative brief |
| `status` | str | `pending` \| `understanding` \| `planning` \| `ready` \| `failed` |
| `stage`, `progress`, `error` | str/int/str | mirrors `VideoJob`'s progress model |
| `understanding` | JSON | §6 |

### 5.2 Changed: `VideoJob`
New nullable columns, so every existing row keeps working:

| Column | Type | Notes |
|---|---|---|
| `source_id` | str FK → `VideoSource.id`, nullable | null for legacy/script jobs |
| `kind` | str | `full` \| `reel` \| `manual` (default `manual`) |
| `hook_text` | str, nullable | the reel's on-screen hook line |
| `title` | str, nullable | short label for the output card |
| `plan_reason` | str, nullable | one line: why this reel exists |

New status value: **`planned`** — a timeline exists, nothing has been rendered. `planned` jobs
are listed and previewable; `render` moves them to `pending` on the existing path.

### 5.3 Unchanged
The timeline JSON shape (`timeline.py`), the renderer passes, `submit_timeline_render`, and the
`TimelineEditor` contract are reused as-is apart from the new `video` track kind (§8).

## 6. The understanding layer

`backend/app/modules/video/understanding.py` — one function, one artifact:

```python
async def build_understanding(
    source_path: str, duration: float, language: str = "ar",
    on_progress: Callable[[str, int], Awaitable[None]] | None = None,
) -> dict
```

### 6.1 Artifact schema (`understanding.json`)

```jsonc
{
  "version": 1,
  "duration": 221.0,
  "language": "ar",
  "speech":  { "words": [{"word","start","end"}],
               "segments": [{"id","start","end","text"}] },      // sentence/pause split
  "audio":   { "emphasis_beats": [12.4, 31.0],
               "silences": [{"start","end"}] },
  "visual":  { "scenes": [0.0, 14.2],
               "person_present": true,
               "emotions": [{"t","emotion"}],
               "frames":  [{"t": 8.0, "caption": "man writing on a whiteboard",
                            "objects": ["person","whiteboard"]}] },   // NEW (§6.3)
  "story":   { "topics": ["..."], "claims": ["..."], "questions": ["..."],
               "ctas": [{"t","text"}],
               "chapters": [{"start","end","title"}],
               "hook_candidates": [{"segment_id","why","score"}] },   // NEW (§6.4)
  "layers_ok": { "speech": true, "audio": true, "visual": true,
                 "frames": false, "story": true }                     // what actually ran
}
```

`layers_ok` is how every downstream consumer knows what it may rely on — no silent degradation.

**One segment id space.** `speech.segments[].id` is the *only* segment identifier in this
system. `story.hook_candidates[].segment_id` and every reel plan's `keep[].segment_id` (§7.2)
refer to it. `content_map.build_content_map` is a projection of these same segments for the
LLM, and must preserve their ids rather than re-numbering.

### 6.2 Reused, not rewritten
`WhisperTranscriber`, `captioning.segment_captions`, `reframe.find_emphasis_beats`,
`silence.detect_*`, `vision.detect_scenes/detect_persons/detect_highlights`,
`emotion.detect_emotions` are consumed as-is. `content_map.build_content_map` stays as the
LLM-facing projection of this artifact.

### 6.3 NEW — visual frame understanding

The gap this closes: today the pipeline **hears** the clip and **detects faces**, but has no
representation of *what is on screen*.

- **Model: `Florence-2-large`** (Microsoft, **MIT**, 0.77 B params, ≈1.5 GB fp16). Per sampled
  keyframe it yields a caption plus detected objects.
- **Sampling:** 24–40 keyframes, anchored to scene cuts and highlight peaks rather than a fixed
  interval (a talking head does not need 90 samples).
- **Behind a port.** A `VisionCaptioner` protocol in `app/domain/ports/media.py` with a
  Florence adapter under `app/providers/vision/`, mirroring `LLMProvider`. Swapping in
  `Qwen2.5-VL-7B` (Apache 2.0, ≈6 GB at 4-bit — feasible only with Whisper unloaded) is then a
  config change, not a rewrite.
- **Weights live inside the project** (`backend/models/vision/`, gitignored) per the
  portability rule already applied to Whisper.

### 6.4 NEW — story understanding
One LLM call over the merged text (transcript segments + frame captions + scene/emotion
markers) via the existing gateway. Returns `story` (§6.1). Best-effort: on failure `story` is
`{}` and `layers_ok.story = false`.

### 6.5 VRAM discipline (RTX 3070, 8 GB)

`docs/AI_PIPELINE_AUDIT.md` §14 already flags that the Whisper model is cached in-process and
**never unloaded** (~3 GB held). This spec makes sequencing explicit:

```
Whisper large-v3 (fp16, ~3 GB) → UNLOAD → Florence-2 (~1.5 GB) → UNLOAD → LLM (cloud or Ollama)
```

An `unload()` on the ASR/vision providers plus `torch.cuda.empty_cache()` between stages. If a
model cannot be loaded, its layer is skipped and `layers_ok` records it.

## 7. Outputs

### 7.1 Full montage (`kind="full"`)
The whole video, professionally edited — today's auto-montage, with two changes:
1. It reads `understanding` instead of re-running analysis/vision.
2. **Silence cuts become video-track clips, not a trimmed file.** `recipe.trimmed_source`
   disappears; the human can restore any silence the engine removed.

### 7.2 Reels (`kind="reel"`)

`backend/app/modules/video/reels.py`

```python
def candidate_windows(understanding: dict) -> list[dict]     # deterministic, cheap
async def plan_reels(understanding: dict, goal: str, max_reels: int) -> list[dict]
def normalize_reel_plan(raw: dict, understanding: dict) -> dict | None
```

**Step 1 — candidates (deterministic).** Chapter boundaries + highlight scores + emotional
peaks + CTA positions → 8–12 candidate windows. Works with no LLM key.

**Step 2 — one LLM call ranks and shapes them.** Returns up to `max_reels` reel plans:

```jsonc
{
  "reels": [{
    "title": "٣ أخطاء بتضيّع درجاتك",
    "keep": [{"segment_id": 12, "reason": "..."}, {"segment_id": 13, "reason": "..."}],
    "hook": { "type": "spoken" | "text_card" | "visual",
              "segment_id": 12,          // spoken/visual
              "text": "الغلطة اللي بتضيّع درجاتك" },   // text_card
    "target_seconds": 32,
    "profile": "educational" | "promo" | "hype" | "talk",
    "music_mood": "calm" | "neutral" | "upbeat",
    "caption_style": "bold_yellow" | "modern_dark" | "clean_white",
    "emphasis_words": ["..."], "chip_words": ["..."],
    "why": "one line shown on the output card"
  }]
}
```

**Step 3 — `normalize_reel_plan`** applies the same discipline as the existing
`director.normalize_plan`: drop unknown/duplicate segment ids, force the hook to the front of
`keep`, clamp `target_seconds`, cap `chip_words` at 4, fall back on unknown mood/style, return
`None` when `keep` is empty.

**Step 4 — compile** each plan into a timeline. `plan_compiler.compile_plan` is rewritten to
emit **video-track clips** (§8) instead of cutting a file; it still calls `remap_words` for the
caption timings, `planner.plan_montage` (with the reel's `profile` params) for keyword pops,
stickers and SFX, and `timeline.build_timeline` to assemble the result. The `hook` becomes a
`graphic` clip on top (§7.3). Same functions as today — different output target.

`VideoJob.plan_reason` (§5.2) stores the plan's `why`; `VideoJob.title` stores `title`;
`VideoJob.hook_text` stores `hook.text` (empty for a `spoken`-only hook).

### 7.3 Hooks

| Type | What it is | Built from |
|---|---|---|
| `spoken` | strongest line moved to the front | existing `hook_segment_id` logic |
| `text_card` | a generated line on screen for the first ~1.5 s | `textcards.render_keyword` (exists) as a `graphic` clip |
| `visual` | open on the most striking frame, then cut back | frame captions + highlight scores |

**Default: `spoken` + a `text_card` layered on top** — the combination short-form reels
actually use. The opening 1.5 s additionally gets a stronger treatment: hook card `pop`
animation, a `whoosh` SFX cue, and a punch-in.

### 7.4 How many reels

| Source duration | Outputs |
|---|---|
| `< 60 s` | full montage only |
| `60–180 s` | full + up to 2 reels |
| `> 180 s` | full + up to 4 reels |

Each reel targets 15–60 s. Density and style come from the reel's own `profile`, so an
`educational` reel and a `hype` reel cut from the same source look genuinely different.

## 8. The video track

### 8.1 Schema
A sixth track kind in `timeline.py`:

```jsonc
{ "kind": "video", "clips": [
    { "src": "storage/uploads/x.mp4",
      "src_start": 62.0, "src_end": 68.4,
      "out_start": 0.0,  "out_end": 6.4,
      "reason": "strongest claim — the hook" }
]}
```

`_norm_video` clamps like the other normalizers: `src_end > src_start`, monotonic non-overlapping
output ranges recomputed from clip order, drop clips shorter than 0.15 s, drop clips whose `src`
does not exist.

**Backwards compatible:** a timeline with no `video` track is treated as one clip spanning
`[0, duration)` of `base.source_video`. Nothing existing breaks. `base.source_video` remains as
the default source for clips that omit `src`.

### 8.2 `ripple()` — the critical unit

```python
def ripple(timeline: dict, new_video_clips: list[dict]) -> dict
```

When video clips are trimmed, removed or reordered:
1. Recompute `out_start`/`out_end` for all video clips in order.
2. For every clip on `caption`/`graphic`/`sfx`/`broll`: map its old output time → source time
   (via the **old** video track) → new output time (via the **new** video track).
3. Drop clips whose source time no longer survives.
4. Re-time `base.fx.glitch_beats` / `shake_beats` / `blur_cuts` the same way, dropping beats
   whose footage is gone. Every other `base` key passes through untouched.

This is `plan_compiler.remap_words` generalized from words to all tracks — the same arithmetic,
already written and tested.

**Why step 4 exists** (added 2026-08-16 after review): those three lists are **output** times
stored on `base`, not on a track. Left alone, a glitch placed on the word "خطير" fires on
unrelated footage after a cut, and every beat past the new duration gets clamped by `normalize()`
onto the final frame — several effects landing on one frame at once. Rippling them is three
lines and is the only way the visual FX stay where the editor put them.

**Boundary convention.** Clip output ranges are treated as **half-open** `[out_start, out_end)`,
with the last clip inclusive at its end. Without this, a caption whose start sits exactly on a cut
is attributed to the *outgoing* piece and is dropped or lands zero-length — and a cut track is
non-contiguous by construction, so this is the common case, not an edge case.

**Invariants (property-tested):**
- total duration == Σ video clip durations
- no clip on any track falls outside `[0, total]`
- removing a video clip removes exactly the layer clips inside it, and no others
- relative order within a surviving video clip is preserved
- `ripple` with an unchanged video track is the identity

### 8.3 What collapses
| Today | After |
|---|---|
| `service._execute_director_render` (special two-phase cut path) | deleted — plain `timeline_render` |
| `plan_compiler.compile_plan` produces a cut `.mp4` | writes video clips into the timeline |
| `plan_compiler._ffmpeg_cut_concat` | stays where it is; the **renderer** now calls it (§9) |
| `recipe.trimmed_source` (burned silence cut) | video clips |

## 9. Rendering & preview

**Render.** `_execute_timeline_render` gains step 0: if the video track has more than one clip,
or the single clip does not span the whole source, run `_ffmpeg_cut_concat` to produce the
working file; the remaining passes (captions/framing/FX → b-roll → graphics → SFX → music) are
unchanged. The cut file is **cached under a hash of the video track**, so a caption-only edit
re-renders without re-cutting.

**Preview — no render at all.** The browser plays the original file and jumps: on `timeupdate`,
when `currentTime >= clip.src_end`, seek to the next clip's `src_start`. Captions, keyword pops
and stickers are DOM layers positioned by fraction (the mechanism `TimelineEditor` already uses).
A short seek stutter is accepted — this is standard for web NLEs, and it is what makes judging
four reels cost zero GPU time.

## 10. UI

**Upload:** file + a one-line goal (always visible now — no longer gated behind a checkbox).
The existing toggles stay and continue to map to `base` params; the "المخرج الذكي" checkbox is
removed because the Director path is now the only path. Full form cleanup is Phase 2.

**Progress:** real stages in Egyptian colloquial — «بيسمع الكلام» → «بيبص على الصورة» →
«بيفهم القصة» → «بيخطّط».

**Outputs grid:** one card per output — thumbnail, duration, hook text, one-line `why`, and
`[معاينة] [افتح في المحرر] [رندر وحمّل]`. Preview plays inline with zero render (§9). Opening
any card loads the existing `TimelineEditor`, which now shows a **video lane** whose clips can
be dragged, trimmed and deleted like any other track.

**New/changed files:** `frontend/src/components/video-outputs.tsx` (new grid + inline preview
player), `timeline-editor.tsx` (video lane + seek-jumping preview), `video-tab.tsx` (render the
grid after upload), `lib/api.ts` (source/outputs types + endpoints).

## 11. API

All under the existing `/projects/{project_id}/video` router:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/sources` | upload → create a `VideoSource`, start understanding+planning (202) |
| `GET` | `/sources/{id}` | poll status/stage/progress + `understanding.layers_ok` |
| `GET` | `/sources/{id}/outputs` | the planned outputs (full + reels) with their timelines |
| `POST` | `/jobs/{id}/render` | move a `planned` job onto the existing render path (202) |

The existing `/upload`, `/jobs`, `/render-timeline`, `/recaption`, `/approve-plan` endpoints stay
for backwards compatibility during the transition; `/approve-plan` becomes unused once the
outputs grid replaces the single-plan approval card (removed in Phase 2).

## 12. Fallbacks — the user always gets outputs

| Failure | Behaviour |
|---|---|
| Florence missing / fails / OOM | `layers_ok.frames = false`; understanding proceeds — **exactly today's quality**, no break |
| LLM unavailable / no key | deterministic candidates only → full montage (rule-based, as today) + up to 2 reels with `spoken` hooks |
| `story` layer fails | reels fall back to highlight-score ranking |
| `ripple` invariant violated | keep the pre-edit timeline, log, surface nothing broken to the renderer |
| cut/concat fails | render the full source (today's behaviour) |
| Model cannot load (VRAM) | skip that layer, record it in `layers_ok` |

## 13. Testing

| Unit | Focus |
|---|---|
| **`ripple()`** | **property tests — the heaviest.** The five invariants in §8.2 |
| `_norm_video` | malformed/overlapping/out-of-range clips; missing `src`; legacy timeline with no video track |
| `understanding` | pure assembly with mocked layers; each layer failing independently sets `layers_ok` correctly |
| `reels.candidate_windows` | deterministic candidates from a synthetic understanding; empty input |
| `reels.normalize_reel_plan` | unknown ids dropped, hook forced first, caps applied, empty `keep` → `None` |
| `plan_reels` | mocked gateway → validated plans; LLM failure → `None` → deterministic path |
| Integration | tiny real clip → understanding (vision mocked) → planning (LLM mocked) → 1 full + N reels → render one → `ffprobe` duration == Σ video-clip durations |
| E2E (manual flag) | real gateway + real upload, end to end |

Tests run with `backend/.venv310/Scripts/python.exe -m pytest`, alongside the existing 18.

## 14. Success criteria

1. A 4-minute talking clip yields a **full montage + 3–4 reels**, each with a hook and a
   written reason, all previewable instantly with **zero renders**.
2. Opening a reel and deleting a video clip removes the captions inside it, ripples everything
   after it correctly, and the preview reflects it immediately.
3. **With no LLM key at all**, the user still gets a full montage plus two reels.
4. No render path fails across every fallback in §12.

## 15. Open questions

None blocking. Two decisions deferred to implementation: the exact keyframe-sampling count
(24–40, tuned against real clips) and whether the outputs grid renders the full montage eagerly
in the background — both are tunable constants, not architecture.
