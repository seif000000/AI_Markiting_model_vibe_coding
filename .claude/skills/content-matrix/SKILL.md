---
name: content-matrix
description: Generate a full content calendar of 32+ post ideas by pairing the brand's content pillars with post formats (a pillars × formats grid). Triggers on "خطة محتوى", "افكار بوستات لشهر", "content calendar", "content matrix". Free — pure methodology via the Gemini gateway.
---

# Content Matrix (pillars × formats → 32+ ideas)

Adapted from charlie947/social-media-skills (MIT). Pure methodology. Powers the SaaS "Content Calendar / Ideation" module.

## Why
Founders run out of ideas, not effort. A matrix guarantees breadth: every pillar gets covered in every format, so a month of content falls out of one grid instead of daily blank-page panic.

## Process
1. **Get / infer the pillars** (4–5 themes the brand owns) — e.g. تعليمي، خلف الكواليس، قصص عملاء، آراء جريئة، عروض. Read `content/about-me.md` if present.
2. **Formats** (default 8): كيف-تعمل، خطأ شائع، before/after، ثريد/كاروسيل، قصة عميل، سؤال للجمهور، رأي مثير للجدل، لقطة سريعة (Reel).
3. **Build the grid**: pillars (rows) × formats (columns) → one concrete post idea per cell. 4 pillars × 8 formats = 32 ideas.
4. For each idea give: a working title/hook + the target platform + the format. Flag the 5 highest-leverage cells to start with.

## Rules
- Egyptian colloquial titles — see [egyptian-voice-preference].
- Every cell must be a *specific* idea, never a generic label.
- Ideas should be executable by [post-formatter] / [reels-scripting] / [hook-generator] directly.

## Output
A markdown table (pillar × format) filled with post ideas, followed by a ranked "start-here 5" list. Optionally sequence them into a weekly calendar.
