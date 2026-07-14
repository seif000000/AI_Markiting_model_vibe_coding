"""Continuous SEO/GEO engine service.

Config CRUD + the recurring cycle. A cycle = crawl → audit → keyword tracking →
content refresh → internal links → GEO presence, persisted as one SeoEngineRun
with deltas against the previous run so the UI can show "up or down since last time".

Mirrors the async-job pattern (status-bearing row, `_progress` commits, a static
`run_cycle` that owns its OWN session) used by the Website Analyzer and Video jobs.
The heavy LLM/GEO stages are best-effort — a hiccup degrades that section to empty,
it never sinks the whole cycle. Only the crawl is mandatory.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.infrastructure.models.seo_engine import SeoEngineConfig, SeoEngineRun
from app.infrastructure.repositories.seo_engine_repo import (
    SeoEngineConfigRepository,
    SeoEngineRunRepository,
)
from app.modules.projects.service import ProjectService
from app.modules.seo.linking import suggest_links
from app.modules.seo_engine import geo, prompts, ranks
from app.modules.website_analyzer.crawler import Crawler
from app.modules.website_analyzer.scoring import build_report
from app.providers.llm.gateway import get_llm_gateway
from app.providers.web.fetcher import HttpxFetcher

logger = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SeoEngineService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.configs = SeoEngineConfigRepository(session)
        self.runs = SeoEngineRunRepository(session)
        self.projects = ProjectService(session)

    # ---------- config ----------
    async def get_or_create_config(self, workspace_id: str, project_id: str) -> SeoEngineConfig:
        project = await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        cfg = await self.configs.get_for_project(project_id)
        if cfg is None:
            cfg = await self.configs.add(SeoEngineConfig(
                workspace_id=workspace_id,
                project_id=project_id,
                target_url=project.website_url,
            ))
        return cfg

    async def update_config(self, workspace_id: str, project_id: str, patch) -> SeoEngineConfig:
        cfg = await self.get_or_create_config(workspace_id, project_id)
        data = patch.model_dump(exclude_unset=True)
        was_enabled = cfg.enabled
        for field in ("target_url", "max_pages", "keywords", "geo_queries",
                      "auto_content", "interval_hours", "enabled"):
            if field in data and data[field] is not None:
                setattr(cfg, field, data[field])
        # Turning the autopilot ON schedules the first run soon so the user sees
        # activity immediately instead of waiting a full interval.
        if cfg.enabled and (not was_enabled or cfg.next_run_at is None):
            cfg.next_run_at = _now() + timedelta(seconds=30)
        if not cfg.enabled:
            cfg.next_run_at = None
        await self.session.flush()
        return cfg

    # ---------- runs ----------
    async def submit_run(self, workspace_id: str, project_id: str, trigger: str = "manual") -> SeoEngineRun:
        cfg = await self.get_or_create_config(workspace_id, project_id)
        target = cfg.target_url or (await self.projects.get_scoped(workspace_id, project_id)).website_url
        if not target:
            raise BadRequestError(
                "No website to analyze. Set the project's website URL or the engine's target_url first."
            )
        return await self.runs.add(SeoEngineRun(
            workspace_id=workspace_id,
            project_id=project_id,
            config_id=cfg.id,
            trigger=trigger,
            status="pending",
        ))

    async def list_runs(self, workspace_id: str, project_id: str) -> List[SeoEngineRun]:
        await self.projects.get_scoped(workspace_id, project_id)
        return await self.runs.list_for_project(project_id)

    async def get_run_scoped(self, workspace_id: str, run_id: str) -> SeoEngineRun:
        run = await self.runs.get(run_id)
        if run is None:
            raise NotFoundError("Engine run not found.")
        if run.workspace_id != workspace_id:
            raise ForbiddenError("This run belongs to another workspace.")
        return run

    async def trends(self, workspace_id: str, project_id: str) -> dict:
        await self.projects.get_scoped(workspace_id, project_id)
        rows = await self.runs.recent_completed(project_id, limit=30)
        points = [
            {"at": r.created_at, "overall_score": r.overall_score, "geo_score": r.geo_score}
            for r in rows
        ]
        keyword_series: dict = {}
        for r in rows:
            for kr in (r.report or {}).get("keyword_ranks", []):
                kw = kr.get("keyword")
                if not kw:
                    continue
                keyword_series.setdefault(kw, []).append(
                    {"at": r.created_at.isoformat(), "score": kr.get("score")}
                )
        latest = rows[-1] if rows else None
        return {"points": points, "keyword_series": keyword_series, "latest": latest}

    # ---------- background cycle ----------
    @staticmethod
    async def run_cycle(run_id: str) -> None:
        """Execute one full autopilot cycle. Self-contained session (the request
        session is gone by the time this runs, whether triggered manually or by the
        scheduler)."""
        async with AsyncSessionLocal() as session:
            runs = SeoEngineRunRepository(session)
            configs = SeoEngineConfigRepository(session)
            run = await runs.get(run_id)
            if run is None:
                logger.error("Engine run %s vanished before start.", run_id)
                return
            cfg = await configs.get(run.config_id) if run.config_id else \
                await configs.get_for_project(run.project_id)
            run.status = "running"
            run.stage = "Starting…"
            run.progress = 3
            if cfg:
                cfg.status = "running"
            await session.commit()
            try:
                await SeoEngineService._cycle(session, runs, configs, run, cfg)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Engine run %s failed", run_id)
                await session.rollback()
                run = await runs.get(run_id)
                if run:
                    run.status = "failed"
                    run.stage = "Failed"
                    run.error = str(exc)[:1000]
                cfg = await configs.get_for_project(run.project_id) if run else None
                if cfg:
                    cfg.status = "idle"
                    if cfg.enabled:
                        cfg.next_run_at = _now() + timedelta(hours=cfg.interval_hours)
                await session.commit()

    @staticmethod
    async def _progress(session, run: SeoEngineRun, stage: str, pct: int) -> None:
        run.stage = stage
        run.progress = max(0, min(100, pct))
        await session.commit()

    @staticmethod
    async def _cycle(session, runs, configs, run: SeoEngineRun, cfg) -> None:
        project = await ProjectService(session).get_scoped(run.workspace_id, run.project_id)
        target = (cfg.target_url if cfg else None) or project.website_url
        if not target:
            raise BadRequestError("No website URL configured for this project.")
        keywords = list((cfg.keywords if cfg else None) or [])
        geo_queries = list((cfg.geo_queries if cfg else None) or [])
        auto_content = bool(cfg.auto_content) if cfg else True
        max_pages = int(cfg.max_pages) if cfg else 15

        # 1) Crawl + technical audit (mandatory — everything else builds on it).
        await SeoEngineService._progress(session, run, "Crawling the site", 10)
        crawler = Crawler(HttpxFetcher(), max_pages=max_pages)
        result = await crawler.crawl(target)
        report = build_report(result)
        audit = report.as_dict()
        pages = audit.get("pages", [])
        await SeoEngineService._progress(session, run, "Auditing pages", 35)

        # 2) Keyword optimization tracking (free, honest — see ranks.py).
        keyword_ranks = ranks.track_keywords(keywords, pages) if keywords else []
        await SeoEngineService._progress(session, run, "Tracking keywords", 45)

        # 3) Content refresh drafts for the weak pages (LLM, best-effort).
        content_tasks: List[dict] = []
        weak = [
            p for p in pages
            if (p.get("word_count", 0) or 0) < 300
            or not p.get("title") or not p.get("meta_description")
            or (p.get("h1_count", 0) or 0) == 0
        ]
        if auto_content and (weak or keywords):
            await SeoEngineService._progress(session, run, "Drafting content refreshes", 60)
            try:
                res = await get_llm_gateway().prompt(
                    prompts.content_refresh(project, weak, keywords),
                    system=prompts.ENGINE_SYSTEM, json_mode=True, temperature=0.6,
                )
                data = extract_json(res.text, default={}) or {}
                content_tasks = data.get("tasks", []) if isinstance(data, dict) else []
            except Exception as exc:  # noqa: BLE001
                logger.warning("content refresh generation failed: %s", exc)

        # 4) Internal-link suggestions (deterministic).
        link_suggestions = suggest_links(pages, clusters=[])
        await SeoEngineService._progress(session, run, "Planning internal links", 72)

        # 5) GEO — auto-fill buyer questions once, then measure AI-answer presence.
        if not geo_queries:
            geo_queries = await SeoEngineService._gen_geo_queries(project)
            if cfg and geo_queries:
                cfg.geo_queries = geo_queries  # persist so it's stable across cycles
        geo_result: dict = {"geo_score": None, "results": [], "total": 0, "mentioned": 0}
        if geo_queries:
            await SeoEngineService._progress(session, run, "Measuring AI-answer presence", 82)
            try:
                geo_result = await geo.measure_presence(
                    geo_queries, brand=project.name, website_url=target,
                    competitors=project.competitors or [],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("GEO measurement failed: %s", exc)

        # 6) Deltas vs the previous completed run — the "are we improving?" signal.
        await SeoEngineService._progress(session, run, "Comparing to last run", 94)
        prev = await runs.last_completed(run.project_id, before_id=run.id)
        deltas = SeoEngineService._deltas(prev, audit, keyword_ranks, geo_result)

        # 7) Persist the full cycle snapshot.
        run.overall_score = audit.get("overall_score")
        run.geo_score = geo_result.get("geo_score")
        run.report = {
            "target": target,
            "audit": {
                "overall_score": audit.get("overall_score"),
                "grade": audit.get("grade"),
                "scores": audit.get("scores"),
                "stats": audit.get("stats"),
                "issues": audit.get("issues", [])[:20],
                "pages_crawled": audit.get("pages_crawled"),
                "broken_links": audit.get("broken_links", [])[:20],
            },
            "keyword_ranks": keyword_ranks,
            "content_tasks": content_tasks,
            "link_suggestions": link_suggestions,
            "geo": geo_result,
            "deltas": deltas,
        }
        run.status = "completed"
        run.stage = "Done"
        run.progress = 100

        # 8) Reschedule the autopilot.
        if cfg:
            cfg.status = "idle"
            cfg.last_run_at = _now()
            cfg.last_run_id = run.id
            cfg.next_run_at = (_now() + timedelta(hours=cfg.interval_hours)) if cfg.enabled else None
        await session.commit()
        logger.info(
            "Engine run %s done: score=%s geo=%s", run.id, run.overall_score, run.geo_score
        )

    @staticmethod
    async def _gen_geo_queries(project, count: int = 6) -> List[str]:
        try:
            res = await get_llm_gateway().prompt(
                prompts.geo_queries(project, count),
                system=prompts.ENGINE_SYSTEM, json_mode=True, temperature=0.7,
            )
            data = extract_json(res.text, default={}) or {}
            qs = data.get("queries", []) if isinstance(data, dict) else []
            return [str(q).strip() for q in qs if str(q).strip()][:count]
        except Exception as exc:  # noqa: BLE001
            logger.warning("GEO query generation failed: %s", exc)
            return []

    @staticmethod
    def _deltas(prev: Optional[SeoEngineRun], audit: dict, keyword_ranks: List[dict],
                geo_result: dict) -> dict:
        if prev is None or not prev.report:
            return {"first_run": True}
        prev_report = prev.report or {}
        prev_kw = {k.get("keyword"): k.get("score") for k in prev_report.get("keyword_ranks", [])}
        kw_deltas = []
        for kr in keyword_ranks:
            was = prev_kw.get(kr.get("keyword"))
            if was is not None and kr.get("score") is not None:
                kw_deltas.append({
                    "keyword": kr.get("keyword"),
                    "delta": round(kr["score"] - was, 1),
                })
        prev_geo = (prev_report.get("geo") or {}).get("geo_score")
        cur_geo = geo_result.get("geo_score")
        return {
            "first_run": False,
            "overall_delta": (
                round((audit.get("overall_score") or 0) - (prev.overall_score or 0), 1)
                if prev.overall_score is not None else None
            ),
            "geo_delta": (
                round((cur_geo or 0) - (prev_geo or 0), 1)
                if prev_geo is not None and cur_geo is not None else None
            ),
            "keyword_deltas": kw_deltas,
        }
