---
name: reels-scripting
description: Turn a reference Reel/Short/TikTok (URL) into a NEW custom script matched to the founder's Egyptian-colloquial voice and a given topic. Triggers on "اكتب سكريبت ريل", "حوّل الفيديو ده لريل", "script a reel", or any Instagram/TikTok/YouTube-Shorts URL. FREE stack only — yt-dlp to fetch, Gemini gateway to analyze, edge-tts + the project's auto-montage/timeline to produce. NEVER Apify/ElevenLabs/HeyGen.
---

# Reels Scripting (free stack, Egyptian voice)

Adapted from charlie947/social-media-skills (MIT). The original depends on **Apify + ElevenLabs + HeyGen** (all paid) and British English. This version is rebuilt on the project's **free** stack and **Egyptian colloquial** voice — see [free-models-constraint], [egyptian-voice-preference].

## Why this skill
A great Reel is a *structure* (hook → point → point → CTA) more than words. We study a proven reference, extract its skeleton, then refill it with OUR topic in OUR voice. This feeds the SaaS "Reels/Shorts" content module and can hand off directly to the auto-montage/timeline video pipeline.

## Pipeline (7 steps)

1. **Get the reference** — accept a Reel/Short/TikTok URL from the user.
2. **Get the topic** — ask for the newsletter/product angle to script about. Read `content/voice.md` and `content/about-me.md` if present (create from the templates below on first run).
3. **Fetch the video (FREE)** — `yt-dlp` instead of Apify:
   ```bash
   yt-dlp -f "mp4/best" -o "scratch/ref.%(ext)s" "<URL>" --write-info-json --write-auto-subs --sub-lang ar,en
   ```
   If yt-dlp fails, STOP — never fabricate an analysis. Report the failure.
4. **Analyze with Gemini (via the project gateway)** — transcript, hook technique, pacing, structure, why it worked. Use the app's existing provider gateway (Gemini now, Ollama-ready) — do NOT hardcode a new key. Aligns with [phase0-decisions].
5. **Write the script** — apply the reference's skeleton to our topic in the founder's Egyptian voice.
6. **QA gate** — score against the ruleset below; iterate until ≥ 95/100. No delivery under 95.
7. **Offer production** — hand the script to the FREE pipeline: edge-tts Egyptian voiceover → auto-montage (silence-cut + captions + b-roll + music) → editable timeline for manual polish. NEVER ElevenLabs/HeyGen.

## Writing rules (Egyptian adaptation)
- **Hook (first 3s):** never open with "أنا". Use a pattern-interrupt: a bold claim, a negative flip ("بطّل تعمل ...")، or a curiosity gap. This is 80% of the view-through.
- **Body:** Egyptian colloquial, NEVER formal MSA. Short sentences. Talk to "إنت". Max two key points. No filler.
- **CTA:** one action, concrete — "اكتب [كلمة] وهبعتلك [حاجة محددة]". A single capitalized/emphasized trigger word (سكريبت / برومبت / لينك).
- **Length:** 30–45 seconds. Caption mirrors the script.

## Script template
```
# ريل: [العنوان]
## تحليل المرجع
[الرابط، عدد المشاهدات، التكنيك اللي خلاه يشتغل]
## المدة المستهدفة
30–45 ثانية
## الهوك (0–3s) / نقطة 1 / نقطة 2 / CTA
[الكلام بالظبط + التوقيتات]
## الكابشن
[نسخة مطابقة للسكريبت بصيغة انستجرام]
## كلمة الترجر
[كلمة واحدة]
## ملاحظات بصرية
[الكاتات، B-roll، الأوفرلايز — تتوصّل للـauto-montage]
```

## Non-negotiable gates
- No delivery below **95/100** QA.
- Voice match via `content/voice.md` + `content/about-me.md` is mandatory.
- yt-dlp fetch failure stops the process — no fabricated analysis.
- Every deliverable includes the exact caption + trigger word.
- 100% Egyptian colloquial — never MSA. See [egyptian-voice-preference].

## First-run templates (create if missing)
`content/voice.md` — tone, do/don't words, signature phrases, taboo phrases.
`content/about-me.md` — who the founder is, the product, the audience, the promise.
