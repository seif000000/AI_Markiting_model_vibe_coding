"""Competitor agent — GROUNDED analysis.

Rather than hallucinate, it first fetches each competitor's homepage (reusing the
analyzer's fetcher + HTML parser) to extract real signals — title, meta description,
detected schema, word count — then asks the LLM to compare them against this
business and surface concrete opportunities.

HONESTY: this reads public homepages, not traffic/backlink data (which needs a paid
SEMrush/Ahrefs-style API — a future provider). It's real content intelligence, not
faked metrics.
"""
from __future__ import annotations

import asyncio
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ProviderError
from app.core.json_utils import extract_json
from app.infrastructure.models.project import Project
from app.modules.projects.service import ProjectService
from app.modules.website_analyzer.analyzer import analyze_html
from app.providers.llm.gateway import LLMGateway
from app.providers.web.fetcher import HttpxFetcher

_SYSTEM = (
    "You are a competitive intelligence analyst. Return ONLY valid JSON in the exact "
    "shape requested. Base your analysis on the provided real homepage signals; be "
    "specific and actionable."
)


def _norm_url(u: str) -> str:
    u = u.strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


class CompetitorService:
    def __init__(self, session: AsyncSession, gateway: LLMGateway):
        self.gateway = gateway
        self.projects = ProjectService(session)

    async def analyze(
        self, workspace_id: str, project_id: str,
        competitors: Optional[List[str]], fetch_sites: bool, provider,
    ) -> dict:
        project = await self.projects.get_scoped(workspace_id, project_id)
        targets = competitors or project.competitors or []
        if not targets:
            raise BadRequestError("No competitors to analyze. Add competitors to the project first.")
        targets = targets[:6]

        fetched: List[dict] = []
        if fetch_sites:
            fetched = await self._fetch_signals(targets)
        else:
            fetched = [{"competitor": t, "note": "not fetched"} for t in targets]

        prompt = self._build_prompt(project, fetched)
        result = await self.gateway.prompt(prompt, system=_SYSTEM, provider=provider, json_mode=True, temperature=0.5)
        analysis = extract_json(result.text, default=None)
        if analysis is None:
            raise ProviderError("The model did not return valid JSON. Try again or switch provider.")
        return {"provider": result.provider, "fetched": fetched, "analysis": analysis}

    async def _fetch_signals(self, targets: List[str]) -> List[dict]:
        fetcher = HttpxFetcher(timeout=12.0)

        async def one(url: str) -> dict:
            page = await fetcher.fetch(_norm_url(url))
            if not page.ok:
                return {"competitor": url, "reachable": False, "error": page.error or page.status_code}
            a = analyze_html(page.final_url, page.html)
            return {
                "competitor": url,
                "reachable": True,
                "title": a.title,
                "meta_description": a.meta_description,
                "h1_count": a.h1_count,
                "word_count": a.word_count,
                "schema_types": a.schema_types,
                "has_open_graph": a.has_open_graph,
            }

        return await asyncio.gather(*(one(t) for t in targets))

    @staticmethod
    def _build_prompt(project: Project, fetched: List[dict]) -> str:
        import json

        return (
            f"OUR BUSINESS:\n"
            f"Name: {project.name}\nWebsite: {project.website_url or 'n/a'}\n"
            f"Description: {project.description or 'n/a'}\nIndustry: {project.industry or 'n/a'}\n"
            f"Country: {project.country or 'n/a'}\nAudience: {project.target_audience or 'n/a'}\n\n"
            f"COMPETITOR HOMEPAGE SIGNALS (real, fetched):\n{json.dumps(fetched, ensure_ascii=False, indent=2)}\n\n"
            "Analyze the competitive landscape. For each competitor give its apparent positioning, "
            "content focus, and one strength. Then give concrete OPPORTUNITIES for our business — "
            "gaps to exploit, content angles competitors miss, and 3-5 prioritized recommended actions.\n\n"
            'Return JSON: {"competitors":[{"name":str,"positioning":str,"content_focus":str,"strength":str}],'
            '"opportunities":[str],"recommended_actions":[{"action":str,"why":str,"priority":int}],"summary":str}'
        )
