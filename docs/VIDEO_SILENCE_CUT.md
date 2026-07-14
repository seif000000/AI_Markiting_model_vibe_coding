# Silence Auto-Cut + Director smart_zoom wiring

_Added 2026-07-14._ Two finishing touches to the "AI editor" that make an uploaded clip
feel like a human cut it.

## 1. Silence auto-cut ✂️

Removes the long dead-air gaps from an uploaded clip so the pace tightens — the headline
"AI editor" feature alongside auto-reframe.

### The clever bit: cut BEFORE transcribing
It runs as the **first** step of the caption-upload flow, **before** Whisper. That sidesteps
the hard part (re-mapping caption timings onto a shortened video): because Whisper then runs
on the already-trimmed audio, **every caption timing lands on the new timeline
automatically**, with zero re-mapping and zero desync risk.

### How the cut stays in sync
`backend/app/providers/video/silence.py`:
- **Detect** — reuse `reframe._load_audio_envelope` (bundled-ffmpeg RMS envelope). An
  **adaptive** threshold between the clip's own noise floor and speech level marks
  voiced/silent hops, then we collect silent runs `>= SILENCE_MIN_SEC` as cuts (shrunk by
  `SILENCE_PAD_SEC` each side so speech onsets aren't clipped). `keep` = the complement.
- **Trim** — one ffmpeg pass with `select`/`aselect` + `setpts`/`asetpts`: keep only the
  chosen time ranges and renumber timestamps so **audio and video stay locked in step**
  (the standard, drift-free method).

**Guard rails** (never gut a clip on a misfire): skip if it would remove `< SILENCE_MIN_TOTAL`
or leave less than `SILENCE_KEEP_FLOOR` of the clip. Best-effort everywhere — any detection
or encode problem returns the original clip and the render proceeds.

### Re-caption stays consistent
When silences were cut, the trimmed file path is persisted on the job
(`recipe.trimmed_source`). Re-caption reuses **that** file, so the user's edited caption
timings (which are on the trimmed timeline) still line up on re-render.

### Wiring
- Upload form field `trim_silence` (bool) → `recipe.trim_silence`.
- `service._execute_caption_upload` step 0 (before audio extract) trims when
  `trim_silence` and it's the first pass; persists `trimmed_source`.
- Frontend: a **"قص الصمت الأوتوماتيك ✂️"** toggle in the upload panel (`video-tab.tsx`).

Verified on a 12 s clip with two 3 s silent gaps → detected the two voiced regions, removed
**5.4 s**, output **6.6 s** with both audio+video streams present and in sync.

### Config (`.env`)
```
SILENCE_MIN_SEC=0.55     # only cut gaps at least this long
SILENCE_PAD_SEC=0.12     # breathing room kept each side of a cut
SILENCE_MIN_TOTAL=0.4    # skip the whole thing if we'd remove less than this
SILENCE_KEEP_FLOOR=0.35  # never keep less than 35% of the clip (misfire safety)
```

## 2. Director `smart_zoom` now applies on re-render

Previously the AI Director's `smart_zoom` flag was returned but never took effect — the
effect set was fixed at upload and re-caption reused it. Now:

- `RecaptionRequest.effects` (optional) can **override** the effect set on re-render.
- `service.submit_recaption(..., effects=...)` uses it when provided, else keeps the
  upload-time effects.
- Frontend `runAutodirect()` remembers `res.effects` (`["smart"]`) and `submitRecaption()`
  passes it through — so hitting **"أعد الرندر"** after the Director actually burns in the
  smart zoom, and the UI tells the user that's what will happen.

## Still pending (roadmap)
- Highlight scoring → auto-generate short reels from a long clip.
- Beat-synced cuts to background music.
