# 📋 AI Marketing OS — Progress, Plan & Tracker

> Living document. This is the single place to follow **what's done, what's next, and how everything fits**.
> Last updated: **2026-08-18**

---

## 1. The vision (one line)

Build a complete **AI Marketing Operating System** — you enter a business (URL + details),
and specialized AI agents handle website analysis, SEO, content, social, and video.
Free-first (open models), provider-pluggable, built to become a real SaaS.

**Strategy:** finish this tool first → then use it to market the real platform later.

---

## 2. Status at a glance

| Area | Status |
|------|--------|
| Architecture & foundation | ✅ Done |
| Backend modules | ✅ 10 modules live (auth, projects, analyzer, exports, seo, content, social, competitor, video, system) |
| Frontend dashboard | ✅ Dark UI, 6 working module tabs |
| End-to-end verified | ✅ Real HTTP: register → project → analyze → SEO → content → social → competitor |
| Turnkey (just add key) | ✅ Gemini works via REST; one key in `backend/.env` |
| Not started yet | ⏳ Social auto-posting, GEO agent, Analytics dashboard, Workflow automation |

**Backend API surface:** 38 routes. **Frontend:** builds clean (Next.js 16).

---

## 3. What's DONE (and verified) ✅

### Foundation (Phase 0)
- Clean / Hexagonal architecture, modular monolith. Dependencies point inward.
- **AI Provider Gateway** — every AI call routes through one gateway with auto-fallback.
  Adapters: **NVIDIA NIM** (default — free Llama 3.3 70B etc.) + **Gemini** (REST/httpx, free tier, fallback)
  + **Ollama** (local). Paid providers = drop-in later.
- Async **SQLAlchemy 2.0** + **Alembic**. `SQLite → PostgreSQL` by changing one env var.
- **JWT auth + RBAC** (4 roles), **multi-tenant** (`workspace_id` on every row).
- Config, DI, structured logging & errors.

### Modules (each: router → service → repository, behind auth + tenant isolation)
| Module | What it does | AI? | Verified |
|--------|--------------|-----|----------|
| **auth** | register/login/refresh, workspaces, RBAC | — | ✅ |
| **projects** | business profile CRUD (the one input) | — | ✅ |
| **website_analyzer** | crawl → score SEO/perf/a11y/best-practices → issues + broken links | — | ✅ crawled real site |
| **exports** | report → HTML / Markdown / JSON | — | ✅ |
| **seo** | keyword clusters, gaps, meta, FAQ (LLM) + JSON-LD schema & internal links (deterministic) | ✅ | ✅ |
| **content** | articles, landing, email, ads, social copy — multi-tone incl. Egyptian Arabic | ✅ | ✅ live |
| **social** | platform-native posts (hook, caption, hashtags, CTA, image prompt) | ✅ | ✅ live |
| **competitor** | fetches competitor homepages (real signals) → gaps & opportunities | ✅ | ✅ live |
| **video** | (a) script → AI voiceover → Whisper captions → changing b-roll → multi-format render; (b) **upload a real clip → auto-transcribe → burn captions + effects, keeping its own audio** | ✅ | ✅ **live, full HTTP flow** |
| **system** | health + provider status | — | ✅ |

### Frontend (Next.js 16 + React 19 + Tailwind v4, dark)
- Login/register, dashboard (projects + create modal).
- **Project workspace with 6 tabs:** Website Analysis · SEO · Content · Social · Video Studio · Competitors.
  - **Video Studio** has two modes: *From script* (generate) and *Caption my video* (upload + auto-caption + effects).
- Typed API client, JWT auth, live provider-health in the sidebar.

### Tooling
- `scripts/setup.ps1`, `scripts/dev.ps1`, `scripts/start-*.ps1`
- Split requirements (core vs heavy media), Dockerfile, docker-compose.
- READMEs, `.env.example` documenting every key, proper `.gitignore`.

---

## 4. Honest limits (no faked features)

| Feature | Reality |
|---------|---------|
| Keyword search **volume / difficulty** | Needs a paid API (Ahrefs/SEMrush). We give keyword *ideas by intent*. |
| Website **performance** score | Heuristic (response time + payload), **not** full Lighthouse/Core-Web-Vitals. |
| Competitor **traffic / backlinks** | We read public homepages, not paid traffic data. |
| **Video** advanced editing (face/object tracking, bg removal, avatars, lip-sync) | Structured but **not implemented** — needs GPU models / paid APIs. |
| **Social auto-posting** | Drafts + scheduling model exist; real publishing needs each platform's official API + app credentials (your setup). |

---

## 5. What's NEXT (roadmap) ⏳

Ordered by recommended priority:

1. **Analytics / overview dashboard** — real counts + KPIs across modules. *(no external keys)*
2. **GEO agent** — optimize for AI answer engines (ChatGPT/Gemini/Perplexity): entities, citations, brand mentions. *(LLM only)*
3. **Image generation** — Stable Diffusion adapter for the social image prompts. *(local GPU or free API)*
4. **Social scheduling & calendar** — queue, drafts, approvals (UI + backend). *(no external keys yet)*
5. **Social auto-posting** — official APIs: Meta (FB/IG), LinkedIn, YouTube, TikTok, X. *(needs your app credentials)*
6. **Workflow engine** — the weekly automation: analyze → create → schedule → report, with human-approval gates.
7. **Advanced video AI** — silence/filler cut on uploaded footage, tracking, b-roll. *(heavier ML)*
8. **Production hardening** — PostgreSQL, object storage (S3), rate limiting, observability.

Full design: the **Architecture Blueprint** artifact (layers, ERD, agents, capability matrix).

---

## 6. How to run it

```powershell
# one-time
.\scripts\setup.ps1
# add GEMINI_API_KEY in backend\.env  (free: https://aistudio.google.com/apikey)
# run both servers
.\scripts\dev.ps1
```
→ Dashboard: **http://localhost:3000** · API docs: **http://localhost:8000/docs**

**Video Studio** (optional, heavy): `cd backend; pip install -r requirements-media.txt` (Python 3.10+).

---

## 7. ⚠️ Action items for YOU

- [ ] 🔴 **Rotate API keys — this already bit us (2026-08-18).** The leak was not theoretical:
  Google **suspended** the Gemini key (`CONSUMER_SUSPENDED`) and the NVIDIA key now returns
  403 too, which silently produced **zero reels** from every upload. Generate a new Gemini key
  at https://aistudio.google.com/apikey and put it **only** in `backend/.env` (git-ignored).
  ElevenLabs still needs rotating as well. The local Ollama brain (`docs/LOCAL_LLM_OLLAMA.md`)
  now covers the outage, but the cloud fallback stays dead until this is done.
- [ ] 🟡 **Free more space on `C:`** — was at **0 bytes free** of 166 GB, which made `winget`
  stall at 0 bytes and `pip` die mid-download while looking like a network fault. **3.1 GB was
  recovered by MOVING** the npm + pip caches to `runtime/caches/` on `D:` (nothing deleted, and
  both tools now write there). `C:` is at ~6.7 GB — enough to work, still tight. The big one is
  **Docker at 24.8 GB**; that is your call, not something to clear without you.
- [ ] (Optional) Install media deps to enable the Video Studio render.
- [ ] (Later) Create developer apps on Meta/LinkedIn/etc. when you want real auto-posting.

---

## 8. Key technical decisions (the "why")

- **Provider Gateway** → swap free ↔ paid AI with zero business-logic changes.
- **Modular monolith** → fast to build now, split heavy parts (video worker) into services later.
- **Multi-tenant from day one** → the internal tool and the future SaaS are the same codebase.
- **Gemini via REST (not the SDK)** → avoids native/DLL dependency issues; lighter.
- **Deterministic where it matters** (schema markup, internal links) → exact, never hallucinated.

---

## 9. Change log

- **2026-07-04** — Phase 0 foundation; Website Analyzer + Exports; SEO; Video; Frontend dashboard (4 tabs);
  housekeeping (secrets untracked, prototype removed); **turnkey** Gemini REST adapter; **Social + Competitor**
  modules + UI tabs (6 tabs total). First clean git commit.
- **2026-07-06** — Added **NVIDIA NIM** LLM adapter (OpenAI-compatible REST/httpx; free Llama 3.3 70B / Qwen /
  DeepSeek). Now the **default** provider for all writing + video work; Gemini is the automatic fallback (nothing
  thrown away), Ollama still wired. Verified live: gateway fallback proven end-to-end.
- **2026-07-08** — **Video Studio now fully working & FREE/local** (Python 3.10 `.venv310` has all media deps —
  the old "Py 3.9 blocks video" problem is gone). Verified a real render end-to-end (edge-tts → Whisper → MoviePy).
  **New feature: upload a real video (e.g. a teacher's clip) → auto-caption + effects.** New `POST /video/upload`
  (multipart), `VideoService.submit_upload` + `_execute_caption_upload` (extract audio → Whisper → burn captions),
  `composer.caption_video()` / `extract_audio()` (keeps the original audio, optional "zoom" effect), and a
  **Video tab mode switch** (From script | Caption my video) in the frontend. Verified via the **full HTTP flow**
  (register → project → upload → poll → served output). No paid APIs used.
  Note: **fal.ai key received but the account has no balance** (403 "Exhausted balance") — not wired; the free local
  pipeline covers both use cases, so fal.ai is optional/deferred until funded.
- **2026-07-12** — **Caption accuracy upgrade: `faster-whisper large-v3`** replaces the old `tiny` model. Rewrote
  `whisper_asr.py` to prefer faster-whisper (CTranslate2, int8 on CPU — far better Arabic/Egyptian accuracy),
  openai-whisper kept as fallback. Model weights download **inside the project** (`backend/models/whisper/`, gitignored)
  via `download_root` so the app is portable across machines. New env: `WHISPER_MODEL=large-v3`, `WHISPER_DEVICE`,
  `WHISPER_COMPUTE`, `WHISPER_DOWNLOAD_ROOT`. Evaluated Opus.pro / Runway Gen-4 / Kling (all closed paid clouds, wrong
  use-case) and Qwen3-VL-8B (useful for smart auto-editing but needs a GPU — deferred to Phase-2). Full steps recorded
  in `docs/VIDEO_CAPTIONS_UPGRADE.md`.
- **2026-08-18** — **Reels shipped silent — root-caused and fixed** (branch `feat/video-understanding-reels`).
  Reported as "مش شغاله خالص و مش بروفيشنال و مفيش اي ساوند ايفيكت". Investigated with
  `superpowers:systematic-debugging` (evidence before fixes) and it turned out to be **three
  stacked faults**, which is why it read as "nothing works":
  **(1) Both LLM providers dead** — Gemini `403 CONSUMER_SUSPENDED` (the leaked key, finally
  suspended by Google) and NVIDIA `403 Authorization failed`. Reel planning is an LLM step, so
  the pipeline logged `0 reel plan(s) proposed, 0 compiled` and only the deterministic full
  montage survived. Fixed by standing up a **local Ollama brain** (below); the cloud fallback
  still needs a new key from the founder.
  **(2) The real code bug** — `plan_compiler.compile_plan` had **`sfx=[]` hardcoded**, so every
  auto-generated reel was a bare cut + captions + a few chips, while the full montage beside it
  ran the entire rule-based engine (`_plan_full_montage`). The compiler was written for the
  human-in-the-loop AI Director, where an empty SFX track is a fine starting point; Task 10
  reused it to mass-produce reels with **no human in the loop** and the assumption was never
  re-checked. `compile_plan` now takes an **optional `montage` cue set** and merges SFX,
  stickers, emotion emoji, motion FX and the music bed — with the plan's own `caption_style` /
  `music_mood` outranking the engine's defaults, and graphics **additive** so the Director's
  chips are never lost. Omitting `montage` reproduces the old behaviour exactly, so the
  approve-plan path is untouched (guarded by its own test). Measured on a 30 s reel from a 90 s
  source: **0 → 20 SFX + 13 graphics (1.10 cues/sec, denser than the 0.43 of the long cut)**.
  **108 tests pass**, and the new regression test was **confirmed to fail without the fix**;
  the chain was traced to `composer.mix_sfx` and the clips verified on disk, so the sound is
  genuinely audible and not just JSON.
  **(3) Vision layer silently off** — `No module named 'transformers'`, so Florence-2 never
  loads and reels are planned with no idea what is on screen. **Still open** — the install died
  on fault 4.
  **Also: `C:` is 100% full (0 B of 166 GB)** — which is what actually made `winget` stall at
  0 bytes and `pip` fail with `IncompleteRead`, both of which looked like network faults. A
  throughput probe proved the link was fine. Nothing of the user's was deleted.
  **Local AI brain (Ollama), fully inside the project:** portable zip (no installer — installers
  default to the full `C:`) extracted to `runtime/ollama/`, weights pinned to
  `backend/models/ollama/` and HuggingFace to `backend/models/hf/` via persisted env vars, both
  git-ignored. Ollama's own CUDA build **detects the RTX 3070** (8.0 GiB VRAM, 6.9 free), so
  `qwen2.5:7b` plans on the GPU — no key, no quota, works offline. Gateway support already
  existed, so this is config only. Learned along the way: GitHub throttles **per connection**
  (~170 KB/s), so large downloads now go through `runtime/ollama/pget.sh` — 8 parallel byte
  ranges, **6.6–8.7 MB/s, ~40x faster** (2.4 h → 3 min); and `curl -C -` cannot be combined
  with `-r`.
  **(5) Found only by the end-to-end run — every multi-clip render was already broken.**
  `_prepare_source` writes the cut to an atomic-write temp name `cut_<key>.mp4.part`, and ffmpeg
  infers its output format from the extension — `.part` is not a format, so the concat died with
  "Error initializing the muxer: Invalid argument", failing **every reel and every montage with
  silence gaps cut**. Pre-existing and unrelated to fault 2; it stayed invisible because the dead
  LLM meant nothing ever reached the renderer, and because `_ffmpeg_cut_concat` swallowed ffmpeg's
  stderr. Fixed with an explicit `-f mp4`, and the stderr is now logged on failure. Proven by
  running the identical command twice, changing only the output name (`.mp4` → rc=0,
  `.mp4.part` → muxer error). **109 tests pass.**
  **✅ PROVEN END-TO-END.** Re-ran the exact source that produced zero reels on 2026-08-17,
  same stored understanding, now on the local model: **2 reel plans** (`بيزنس تراك أكيد؟` 18.1 s
  / 6 SFX, `الكورس من طنطا` 20.2 s / 9 SFX), then a full render of reel 1 → `status=completed`,
  finished MP4. Every stage left its file (captions → `_ov` → `_sfx` → `_music`), and the audio
  MD5 **changes** across the SFX pass (`18a54f26…` → `419c9eac…`) — the sound is genuinely mixed
  into the track, not just present in the JSON.
  **Known limit:** `qwen2.5:7b` plans well but its free-form Egyptian colloquial is weak (it
  code-switched to English on a casual prompt). Structured planning is safe; user-facing copy
  should wait for Gemini or a larger local model — see `docs/LOCAL_LLM_OLLAMA.md`.
  Docs: `docs/VIDEO_REELS_MONTAGE_FIX.md` (full investigation), `docs/LOCAL_LLM_OLLAMA.md`
  (setup + portability rules), `docs/VIDEO_SOUND_EFFECTS.md` (new auto-SFX section).
- **2026-08-18 (later the same day)** — **Closed the remaining faults from the reels investigation.**
  **Vision layer (fault 3) was broken by the requirements file itself:** `requirements-media.txt`
  pinned no version, so `transformers 5.15` installed and Florence-2 — whose remote code targets
  the 4.x API — died with `'Florence2LanguageConfig' object has no attribute
  'forced_bos_token_id'`. The vision factory **swallows that and returns `None`**, so the AI had
  been planning videos half-blind while logging a single INFO line. Pinned `transformers<5`
  **with the reason written into the requirements file**, so a future `pip install -U` can't
  silently re-break it. Florence now captions real frames.
  **GPU (fault 5) — my earlier diagnosis was wrong and is corrected.** Whisper never used
  `torch`; it runs on ctranslate2 and was already on the GPU (`large-v3`, cuda/float16,
  **1.70x realtime**). CPU-only `torch` cost the **vision captioner** instead: 22.2 s/frame.
  Note `--index-url .../cu124` silently resolves back to `+cpu` (no cu124 wheel for torch 2.13);
  the driver is 12.6, so **cu126** is correct. With `torch==2.13.0+cu126`: **6.0 s/frame, 3.7x
  faster.**
  **Model switched on evidence, not preference:** ran identical prompts through both local
  models. `qwen2.5:7b` **code-switched into Chinese mid-hook**; `aya-expanse:8b` (Cohere's
  multilingual, real Arabic training) wrote clean Egyptian *and* planned **3 reels in 19 s vs 2**.
  `OLLAMA_MODEL=aya-expanse:8b`; both stay on disk.
  **Closed a gap this work created:** making Ollama the primary while Gemini is suspended meant
  a reboot would reproduce the original outage, since Ollama was only running by hand.
  `scripts/serve.ps1` now starts it as a first-class step — pins the model paths inside the
  project, skips if already up, waits for readiness, pulls the configured model on first run.
  **Disk: 3.1 GB freed without deleting anything** — npm/pip caches *moved* to
  `runtime/caches/` on `D:` and both tools reconfigured. `C:` 0 B → ~6.7 GB.
  **Verified end-to-end:** `ollama/aya-expanse:8b` → 3 reels planned in 19.4 s → reel compiled
  with 5 SFX → rendered `completed` in 62 s. **109 tests pass.**
