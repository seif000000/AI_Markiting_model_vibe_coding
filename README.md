# 🧠 AI Marketing OS

A modular, agent-driven **AI Marketing Operating System** — website analysis, SEO,
content, and AI video generation in one platform. Built free-first on open models,
provider-pluggable, engineered to scale into a multi-tenant SaaS.

> **Status:** foundation + 8 backend modules + a dark Next.js dashboard, all working.
> Add one API key and the AI features come alive.

---

## ⚡ Quick start (Windows / PowerShell)

```powershell
# 1. Install everything (backend + frontend deps, creates .env files)
.\scripts\setup.ps1

# 2. Add your Gemini key (free) in  backend\.env
#    Get one at https://aistudio.google.com/apikey
#    GEMINI_API_KEY=your_key_here

# 3. Run both servers (opens two windows)
.\scripts\dev.ps1
```

Then open **http://localhost:3000** — register, create a project, and go.
Backend API docs: **http://localhost:8000/docs**

> Prefer manual? See [Running manually](#running-manually) below.

---

## 🔑 The only thing you add: keys

Everything is wired. The **one place** you add keys is **`backend/.env`**:

| Key | Needed for | Where to get it |
|-----|-----------|-----------------|
| `GEMINI_API_KEY` | **All AI features** (content, SEO, video scripts) | https://aistudio.google.com/apikey — free tier |
| `ELEVENLABS_API_KEY` | *Optional* premium TTS voices | https://elevenlabs.io (free edge-tts works without it) |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | *Future* — adapters reserved | — |

No key at all? Run a **fully local, free** brain instead: install
[Ollama](https://ollama.com), `ollama pull qwen2.5:7b`, and set
`DEFAULT_LLM_PROVIDER=ollama` in `.env`.

Check what's connected any time: `GET /api/v1/providers/health` (also shown in the sidebar).

---

## ✅ What works today

| Module | What it does |
|--------|--------------|
| **Auth & workspaces** | JWT + RBAC, multi-tenant from day one |
| **Website Analyzer** | Crawl → score SEO / performance / accessibility / best-practices → prioritized issues + broken links → export **PDF-ready HTML / Markdown / JSON** |
| **SEO** | Keyword clusters by intent, content gaps, meta, FAQ, JSON-LD schema, internal-link suggestions |
| **Content** | Articles, landing pages, emails, ads, social posts — multi-tone incl. **Egyptian Arabic** |
| **Video Studio** | Script → AI voiceover → auto-captions → renders **Reels / TikTok / Square / YouTube** variants *(needs media deps — see below)* |
| **Dashboard** | Dark, responsive Next.js UI driving all of the above |

**Honest scope:** search *volumes/difficulty* need a paid keyword API (not wired);
website *performance* is a heuristic, not full Lighthouse; advanced video editing
(face tracking, background removal, avatars) is structured but not implemented.
Nothing is faked — see the architecture blueprint for the full capability matrix.

---

## 🎬 Enable the Video Studio (optional, heavier)

Video rendering needs extra ML deps (Whisper pulls PyTorch). **Python 3.10+ recommended.**

```powershell
cd backend
pip install -r requirements-media.txt
```

Without these, everything else still runs — the Video tab just reports the missing deps.

---

## 🏗️ Architecture

Clean / Hexagonal, modular monolith. Dependencies point inward; business logic never
imports the web framework, SQL, or a vendor SDK.

```
backend/app/
├── core/            config · async DB · security (JWT+RBAC) · errors
├── domain/ports/    stable interfaces (LLMProvider, WebFetcher, ...)
├── providers/       adapters: llm (gemini/ollama) · web · speech · video
├── infrastructure/  SQLAlchemy models + repositories
└── modules/         auth · projects · website_analyzer · seo · content · video · exports
frontend/src/        Next.js 16 · React 19 · Tailwind v4 · dark dashboard
```

- **AI Provider Gateway** — every AI call routes through one gateway with automatic
  fallback. Gemini (REST, free tier) + Ollama (local) today; drop in OpenAI/Claude later
  with just a key, zero business-logic changes.
- **SQLite → PostgreSQL** by changing one env var (`DATABASE_URL`). Alembic migrations included.

Full design doc: the **Architecture Blueprint** artifact (layers, ERD, agents, roadmap).

---

## Running manually

```powershell
# Backend
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload            # http://localhost:8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev                              # http://localhost:3000
```

---

## 🔒 Security note

Rotate any API keys that were ever committed to git history. Keys live in
`backend/.env`, which is git-ignored. Never commit real keys.

---

## 🗺️ Roadmap (next)

Social publishing & scheduling · Competitor & GEO agents · Analytics dashboard ·
Workflow engine (the weekly "analyze → create → schedule → report" automation) ·
PostgreSQL + object storage for production.
