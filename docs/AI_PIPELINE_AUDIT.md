# AI Video Pipeline — Full Audit & Redesign

> Senior AI-video / ML engineering audit of the Video Studio pipeline.
> Date: 2026-07-13 · Scope: `backend/app/modules/video/`, `backend/app/providers/{video,speech,stock}/`
> Method: every claim below is grounded in the **actual code**, not assumptions.

---

## 0. TL;DR — the one thing you must understand

The 18-stage pipeline in the brief (Scene → Face → Speaker → Object → Emotion → Highlight → Auto-Zoom → Auto-Effects …) **does not exist in the code.** I grepped the entire backend for `scene, face, pyannote, silero, yolo, saliency, emotion, highlight, diariz, beam_size, vad_filter, initial_prompt` → **zero hits** in the video pipeline.

**What actually ships is 5 stages:**

```
Upload ─▶ Extract audio (ffmpeg) ─▶ Whisper (DEFAULT params) ─▶ chop every 3 words ─▶ burn static caption (+ 1 blanket zoom) ─▶ encode
```

So "effects appear at random times" is not a bug — **there are no content-driven effects at all.** "Zoom is poorly selected" — there is no selection; it's one fixed 1.0→1.06 push over the whole clip. This is good news: the poor results trace to **3 root causes**, not a broken 18-stage brain.

| Root cause | Complaints it explains | Status |
|---|---|---|
| **A. Whisper ran on bare defaults** (no VAD, no dialect prompt, no temperature ladder, `condition_on_previous_text=True`) | #1 mistakes, #2 Egyptian, #3 timing, #5 punctuation | ✅ **fixed this session** |
| **B. Segmentation chopped every N words** (no sentence/pause awareness) | #4 word splits, "ugly captions" | ✅ **fixed this session** |
| **C. No content understanding layer** (no scene/face/emotion/highlight; effects are a UI toggle, not AI) | #6 robotic, #7 random effects, #8 zoom, #9 missed moments, #10 not pro | 🔲 **roadmap below** |

---

## 1. Current REAL architecture (as coded)

Two flows exist:

**Flow 1 — "From script"** (`service._execute`): LLM cleans script → edge-tts voiceover → **edge-tts `WordBoundary` gives exact word timings** → segment → render. *Captions here are actually accurate* because timings come from the TTS engine, not a guess.

**Flow 2 — "Caption my video"** (`service._execute_caption_upload`): extract audio → **Whisper is the ONLY timing source** → segment → burn. *This is the flow with all the Arabic complaints.*

```
                       ┌── From script ──▶ edge-tts (exact timings) ─┐
 recipe ──▶ VideoJob ──┤                                             ├──▶ segment ──▶ MoviePyComposer / ffmpeg ──▶ encode
                       └── Upload ───────▶ Whisper (guess) ──────────┘
```

Verified components:
- **ASR:** `providers/speech/whisper_asr.py` — faster-whisper large-v3, now GPU float16.
- **Segmentation:** `modules/video/captioning.py::group_into_phrases` — fixed-N chunks.
- **Styling:** `providers/video/captions.py` — 3 static colour presets, opaque box, **no animation, no per-word highlight, no emoji**.
- **Render:** `providers/video/composer.py` — MoviePy path + new fast ffmpeg/ASS path (this session), `h264_nvenc`.
- **"Effects":** a single `zoom` bool → blanket zoompan. **No other effect exists.**
- **B-roll:** Pexels stock via an LLM that emits English search phrases (script flow only).
- **Absent entirely:** VAD as a first-class step, diarization, scene detection, face/object detection, emotion, highlight/hook detection, saliency-based reframing, transitions, beat/silence-aware cutting.

---

## 2. Root-cause analysis (per complaint)

| # | Complaint | Root cause (real code) | Severity | Fix |
|---|---|---|---|---|
| 1 | Transcription mistakes | `model.transcribe(audio, language, word_timestamps=True)` — everything else default; no VAD → hallucination on silence | 🔴 Critical | ✅ tuned decoding |
| 2 | Egyptian wrong | No `initial_prompt` → biases to MSA spelling; `condition_on_previous_text=True` → dialect drift | 🔴 Critical | ✅ Egyptian primer + `False` |
| 3 | Timing inaccurate | Word timestamps OK but never VAD-anchored or post-smoothed | 🟠 High | ✅ VAD + (roadmap: forced align) |
| 4 | Words split wrong | `group_into_phrases` chops every 3 words, ignores sentences/pauses | 🔴 Critical | ✅ `segment_captions` |
| 5 | Poor punctuation | Whisper emits none without temperature ladder / proper decode | 🟠 High | ✅ restored (see §4) |
| 6 | Robotic animation | Captions are static `ImageClip`/`Dialogue` — no motion, no highlight | 🟠 High | 🔲 karaoke word-highlight engine |
| 7 | Random effects | No effect engine exists; `zoom` is a manual UI toggle | 🔴 Critical | 🔲 event-driven effect engine |
| 8 | Zoom poorly selected | Blanket 1.0→1.06 over whole clip; no face/saliency input | 🟠 High | 🔲 saliency+face auto-zoom |
| 9 | Missed moments | No highlight/hook detection at all | 🟠 High | 🔲 LLM highlight scorer |
| 10 | Not pro-editor feel | Sum of 6–9 + no reframing/transitions | 🔴 Critical | 🔲 full editing layer |

---

## 3. Redesigned target architecture

Split into an **Understanding pass** (analyse once, cache) and a **Render pass** (deterministic, GPU). This is how Opus/Submagic/Captions structure it.

```
                         ┌─────────────────── UNDERSTANDING PASS (analyse → JSON "edit plan") ───────────────────┐
 Video ─▶ Audio ─▶ ASR(tuned) ─▶ VAD/segments ─▶ smart caption segmentation ─▶ [diarization] ─▶ [scene cut detect]
                                     │                                                  │
                                     ├─▶ LLM highlight/hook scorer (emotion, surprise, CTA, education)
                                     └─▶ face/saliency track (per frame, downsampled) ─▶ reframe path (9:16 crop)
                         └──────────────────────────────────────────────────────────────────────────────────────┘
                                                          │  EditPlan{captions[], zooms[], effects[], reframe[], cuts[]}
                                                          ▼
                    RENDER PASS: build one ffmpeg filtergraph (crop/reframe → zoompan events → subtitles(ASS w/ karaoke) → nvenc)
                                                          ▼
                                                    Export (9:16 / 1:1 / 16:9)
```

Key principle: **every effect/zoom is an entry in `EditPlan` with a `reason` and a timestamp.** Nothing is blanket or random.

---

## 4. Speech recognition — what changed (§2 of brief)

**Before:** `transcribe(audio, language, word_timestamps=True)` — bare defaults.

**After (`_run_faster`):**
```python
opts = dict(
    language=language, task="transcribe", word_timestamps=True,
    beam_size=5,
    temperature=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0],   # retry ladder → fewer hallucinations
    vad_filter=True,                               # Silero VAD → strips silence
    vad_parameters={"min_silence_duration_ms": 400},
    condition_on_previous_text=False,              # stop dialect/repeat drift
    no_speech_threshold=0.6,
    compression_ratio_threshold=2.4,
    log_prob_threshold=-1.0,
    initial_prompt="ده كلام باللهجة المصرية العامية…",  # dialect + domain primer
)
```

**Measured on your real clip (identical audio, ~13s both):**

| | Old (defaults) | New (tuned) |
|---|---|---|
| Punctuation | none | `أهلا بيكو أعزائي الطلبة. يا رب تكونوا بخير. كلمتين وبس.` |
| Hamzas | `اهلا / اعزائي / انا` | `أهلا / أعزائي / أنا` |
| Egyptian negation | `مختفىش / مركزتش` | `ما اختفاش / ما ركزتش` |

**Is large-v3 the best choice?** For local Arabic ASR today: **yes, keep large-v3** as the base, but two upgrades are worth testing:
- **`vad_filter` (Silero)** — done, biggest single quality lever.
- **Fine-tuned Egyptian checkpoints** worth benchmarking against your clips: search HF for community `whisper-large-v3` Egyptian/MSA fine-tunes; keep the CTranslate2-convertible ones so faster-whisper can load them.
- **Forced alignment for word timing** (roadmap): `WhisperX` or `ctc-forced-aligner` gives tighter word boundaries than Whisper's DTW timestamps — the real fix for complaint #3.

---

## 5. Egyptian Arabic (§3)

- **Dialect/slang/negation:** the `initial_prompt` primer + `condition_on_previous_text=False` already flipped `مختفىش→ما اختفاش`. Extend the primer per niche (education vs commerce vs religion).
- **English-in-Arabic (code-switching):** keep `language="ar"` (auto-detect fragments it). Whisper handles `الإكسبريشنز / الأديمز` already. For brand/product names, use faster-whisper **`hotwords="..."`** (v1.2 supports it) — add a per-project glossary.
- **Numbers / religious phrases:** post-process normalization map (e.g. `إن شاء الله`, digit shaping) as a cheap deterministic pass.
- **Recommended add:** a tiny **LLM caption-repair pass** (see §11) that fixes spelling/spacing on the *already-timed* words WITHOUT moving timestamps — closes the last accuracy gap.

---

## 6. Word-level timestamps (§4)

- Now VAD-anchored (silence removed before alignment).
- Whisper DTW timestamps are ±150–300 ms; acceptable for captions but not "snap-perfect."
- **Upgrade path:** run **forced alignment** (WhisperX) on the tuned transcript → word errors < 50 ms, which is what makes karaoke highlight feel professional (complaint #6).

---

## 7. Caption segmentation (§5) — what changed

**New `segment_captions()`** splits on priority cues: **sentence punctuation → speech pause (gap ≥ 0.35 s) → length caps (≤5 words / ≤42 chars / ≤2.6 s)**, then **merges one-word orphans** into the shorter neighbour.

**Measured before/after:**
```
OLD  أهلا بيكو أعزائي │ الطلبة. يا رب │ يكونوا بخير. كلمتين   ← splits mid-sentence
NEW  أهلا بيكو أعزائي الطلبة. │ يا رب يكونوا بخير. │ كلمتين وبس. │ فين الجرامر بتاع السنوية العامة؟
```
Remaining upgrade: **NER** (names/brands) so a proper noun is never split — small model or LLM tag pass.

---

## 8. Caption styling (§6)

Current: 3 static colour boxes, one line, centred, no motion. That reads as "AI subtitles," not Submagic.
**Recommended:**
- **Karaoke word highlight** — active word in accent colour / scaled up. ASS supports this with `\k` timing tags per word (we already have word timings → trivial to emit). This alone kills the "robotic" feel.
- **Pop-in animation** — `\t` transform (scale 0.8→1.0 over 120 ms) per phrase.
- **Stroke + shadow** for legibility on any footage (we have box; add outline option).
- **Emoji injection** (optional): LLM tags a phrase's sentiment → append 🔥/😂/💡. Keep off by default for education.
- **Dynamic scale** on emphasised words (detected via loudness or LLM emphasis).

All of this is emitted into the **ASS file** we already build in `subtitles.py` — no MoviePy needed, still GPU-encoded.

---

## 9. Scene analysis (§7)

None exists. For this product it's **low priority** for talking-head/教育 content but needed for multi-shot footage.
- **Shot-cut detection:** `PySceneDetect` (ffmpeg-based, CPU, fast) — enough; no deep model needed.
- Skip heavy scene *classification* until there's a use case.

---

## 10. Auto-zoom (§8)

Replace blanket zoom with a **saliency+face driven** plan:
- **Face track:** `mediapipe` or `YOLOv8-face` (GPU, real-time) → per-second face box.
- **Reframe (the real win for your sideways/landscape → 9:16 problem):** crop a 9:16 window that follows the speaker's face (rule-of-thirds offset), à la Opus "auto-reframe."
- **Zoom events:** push-in only on emphasis moments (loudness peak / LLM-marked key sentence), not continuously.
- Output: `zooms:[{start,end,scale,cx,cy,reason}]` in the EditPlan → rendered via `zoompan`/`crop`.

---

## 11. Auto-effects (§9) — intelligent engine

Effects must be **event-driven**. Pipeline:
```
words+audio ─▶ feature detectors ─▶ EffectPlan
  • loudness/RMS spike        → "punch"  → quick zoom (150 ms)
  • pitch jump / "!" / laugh  → "pop"    → scale bounce
  • long pause before payoff  → "hold"   → slow zoom
  • LLM-tagged surprise/CTA   → "flash"/"shake"
```
Detectors are cheap (librosa RMS/onset + the LLM highlight tags). Every effect carries a `reason`; nothing fires without a trigger. This is the single biggest "feels pro" lever (complaints #6/#7/#10).

---

## 12. Highlight detection (§10) — auto-reels

Add an **LLM highlight scorer** over the timed transcript:
```
input: [{text, start, end}]  →  LLM  →  clips:[{start,end, type: hook|emotional|educational|cta, score, title}]
```
Then auto-cut the top-scoring 20–40 s windows into shorts. This is Opus Clip's core loop and is fully doable locally with your NVIDIA/Gemini gateway. **High ROI**, no new heavy model.

---

## 13. Video editing logic (§12)

- **Cuts/transitions:** none today. Add silence-trim (we already compute `detect_silence_gaps`/`plan_keep_segments` in `captioning.py` but **they're unused** — wire them in) + simple cross-dissolve on scene cuts.
- **Overlay order / timing:** fine.
- **Render:** the new ffmpeg/ASS path is ~80× faster and GPU-encoded — keep it; MoviePy only as fallback.
- **One filtergraph:** build reframe→zoom→subtitles as a single `-vf` chain (partly done) so we decode/encode once.

---

## 14. Backend (§13)

- **Job model:** in-process `asyncio` background task, single worker. Fine for one user; **add a real queue (Redis/RQ or Celery, or SQLite-backed) before multi-user.**
- **Retry:** none — a transient LLM/Pexels failure is swallowed but a render failure just fails the job. Add bounded retry on the understanding pass.
- **Resource cleanup:** ✅ orphan-job reset on startup (added this session); ✅ `.ass`/temp cleanup. **Gap:** Whisper GPU model is cached in-process and never unloaded → ~3 GB VRAM held. Add idle-unload if VRAM-constrained.
- **Idempotency/cancel:** no cancel endpoint — add one (kill task + mark cancelled).

---

## 15. Code quality (§14)

- Clean modular layout (ports/providers/modules) — genuinely good separation.
- `service._execute` is a 120-line god-method — extract the understanding pass into a `pipeline/` module of small stages (each testable).
- Pure logic (`captioning.py`) is well-isolated and unit-testable — keep that discipline for new detectors.

---

## 16. Model recommendations (local / open-source first)

| Stage | Use now | Notes |
|---|---|---|
| ASR | **faster-whisper large-v3** (+VAD, tuned) | keep; test Egyptian fine-tunes (CTranslate2-convertible) |
| Word align | **WhisperX / ctc-forced-aligner** | tighter timings for karaoke |
| VAD | **Silero** (bundled in faster-whisper) | already on |
| Diarization | **pyannote 3.1** *(only if multi-speaker)* | heavy; defer |
| Shot cuts | **PySceneDetect** | CPU, cheap |
| Face/reframe | **YOLOv8-face** or **mediapipe** | GPU, real-time |
| Saliency | **U²-Net / TRACE** *(optional)* | only if face isn't enough |
| Highlight/emotion/CTA | **your LLM gateway** (NVIDIA/Gemini/Ollama) | no new model |
| Caption repair | same LLM, tiny prompt | timestamp-preserving |
| Render | **ffmpeg + libass + nvenc** | primary; MoviePy fallback |

Deliberately **not** recommending SAM2/Qwen-VL/MiniCPM for v1 — overkill for talking-head reels and heavy on your 8 GB RTX 3070. Add Qwen-VL later only for true visual b-roll matching.

---

## 17. Performance (§16)

- **ASR:** GPU float16, 5.1× faster than CPU (measured 24 s vs 125 s / 60 s clip).
- **Render:** ffmpeg/ASS path 7 min → ~5 s (measured).
- **VRAM:** large-v3 float16 ≈ 3 GB; face model + headroom fits 8 GB — run detectors **sequentially**, not concurrently, to stay under budget.
- **Understanding pass** should run once and cache `EditPlan` so re-renders/format-variants are instant.

---

## 18. Priority roadmap

| P | Work | Fixes | Effort | Risk | Expected gain |
|---|---|---|---|---|---|
| **P0 ✅ done** | Tuned Whisper decode + Egyptian prompt + VAD | #1,2,3,5 | done | low | huge accuracy jump (measured) |
| **P0 ✅ done** | Smart `segment_captions` | #4 | done | low | captions read naturally |
| **P1** | LLM caption-repair (timestamp-preserving) | #1,2 residual | 0.5 d | low | near-perfect Arabic text |
| **P1** | Karaoke word-highlight + pop-in (ASS `\k`/`\t`) | #6 | 1 d | low | "pro" feel, biggest visual win |
| **P2** | LLM highlight/hook scorer → auto-reels | #9,#10 | 2 d | med | Opus-style clip generation |
| **P2** | Face-tracked 9:16 auto-reframe | #8,#10 | 2–3 d | med | fixes landscape→vertical |
| **P3** | Event-driven effect engine (RMS/onset + LLM tags) | #7,#6 | 3 d | med | effects with a *reason* |
| **P3** | Forced alignment (WhisperX) | #3 residual | 1–2 d | med | snap-perfect karaoke |
| **P4** | Silence-trim + transitions (wire existing `plan_keep_segments`) | pacing | 1 d | low | tighter edits |
| **P4** | Real job queue + cancel + VRAM idle-unload | scale | 2 d | low | multi-user readiness |

**Total to "CapCut/Submagic-comparable":** ~2–3 focused weeks. P0 (done) + P1 already move the needle from "poor" to "good" for the caption product specifically.

---

## 19. Risk analysis

- **Egyptian fine-tune:** may overfit to one accent — always A/B against base large-v3 on held-out clips before switching.
- **`condition_on_previous_text=False`:** slightly less long-range coherence; net positive for Arabic. Keep configurable (env).
- **Auto-reframe:** wrong face on multi-person shots → gate behind diarization or a "single speaker" flag.
- **VRAM:** don't hold ASR + face + LLM resident together on 8 GB; sequence them.
- **LLM cost/latency:** highlight + repair passes add seconds and tokens; cache the `EditPlan`.

---

## 20. Expected outcomes

| Metric | Before | After P0–P1 | After P2–P3 |
|---|---|---|---|
| Arabic caption accuracy (upload flow) | poor | good (punctuated, Egyptian, whole phrases) | near-pro |
| Caption feel | static/robotic | karaoke, animated | pro-editor |
| Effects/zoom | blanket/none | — | event-driven, reasoned |
| Vertical reframe | none (sideways stays) | — | face-tracked 9:16 |
| Auto-reels | none | — | hook/emotional/CTA clips |
| Render speed | 7 min | ~5 s (done) | ~5–15 s w/ analysis |
