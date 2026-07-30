---
name: remotion-motion-graphics
description: Author professional, verified motion-graphics videos programmatically with Remotion (React/TS) — springs, staggered entrances, Ken Burns, 5-layer stacks, color grade + grain, frame-verified renders. Triggers on "موشن جرافيكس بجودة عالية", "remotion", "animated intro/outro/lower-third". ⚠️ LICENSE-GATED: Remotion needs a PAID company license for commercial use — do NOT wire into the shipped SaaS until the founder approves. See the gate below.
---

# Remotion Motion Graphics (⚠️ license-gated)

Adapted from haidrrrry/claude-remotion-skill (skill = MIT). **The Remotion framework itself is NOT free for companies.**

## ✅ DECISION (2026-07-29): FREE ffmpeg port — do NOT adopt Remotion
The founder chose to keep the stack free and **port the 10 principles into the existing `motion.py` + ffmpeg pipeline** instead of licensing Remotion. This skill stays **knowledge-only**. Remotion is NOT to be added to product deps. See "Free alternative" at the bottom — that is now the mandated path.

## 🚧 LICENSE GATE — READ FIRST
Remotion uses a source-available license that requires a **paid Company License** once you're a company / making money / more than a few developers. This **conflicts with the project's free/open-source constraint** — see [free-models-constraint].
- **Do NOT** add `remotion` to the product's dependencies or render path without the founder's explicit approval and a purchased license.
- The shipped SaaS already has a **100% free** motion pipeline: `motion.py` (PIL generators) + ffmpeg FX folded into the caption pass (shake/glitch/blur/progress-bar) + the editable timeline. See [auto-montage], [timeline-editor].
- Use this skill for **knowledge / local authoring / evaluation** only, or after the license decision is YES.

## Why the technique still matters (even if we don't ship Remotion)
The 10 rules below are *motion-design principles*, not Remotion-specific. We can port the ideas that are missing into the free `motion.py`/ffmpeg pipeline (easing, staggered entrances, exits, idle micro-motion, Ken Burns) without paying anyone.

## The 10 non-negotiable rules
1. **Easing always** — never linear; `spring()` or `interpolate()` with easing + clamped extrapolation.
2. **Multi-property entrances** — animate opacity + translateY + scale together (≥ 2–3 props).
3. **Stagger everything** — 3–6 frame offsets on lists/text/cards.
4. **Exits exist** — faster than entrances (~10 vs ~20 frames).
5. **5-layer stack** — background mesh → assets → graphics → color grade → grain/vignette. Never flat solids.
6. **Ken Burns + OffthreadVideo** — every still gets slow scale 1→1.08 + pan; all video via `<OffthreadVideo>`.
7. **Idle motion** — anything on-screen > 2s gets subtle sin-wave micro-motion.
8. **FPS-derived timing** — all frame counts from `useVideoConfig().fps`; no magic numbers.
9. **Centralized theme** — one `src/theme.ts` (colors/easings/fonts); no inline hex.
10. **Verify before delivery** — render, extract frames with ffmpeg, inspect, fix, re-render.

## If/when approved — setup & render
```bash
npm i remotion @remotion/cli react react-dom      # ⚠️ triggers license obligation
# structure: src/index.ts → src/Root.tsx → src/scenes/ → src/components/ ; theme in src/theme.ts
npx remotion render src/index.ts <CompId> out/video.mp4 --codec h264 --crf 17
# verify: extract key frames, inspect spacing/overflow/layer-order/contrast/timing
```
Scene rhythm: **HIT → hold (15–20f) → build → HIT.** Assets in `public/`, load via `staticFile()`; get footage fps/duration with `ffprobe` first. Full pattern library (17 patterns) lives in the source repo's `references/motion-patterns.md`.

## Free alternative (default until license = YES)
Port rules 1–7 into `motion.py` + ffmpeg: easing via `sendcmd`/expression curves, staggered `enable='between(t,…)'`, Ken Burns via `zoompan`, grain via `noise`/overlay, vignette filter. Zero license cost. This is the recommended path for the shipped product.
