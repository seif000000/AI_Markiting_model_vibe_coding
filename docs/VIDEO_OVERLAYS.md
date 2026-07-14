# Animated Image & Sticker Overlays (CapCut / Premiere-style)

_Added 2026-07-13._ Drop **images and stickers** onto the video, drag them where you
want, give each an **animation** (pop / slide / fade / bounce / shake), size, opacity,
rotation and its own **start/end** — then re-render burns them in. This is the
foundation layer the R&D roadmap called for: a **timeline of overlay cues** that the
frontend preview and the backend renderer consume from the *same shape*, so what you
arrange is exactly what gets rendered. 100% free & local.

This is the concrete answer to *"لما نقول اعملو شير و لايك، صور بتتظبط و تصغر و تكبر"* —
a 👍 or an "اشترك دلوقتي" badge that pops in, sits where you drag it, and animates.

## Parts

### 1. Library — starter pack + your uploads
`backend/app/modules/video/overlays.py`
- A **starter pack of 19 stickers** ships in the repo (`backend/assets/overlays/`),
  generated with **Pillow**: colour **emoji** (👍 ❤️ 🔥 🔔 💯 😮 🎉 ⭐ ✅ 👉 👏 🚀) rendered
  via the OS colour-emoji font, plus **text badges** (English `LIKE/SHARE/FOLLOW/SUBSCRIBE`
  and Arabic `اعمل لايك / اشترك دلوقتي / تابعنا`). No licensing, no download.
- The PNGs are **committed** (like the YuNet model and SFX pack), so a fresh clone has
  them even with no emoji font present. Generation only runs once, best-effort.
- On first use they're copied into `storage/overlays/` (served via `/media/`).
- You can **upload your own** images (`png/webp/jpg/gif`) — logos, custom stickers.

### 2. Animations (`backend/app/providers/video/overlays.py`)
Each preset maps the sticker's local time → (scale, x-offset, y-offset); opacity fades
at the edges via a cross-fade:

| Preset | Feel |
|---|---|
| **pop** | scales from tiny → slight overshoot → settle (the signature CapCut pop) |
| **fade** | fades in and out, no motion |
| **slide-up / -down / -left / -right** | glides in from an edge, glides back out |
| **bounce** | damped vertical bounce on entry |
| **shake** | constant small jitter — "attention!" |
| **none** | static |

Tunables: `OVERLAY_IN_SEC` (0.35), `OVERLAY_OUT_SEC` (0.30).

### 3. Rendering (`render_overlays`)
A small **MoviePy pass** that runs **after** the caption burn (so stickers sit on top of
the captions) and **before** the SFX mix (which copies the video untouched):
- MoviePy is used here because it handles **transparency + time-varying
  scale/position/opacity/rotation** cleanly, which raw ffmpeg `overlay` does not.
- Each sticker is fitted to its `width` (fraction of the frame), animated by its preset,
  centred at `(x, y)` fractions, then composited. Result is **GPU-encoded** at the job's
  quality tier (`docs/VIDEO_EXPORT_QUALITY.md`).
- **Best-effort**: a bad sticker is skipped; a failed pass keeps the un-overlaid video.

### 4. Editor UI (`frontend/src/components/overlay-editor.tsx`)
Lives in the caption editor, below the SFX timeline. **WYSIWYG** — the preview plays the
already-captioned video with the stickers on top:
- **Palette** of library thumbnails (＋ upload your own). Click one → it's placed at the
  current playhead time.
- **Drag the sticker on the video** to position it. A scrubber + play/pause let you find
  the right moment; the visible stickers update as you scrub.
- **Selected-sticker controls**: animation dropdown, size, opacity, rotation, and
  `بداية/نهاية = الآن` buttons to set its in/out points to the current time. Delete.
- The single **"أعد الرندر بالتعديلات"** button re-renders **captions + sound + stickers**
  together.

## API (under `/projects/{id}/video`)
- `GET  /overlays` → `{ overlays: [{ id, name, url, builtin }] }` — the library.
- `POST /overlays` (multipart `file`) → add an image, returns its item.
- `POST /jobs/{id}/recaption` → now also accepts `overlays: [{ file, start, end, x, y,
  width, scale, anim, opacity, rotate }]`. Stored on the recipe as `overlay_cues`.

x/y/width are **fractions of the frame** (0..1) so a placement is resolution-independent.

## Order of passes (uploaded-video flow)
```
Whisper → caption burn (ffmpeg, GPU)  →  overlays (MoviePy, GPU encode)  →  SFX mix (copy video)
```

## Verified
Rendered a 720×1280 test clip with three overlays: 👍 (pop, upper-left), 🔥 (shake,
upper-right), and an "اشترك دلوقتي" badge (slide-up, bottom). Frame at t=2s confirmed all
three composited at the right spots, transparent, over the video, audio preserved. ✅

## Limits / next
- Overlay pass re-encodes the video in Python (MoviePy) — a few seconds for a short clip;
  fine for social. A future ffmpeg-native overlay path could remove the extra encode.
- One shared library per install (matches the SFX library).
- **Next (AI Director):** let the LLM read the transcript and *auto-place* stickers/emoji
  ("اعمل لايك" near the CTA) by emitting these same overlay cues — see the roadmap.
