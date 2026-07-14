# Auto-Reframe (9:16 face tracking) + Smart Effects + Auto-Orientation

_Added 2026-07-13. This is the "make an uploaded clip look like a real editor cut it"
layer that the [pipeline audit](AI_PIPELINE_AUDIT.md) put on the roadmap (P2/P3)._

Three features, all running **inside the single caption-burn ffmpeg pass** — no extra
encode, no MoviePy Python frame loop. They apply to the **"Caption my video"** (upload)
flow. Everything is **best-effort**: if a model or a face is missing, we fall back to a
sensible default and the render still succeeds.

| Feature | What it does | UI |
|---|---|---|
| **9:16 auto-reframe** | Crops a landscape clip to a vertical 9:16 window that **pans to follow the speaker's face** (like Opus/CapCut). | Toggle: *"قص عمودي 9:16 + تتبّع الوش"* |
| **Orientation fix** | Stands **sideways** footage upright. `auto` uses the face detector to decide; or the user picks a rotation and **previews it before render**. Works with OR without reframe. | Buttons + live preview: *"الاتجاه (Orientation)"* |
| **Smart zoom** | Reads the audio and **punches in ~8% on the loud/emphasis beats**, easing back out. Not a random/blanket zoom. | Effect chip: *"Smart zoom (punch on emphasis)"* |

---

## 1. How it works

Code lives in [`backend/app/providers/video/reframe.py`](../backend/app/providers/video/reframe.py);
it's wired into [`composer.py`](../backend/app/providers/video/composer.py)'s ffmpeg fast path.

### Face detection — YuNet (OpenCV)
- Model: **`face_detection_yunet_2023mar.onnx`** — a **232 KB** ONNX detector, fast on CPU
  (no GPU needed, no torch). Bundled at **`backend/models/face/`** so the feature is
  portable — override with `FACE_MODEL_FILE`.
- The model is **committed to the repo** (it's tiny and has no auto-download like Whisper),
  via a `.gitignore` exception. Dependency: `opencv-python-headless` (in `requirements-media.txt`).

### Orientation fix (`detect_orientation` + manual override)
Runs **independently of reframe** — computed up front and applied as an ffmpeg `transpose`
at the very front of the chain (`composer._resolve_rotate`).
- **Manual** (`cw`/`ccw`/`180`/`none`): honoured verbatim. The frontend shows a **live
  preview** of the picked file (CSS-rotated) so the user confirms it's upright *before*
  committing to a render.
- **`auto`** (default): YuNet is trained on **upright** faces, so we sample ~5 frames,
  score the best face at all four rotations (0/90/180/270° CW), and pick the winner — but
  only override 0° when it's a **clear win** (>1.4×), so correctly-shot video is never
  needlessly rotated.

Without reframe, the fix just stands the full frame upright (no crop); with reframe, faces
are tracked on the already-corrected frames.

### Face-tracked pan (`track_faces` → `build_pan_sendcmd`)
- Sample faces a few times/sec (`REFRAME_DETECT_FPS`, default 5), take the dominant face
  (largest × confidence), record its centre.
- **EMA-smooth** the trajectory (`REFRAME_SMOOTH`, default 0.82) so the crop **glides**
  instead of jittering, and resample to dense keyframes (`REFRAME_CMD_FPS`, default 12).
- Emit an ffmpeg **`sendcmd`** script that drives the `crop` filter's `x`/`y` over time,
  then `scale` up to 1080×1920. Missing faces hold the last position (or centre).

### Smart zoom (`find_emphasis_beats` → `zoom_expr`)
- Decode the audio to a mono 8 kHz envelope (via the bundled ffmpeg — no audio library),
  compute short-time RMS, and pick local peaks above `mean + 1σ`, spaced ≥1.1 s apart,
  keeping the strongest few (`EFFECT_MAX_PULSES`, default 10).
- Build a **`zoompan` z-expression**: `1.0` baseline **+ a gaussian punch** at each beat
  (`z = 1 + Σ gain·exp(-((t-tᵢ)²)/2w²)`). Combines with the slow "zoom" (Ken Burns) ramp
  if that chip is also selected.

### Final filter chain (reframe + smart, both on)
```
[transpose (if sideways)] → sendcmd+crop (pan) → scale 1080×1920 → fps
  → zoompan (emphasis punches) → subtitles (Arabic RTL captions) → h264_nvenc
```

## 2. Tunables (env)

| Var | Default | Meaning |
|---|---|---|
| `FACE_MODEL_FILE` | bundled | Path to the YuNet ONNX. |
| `REFRAME_DETECT_FPS` | `5` | Face samples per second. |
| `REFRAME_CMD_FPS` | `12` | Crop keyframes per second (pan smoothness). |
| `REFRAME_SMOOTH` | `0.82` | EMA weight; higher = calmer/slower pan. |
| `EFFECT_ZOOM_GAIN` | `0.08` | Punch-in depth on a beat (8%). |
| `EFFECT_ZOOM_WIDTH` | `0.16` | Pulse half-width in seconds. |
| `EFFECT_MAX_PULSES` | `10` | Max emphasis beats to punch on. |
| `EFFECT_MIN_GAP` | `1.1` | Min seconds between beats. |

## 3. API

`POST /projects/{id}/video/upload` (multipart) gained:
- `reframe: bool` — turn on 9:16 face-tracked reframe.
- `orientation: str` — `auto` (default) | `none` | `cw` | `ccw` | `180`.
- `effects` — comma list, now supports `smart` (emphasis punch) alongside `zoom`.

`reframe`/`orientation` are stored on the job recipe and preserved through **re-caption**
(the editor), so editing words/emoji/sound re-renders the same vertical, upright cut.

## 4. Verified

Tested on a real sideways 1280×720 landscape teacher clip:
- Auto-orientation detected **90° CW** and stood it upright. ✅
- Reframe produced a **1080×1920** vertical cut centred on the speaker's face, following
  him as he moved. ✅
- Smart zoom found **8 emphasis beats** and punched in on each. ✅
- Arabic captions burned **RTL-correct with emoji** (`النهاردة درس مهم جداً 🔥`). ✅
- Output is browser-safe `yuv420p (tv)`, `+faststart`, GPU-encoded. ✅

## 5. Limits / next
- Single dominant face (best for talking-head). Multi-speaker "switch to whoever's talking"
  would need speaker diarisation (roadmap).
- Orientation & pan run on the CPU (YuNet is tiny); the encode is on the GPU (nvenc).
- Auto-orientation currently only runs when **reframe** is on. A future pass could offer it
  standalone for the "keep my aspect ratio" case.
