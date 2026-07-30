# Skills Library — external skills reviewed, adapted & installed

**Date:** 2026-07-29 · **Location:** all skills live inside the project at `.claude/skills/<name>/SKILL.md` (portable — nothing installed outside the repo).

This documents the 4 external skill sources the founder shared, what each does, the **licensing/cost verdict**, exactly **what we downloaded/adapted**, and **how each maps to a SaaS module**.

---

## Sources reviewed

| # | Source | License | Verdict |
|---|--------|---------|---------|
| 1 | [charlie947/social-media-skills](https://github.com/charlie947/social-media-skills) (17 skills) | MIT | ✅ Adopt the free methodology skills; drop paid deps (Apify/ElevenLabs/HeyGen) |
| 2 | [haidrrrry/claude-remotion-skill](https://github.com/haidrrrry/claude-remotion-skill) | skill MIT; **Remotion framework NOT free for companies** | ⚠️ Knowledge only — license-gated, NOT wired to product |
| 3 | [alirezarezvani/claude-code-skill-factory → hook-factory](https://github.com/alirezarezvani/claude-code-skill-factory) | MIT | ✅ Dev-workflow tooling (not a product feature) |

---

## Installed skills

### 1. `reels-scripting` — reference Reel → new script (FREE rebuild)
- **What it does:** takes a Reel/Short/TikTok URL, studies its structure with the Gemini gateway, and writes a NEW 30–45s script on our topic in Egyptian colloquial voice, with a ≥95/100 QA gate. Hands off to the free video pipeline.
- **What we changed from the original:** replaced **Apify → yt-dlp** (free), **ElevenLabs/HeyGen → edge-tts + auto-montage/timeline** (free), British English → **Egyptian colloquial**. Uses the project provider gateway (no new key).
- **SaaS module:** Reels/Shorts scripting engine → auto-montage → editable timeline.

### 2. `hook-generator` — 6 hooks per topic
- **What it does:** one topic → 6 scroll-stopping opening lines, each a different psychological angle (negative flip, curiosity gap, contrarian, specific result, relatable pain, open loop), Egyptian voice.
- **SaaS module:** Social Post copy engine; feeds `reels-scripting` and `post-formatter`.

### 3. `post-formatter` — copywriting frameworks
- **What it does:** raw topic → finished platform-formatted post using PAS / AIDA / BAB / STAR / SLAY, one CTA, Egyptian voice.
- **SaaS module:** Social Post generation (LinkedIn / Instagram / X / Facebook).

### 4. `content-matrix` — 32+ ideas from pillars × formats
- **What it does:** builds a pillars×formats grid → 32+ concrete post ideas + a "start-here 5" ranking; sequences into a calendar.
- **SaaS module:** Content Calendar / Ideation.

### 5. `remotion-motion-graphics` — ⚠️ license-gated
- **What it does:** knowledge for authoring pro motion graphics with Remotion (10 design rules: easing, staggered multi-property entrances, exits, 5-layer stack, Ken Burns, idle motion, fps-derived timing, central theme, frame-verified renders).
- **⚠️ Why gated:** Remotion requires a **paid Company License** for commercial use — conflicts with the free/open-source constraint. **Not added to product deps or the render path.**
- **✅ DECISION (2026-07-29):** founder chose the **free ffmpeg port** — port the 10 *principles* into the existing free `motion.py` + ffmpeg pipeline (zoompan Ken Burns, expression easing, `enable=between()` stagger, noise grain, opacity+translate+scale entrances, fast exits, idle sin-wave). Zero license cost. Remotion stays knowledge-only.
- **SaaS module:** Motion Graphics — currently served by the free `motion.py`/ffmpeg layer.

### 6. `hook-factory` — dev-workflow automation (NOT a product feature)
- **What it does:** generates Claude Code hooks for `.claude/settings.json` to enforce this repo's rules automatically — auto-eslint after `.tsx` edits (Next 16 build skips lint), warn on Bash-built frontend, block secret commits.
- **Scope:** developer tooling for this codebase only. Configure via the `update-config` skill.

---

## Not installed (and why)
From social-media-skills, these were skipped for now — either paid-model-specific or lower priority: `analytics-dashboard`, `youtube-thumbnail`, `gemini-carousel`, `gemini-infographic`, `pinned-comment`, `quote-post`, `graphic-designer`, `profile-optimizer`, `newsletter-voice`. Easy to add later on request. The core content engine (`voice-builder`/`about-me` templates) is referenced by `reels-scripting` and can be split into its own skill when needed.

## Cost/licensing summary
- ✅ Free & installed: reels-scripting (rebuilt), hook-generator, post-formatter, content-matrix, hook-factory.
- ⚠️ Paid, gated, NOT shipped: Remotion (company license). Awaiting decision.
- ❌ Rejected paid deps in the originals: Apify, ElevenLabs, HeyGen (replaced with free equivalents).
