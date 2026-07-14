# AI Director + Multi-Layer Timeline

_Added 2026-07-13._ Two connected pieces that turn the Video Studio from "burn captions"
into a real **AI-assisted editor**:

1. **Multi-layer timeline** — captions, stickers and sound-FX stacked as **lanes on one
   time axis** with a shared playhead (CapCut/Premiere-style).
2. **AI Director** — an LLM reads the transcript and **auto-plans sticker overlays (+
   smart zoom)**, dropping them straight onto those lanes for you to tweak.

The Director *proposes*, you *dispose* — human-in-the-loop, then re-render.

---

## 1. Multi-layer timeline (`frontend/src/components/timeline-layers.tsx`)
One unified view above the detail panels, showing three stacked lanes:

| Lane | Source | Interaction |
|---|---|---|
| **كابشن** | the edited caption lines | click a clip → seek there (read-only) |
| **ستيكرز** | image/sticker overlays | **drag** to move in time, **drag the edges** to trim in/out, click to select |
| **صوت** | sound-FX cues | **drag** to move in time |

A **shared playhead** (synced to the result `<video>`) runs across all lanes; click the
ruler to seek. The per-clip *detail* (sticker position/animation, SFX volume) stays in the
panels below — but **time** lives on the timeline.

### The important architectural bit
All three layers are now a **single source of truth** lifted into the Video Studio tab
(`overlayItems`, `sfxItems`, `editCaps`). The unified timeline and the detail panels
(`OverlayEditor`, `SfxTimeline`) are **controlled** by that same state, so dragging on the
timeline and editing in a panel can never disagree. This is the "timeline JSON" foundation
the roadmap called for: **what you arrange is exactly the cue list that gets rendered**,
and it's also exactly what the AI Director writes into.

---

## 2. AI Director (`backend/app/modules/video/director.py`)
The **🎬 المخرج الذكي** button (in the caption editor) calls
`POST /projects/{id}/video/jobs/{jobId}/autodirect`:

1. The job's **transcript** (timed caption lines) + the **sticker catalog** (the builtin
   library, id + meaning) are handed to the **LLM gateway** (free Gemini now, any provider
   later).
2. The LLM returns a plan: **3-8 stickers** placed at meaningful moments —
   like/share/subscribe near calls-to-action, 🔥/💯/⭐ on emphatic lines, ✅ on results —
   each with `start/end`, a position kept **off the speaker's face** (upper/lower third),
   and an **animation**; plus a `smart_zoom` flag.
3. The backend **validates** every suggestion (real sticker id, times inside the clip,
   known animation), enriches each with its `name`+`url`, and returns the cue list.
4. The frontend drops them onto the **timeline layers**. You nudge/trim/delete, then
   **"أعد الرندر"** burns them in with the captions, sound and effects.

**Best-effort:** if the LLM is unavailable or returns junk, the endpoint returns an empty
plan and the UI says "no suggestions" — it never fails the editor.

### API
`POST /jobs/{id}/autodirect` → `{ overlays: [{ file, name, url, start, end, x, y, width,
scale, anim, opacity, rotate, reason }], effects: ["smart"?] }`. Read-only — it plans, it
does not render.

---

## Why this order (built the layers first)
The AI Director is "easy" *because* the overlay engine + cue shape already exist — it just
writes the same JSON a human would. That's why the roadmap built **overlays → timeline →
Director**: each layer makes the next one cheap.

## Roadmap (next for the Director)
- **Silence / filler auto-cut** — detect dead air from the audio envelope and tighten the
  cut (the other headline "AI editor" feature). Needs careful A/V-sync re-stitching, so
  it's its own pass.
- **Highlight scoring** → auto-generate short reels from a long clip.
- **Honour `smart_zoom`** from the Director through re-caption (today the effect set is
  chosen at upload; wiring the Director's flag into re-render is a small follow-up).
- **Beat-synced cuts** to background music.
