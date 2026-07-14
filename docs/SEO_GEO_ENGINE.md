# Continuous SEO/GEO Engine (Autopilot)

_Added 2026-07-14 — Track 4 of the R&D roadmap._

The old SEO features were **one-shot**: click a button, get one output, done. This turns
SEO into a **continuous agent** — "شغل مستمر بالـ tokens" — that keeps working on a
schedule. Every cycle it:

1. **Crawls** the site and runs a full technical **audit** (reusing the Website Analyzer).
2. **Tracks keyword optimization** over time — on-page coverage per target keyword.
3. **Drafts content refreshes** for the weakest pages (LLM).
4. Plans **internal links** (deterministic).
5. **Measures GEO** — asks an AI answer engine buyer-intent questions and checks whether
   your brand is mentioned.
6. Computes **deltas vs the last cycle** so you see "are we improving?".

Human-in-the-loop: it *produces* a report each cycle; you act on the tasks. Nothing is
published or changed on your site automatically.

---

## Where it lives

**Backend** — a new module `backend/app/modules/seo_engine/`:

| File | Role |
|---|---|
| `service.py` | `SeoEngineService` — config CRUD + the `run_cycle` static job (own session, `_progress` commits, best-effort stages) |
| `ranks.py` | Free, honest keyword **optimization** scoring (see note below) |
| `geo.py` | GEO presence measurement via the LLM gateway |
| `prompts.py` | Pure prompt builders (content refresh, GEO question generation) |
| `scheduler.py` | In-process asyncio loop that runs due autopilots |
| `router.py` | REST endpoints |
| `schemas.py` | Pydantic I/O |

**Models** — `backend/app/infrastructure/models/seo_engine.py`:
- `SeoEngineConfig` — one per project (the schedule + what to track).
- `SeoEngineRun` — one per cycle (status/progress + the full `report` JSON).

**Frontend** — `frontend/src/components/seo-engine-tab.tsx`, wired as the **Autopilot** tab
on the project page. On/off toggle, settings, live progress, scorecards, keyword bars,
content tasks, GEO answers, and a progress-over-time strip.

---

## How the schedule works

There is **no Celery/Redis**. For a single-server deployment, an `asyncio` loop started in
the app **lifespan** (`main.py`) is the simplest thing that works:

- Every `SEO_ENGINE_TICK_SECONDS` (default 60) it asks the DB for autopilots whose
  `next_run_at` is due and `enabled`, and runs their cycles **sequentially** (crawls are
  heavy — no thundering herd).
- Each due config is **claimed** (its `next_run_at` bumped a full interval) *before* running,
  so a long cycle or a crash can't cause a re-fire storm.
- Because the loop lives in the process, it dies on restart — so on startup we
  `reset_orphaned_seo_engine_runs()` (flip stuck `running` → `failed`, free the config),
  exactly like the video-job reset.

You also get a **"Run now"** button (a normal `BackgroundTasks` job) for on-demand cycles.

Turn the whole loop off with `SEO_ENGINE_SCHEDULER=false` (manual runs still work).

---

## Keyword tracking — the honest version

**Real Google positions need a paid SERP API** (or scraping Google, which is against ToS and
gets blocked). Neither is free, so — consistent with the rest of this codebase's honesty
notes — the default tracker measures what we *can* measure for free and what genuinely
predicts ranking: **on-page optimization coverage** (0–100) for each keyword, from the
crawl (keyword in title / meta / an H1 present / content depth / structured data). It climbs
as you apply the fixes — a real, improving signal, clearly labeled as an *optimization
score*, **not** a Google position.

A live SERP position drops in later behind the same interface (set `SERPAPI_KEY`), with no
change to the UI.

## GEO — measuring presence in AI answers

For each buyer-intent question we make the LLM behave like a consumer AI **answer engine**
(ChatGPT/Perplexity-style, naming real brands) and check whether **your brand name or
domain** appears in the answer — plus which **competitors** surfaced. `geo_score` = % of
answered questions that mention you. If you don't supply questions, the engine
auto-generates 6 from the business context on the first cycle and reuses them.

Free-first: the default engine is the app's own **LLM gateway** (Gemini now). Because the
gateway is provider-pluggable, pointing GEO at a real consumer engine later (Perplexity /
OpenAI with browsing) is a config change, not a rewrite. `geo_score` is **null** (not 0)
when nothing could be answered — "couldn't measure" ≠ "measured 0% presence".

> **Note:** GEO and content-refresh both need a working LLM key. If the gateway is down
> (e.g. a suspended key), the cycle still **completes** with the crawl + keyword sections
> filled and those sections empty — best-effort, never a hard failure.

---

## API

All under `/api/v1/projects/{project_id}/seo-engine`, EDITOR for writes:

| Method | Path | Purpose |
|---|---|---|
| GET | `/config` | Get (or lazily create) the autopilot config |
| PUT | `/config` | Enable/pause + tune interval, keywords, GEO questions, target |
| POST | `/run` | Kick off one cycle now (202; poll the run) |
| GET | `/runs` | List recent cycles (summary) |
| GET | `/runs/{run_id}` | One cycle with the full `report` |
| GET | `/trends` | Score / GEO / per-keyword series across cycles |

---

## Config (`.env`)

```
SEO_ENGINE_SCHEDULER=true     # false = disable the recurring loop (manual runs still work)
SEO_ENGINE_TICK_SECONDS=60    # how often the scheduler checks for due cycles
# PERPLEXITY_API_KEY=         # reserved — real AI-engine GEO measurement later
# SERPAPI_KEY=                # reserved — real Google rank tracking later
```

## Roadmap (next for the engine)

- Real SERP rank tracking behind `SERPAPI_KEY` (paid, optional).
- Real consumer-engine GEO (Perplexity/OpenAI) behind the same adapter.
- Auto-apply safe fixes (meta/title) via a CMS connector, with approval.
- Email/Slack digest each cycle: "+3 site health, brand now mentioned in 2/6 AI answers".
