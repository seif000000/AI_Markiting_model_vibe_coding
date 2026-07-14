# Export Quality (High / Fast)

_Added 2026-07-13._ The "Caption my video" flow now exports at a **quality tier** you
pick before render — because the previous single setting downscaled and under-encoded
footage, which is what made outputs look soft. 100% free & local (no paid upscaler).

## The two tiers

| Tier | For | What it does |
|---|---|---|
| **🎬 High** (default) | The final cut you publish | Keeps **native resolution** (up to 1920 on the long edge — a 1080p landscape stays 1080p instead of being capped to 1080 *wide*), a **slower/better encoder preset**, higher bitrate, and a **light sharpen**. |
| **⚡ Fast** | Quick previews / drafts | Caps width at the old `max_width` and uses a faster preset — smaller files, quicker renders. |

Why a light sharpen? Reframe **upscales** the 9:16 crop and `zoompan` **resamples** the
frame — both soften edges slightly. A mild luma-only `unsharp` restores crispness without
ringing. It only runs in High.

## Under the hood (`composer.py`)

- `_detect_codec()` — picks `h264_nvenc` (NVIDIA GPU) if available, else `libx264` (CPU).
  Cached; force CPU with `VIDEO_ENCODER=cpu`.
- `_pick_encoder(quality)` — returns the codec + params for the tier:

| | High | Fast |
|---|---|---|
| **nvenc** | `-preset p7 -rc vbr -cq 19 -b:v 0 -spatial-aq 1 -temporal-aq 1 -bf 3` | `-preset p4 -cq 23` |
| **libx264** | `-preset slow -crf 18` | `-preset medium -crf 23` |

`-spatial-aq`/`-temporal-aq` tell nvenc to spend bits where the eye notices (faces, edges,
motion) instead of flat areas — a big perceived-quality win at the same size.

Audio also steps up: **192 kbps** AAC in High vs 128 kbps in Fast.

## API

`POST /projects/{id}/video/upload` gained `quality: str` (`high` default | `fast`).
It's stored on the job recipe and preserved through **re-caption**, so editing
words/emoji/sound keeps your chosen quality.

## Tunables (env)

| Var | Default | Meaning |
|---|---|---|
| `VIDEO_ENCODER` | `auto` | `cpu` forces libx264 (ignore the GPU). |
| `CAPTION_HQ_MAX_WIDTH` | `1920` | Long-edge cap in High tier. |
| `CAPTION_HQ_SHARPEN` | `unsharp=5:5:0.5:5:5:0.0` | The High-tier sharpen filter (set empty-ish to disable). |

## Roadmap
- **Per-platform export presets** (Reels/TikTok/YouTube target bitrates) — next.
- **Optional AI upscale** (Real-ESRGAN) for short clips on the RTX 3070 — opt-in, since
  it's heavy on 8 GB VRAM.
