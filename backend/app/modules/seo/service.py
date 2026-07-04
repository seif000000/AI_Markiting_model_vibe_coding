"""SEO agent service.

Migrates the old prototype's Gemini SEO logic into the clean architecture, now
provider-agnostic (via the gateway) and fed by the Website Analyzer's real crawl
data. LLM-powered features (keywords, gaps, meta, FAQ) parse structured JSON;
deterministic features (schema, internal links) need no model at all.

HONESTY: without a paid keyword-data API we produce keyword *ideas* clustered by
intent — NOT real search volume / difficulty. A KeywordDataProvider port can add
that later behind the same gateway pattern.
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ProviderError
from app.core.json_utils import extract_json
from app.infrastructure.models.project import Project
from app.infrastructure.models.seo import KeywordCluster, SeoAsset
from app.infrastructure.repositories.crawl_repo import CrawlRepository
from app.infrastructure.repositories.seo_repo import (
    KeywordClusterRepository,
    SeoAssetRepository,
)
from app.modules.projects.service import ProjectService
from app.modules.seo import prompts
from app.modules.seo.linking import suggest_links
from app.modules.seo.schema_builder import build_schema
from app.providers.llm.gateway import LLMGateway


class SeoService:
    def __init__(self, session: AsyncSession, gateway: LLMGateway):
        self.session = session
        self.gateway = gateway
        self.projects = ProjectService(session)
        self.clusters = KeywordClusterRepository(session)
        self.assets = SeoAssetRepository(session)
        self.crawls = CrawlRepository(session)

    # ---------- helpers ----------
    async def _latest_report(self, project_id: str) -> Optional[dict]:
        runs = await self.crawls.list_for_project(project_id)
        for r in runs:
            if r.status == "completed" and r.report:
                return r.report
        return None

    @staticmethod
    def _site_text(report: Optional[dict]) -> Optional[str]:
        if not report:
            return None
        titles = [p.get("title") or "" for p in report.get("pages", [])]
        return " | ".join(t for t in titles if t) or None

    async def _ask_json(self, system: str, user: str, provider: Optional[str]) -> dict:
        result = await self.gateway.prompt(
            user, system=system, provider=provider, json_mode=True, temperature=0.6
        )
        data = extract_json(result.text, default=None)
        if data is None:
            raise ProviderError("The model did not return valid JSON. Try again or switch provider.")
        return {"data": data, "provider": result.provider}

    # ---------- keyword research (LLM) ----------
    async def research_keywords(
        self, workspace_id: str, project_id: str, seeds: List[str], count: int,
        use_crawl: bool, provider: Optional[str],
    ) -> List[KeywordCluster]:
        project = await self.projects.get_scoped(workspace_id, project_id)
        report = await self._latest_report(project_id) if use_crawl else None
        prompt = prompts.keyword_research(project, seeds, self._site_text(report), count)
        out = await self._ask_json(prompts.SEO_SYSTEM, prompt, provider)
        clusters = out["data"].get("clusters", []) if isinstance(out["data"], dict) else []

        await self.clusters.clear_for_project(project_id)
        saved: List[KeywordCluster] = []
        for c in clusters:
            saved.append(await self.clusters.add(KeywordCluster(
                workspace_id=workspace_id,
                project_id=project_id,
                topic=str(c.get("topic", ""))[:300],
                intent=str(c.get("intent", "informational"))[:30],
                keywords=c.get("keywords", []) or [],
                suggested_title=(c.get("suggested_title") or None),
                priority=int(c.get("priority", 3)) if str(c.get("priority", 3)).isdigit() else 3,
            )))
        return saved

    async def list_keywords(self, workspace_id: str, project_id: str) -> List[KeywordCluster]:
        await self.projects.get_scoped(workspace_id, project_id)
        return await self.clusters.list_for_project(project_id)

    # ---------- content gaps (LLM) ----------
    async def content_gaps(
        self, workspace_id: str, project_id: str, use_crawl: bool, provider: Optional[str]
    ) -> SeoAsset:
        project = await self.projects.get_scoped(workspace_id, project_id)
        report = await self._latest_report(project_id) if use_crawl else None
        covered = [p.get("title", "") for p in (report or {}).get("pages", []) if p.get("title")]
        out = await self._ask_json(prompts.SEO_SYSTEM, prompts.content_gaps(project, covered), provider)
        return await self._save_asset(workspace_id, project_id, "content_gaps", None, out)

    # ---------- meta (LLM) ----------
    async def generate_meta(
        self, workspace_id: str, project_id: str, topic: str, count: int, provider: Optional[str]
    ) -> SeoAsset:
        project = await self.projects.get_scoped(workspace_id, project_id)
        out = await self._ask_json(prompts.SEO_SYSTEM, prompts.meta_tags(project, topic, count), provider)
        return await self._save_asset(workspace_id, project_id, "meta", topic, out)

    # ---------- FAQ (LLM) ----------
    async def generate_faq(
        self, workspace_id: str, project_id: str, topic: str, count: int, provider: Optional[str]
    ) -> SeoAsset:
        project = await self.projects.get_scoped(workspace_id, project_id)
        out = await self._ask_json(prompts.SEO_SYSTEM, prompts.faq(project, topic, count), provider)
        return await self._save_asset(workspace_id, project_id, "faq", topic, out)

    # ---------- schema (deterministic) ----------
    async def generate_schema(
        self, workspace_id: str, project_id: str, schema_type: str, data: dict
    ) -> SeoAsset:
        project = await self.projects.get_scoped(workspace_id, project_id)
        try:
            markup = build_schema(project, schema_type, data)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        return await self._save_asset(
            workspace_id, project_id, "schema", schema_type, {"data": markup, "provider": None}
        )

    # ---------- internal links (deterministic) ----------
    async def internal_links(
        self, workspace_id: str, project_id: str, crawl_id: Optional[str], include_clusters: bool
    ) -> SeoAsset:
        await self.projects.get_scoped(workspace_id, project_id)
        report = None
        if crawl_id:
            run = await self.crawls.get(crawl_id)
            if not run or run.workspace_id != workspace_id or run.project_id != project_id:
                raise BadRequestError("crawl_id not found for this project.")
            report = run.report
        else:
            report = await self._latest_report(project_id)
        if not report:
            raise BadRequestError("No completed website analysis found. Run an analysis first.")

        clusters = []
        if include_clusters:
            rows = await self.clusters.list_for_project(project_id)
            clusters = [{"topic": r.topic, "keywords": r.keywords} for r in rows]

        suggestions = suggest_links(report.get("pages", []), clusters)
        return await self._save_asset(
            workspace_id, project_id, "internal_links", None, {"data": suggestions, "provider": None}
        )

    async def _save_asset(self, workspace_id, project_id, kind, topic, out) -> SeoAsset:
        return await self.assets.add(SeoAsset(
            workspace_id=workspace_id,
            project_id=project_id,
            kind=kind,
            topic=topic,
            data=out["data"] if isinstance(out.get("data"), dict) else {"result": out.get("data")},
            provider=out.get("provider"),
        ))
