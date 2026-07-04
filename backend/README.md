# AI Marketing OS — Backend

Modular, agent-driven marketing OS built on **Clean / Hexagonal architecture**.
Free-first AI (Ollama / Gemini free-tier) behind a provider gateway, SQLite today
→ PostgreSQL later with no code change.

## Architecture at a glance

```
app/
├── core/            # config, async DB, security (JWT+RBAC), logging, errors
├── domain/ports/    # stable interfaces (LLMProvider, ...) — the pure core
├── providers/       # infra adapters implementing ports (llm: gemini, ollama)
│   └── llm/gateway  # THE keystone: routes every AI call, handles fallback
├── infrastructure/  # ORM models + repositories (SQLAlchemy)
├── modules/         # vertical slices: auth · projects · content · system
└── main.py          # app factory
```

Dependencies point inward: `modules → domain ← providers`. Business logic never
imports FastAPI, SQLAlchemy, or a vendor SDK.

## Run it (Windows / PowerShell)

```powershell
cd backend
pip install -r requirements.txt

# configure
Copy-Item .env.example .env   # then edit .env (set SECRET_KEY, optionally GEMINI_API_KEY)

# start the API
uvicorn app.main:app --reload
```

Open **http://localhost:8000/docs** for interactive Swagger. Use `POST /api/v1/auth/register`,
then click **Authorize** and log in via `/api/v1/auth/token`.

## AI providers

| Provider | Cost | Setup |
|----------|------|-------|
| **Gemini** (default) | free tier | put `GEMINI_API_KEY` in `.env` |
| **Ollama** (ready)   | free/local | install Ollama, `ollama pull qwen2.5:7b`, set `DEFAULT_LLM_PROVIDER=ollama` |

Check what's reachable: `GET /api/v1/providers/health`.

## Migrations

Dev uses `DB_AUTO_CREATE=true` (tables created on startup). For real migrations:

```powershell
alembic revision --autogenerate -m "init"
alembic upgrade head
```

## Roadmap

Phase 0 (this) = foundation. Next: **Phase 1 — Website Analyzer** (crawl → full
report → export). See the architecture blueprint artifact for the full plan.
```
