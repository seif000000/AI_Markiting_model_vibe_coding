# 📋 AI Marketing OS — Progress, Plan & Tracker

> Living document. This is the single place to follow **what's done, what's next, and how everything fits**.
> Last updated: **2026-07-04**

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

- [ ] **Rotate API keys** — the old Gemini + ElevenLabs keys are in git history. Regenerate them and put the new ones only in `backend/.env` (git-ignored). Do this before pushing to GitHub.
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
