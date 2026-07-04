"""Content service — the first real consumer of the AI Provider Gateway.

It composes a brand-aware prompt from the project profile and asks the gateway
for a completion. Notice it has NO idea whether Gemini or Ollama answered — that
is the whole point of the gateway.
"""
from __future__ import annotations

from app.infrastructure.models.project import Project
from app.modules.content.schemas import (
    ContentGenerateRequest,
    ContentGenerateResponse,
    Tone,
)
from app.providers.llm.gateway import LLMGateway

_TYPE_BRIEFS = {
    "article": "a long-form, SEO-friendly blog article with a clear H1, subheadings, and a conclusion",
    "landing_page": "high-converting landing page copy with a hero headline, benefits, social proof section, and CTA",
    "product_description": "a persuasive product description highlighting benefits over features",
    "faq": "a set of 6-10 frequently asked questions with concise, helpful answers",
    "newsletter": "an engaging email newsletter with a subject line and skimmable sections",
    "email": "a marketing email with a subject line, preview text, and a single clear CTA",
    "ad_copy": "3 ad-copy variations (headline + primary text + CTA) suitable for paid social",
    "social_post": "a scroll-stopping social post with a strong hook, body, hashtags and a CTA",
}

_TONE_HINTS = {
    Tone.EGYPTIAN_ARABIC: "Write in natural Egyptian colloquial Arabic (عامية مصرية), business-casual and youthful.",
}


class ContentService:
    def __init__(self, gateway: LLMGateway):
        self.gateway = gateway

    def _build_prompt(self, project: Project, req: ContentGenerateRequest) -> str:
        brief = _TYPE_BRIEFS.get(req.content_type.value, "marketing copy")
        competitors = ", ".join(project.competitors or []) or "none provided"
        parts = [
            f"Business name: {project.name}",
            f"Website: {project.website_url or 'n/a'}",
            f"Description: {project.description or 'n/a'}",
            f"Industry: {project.industry or 'n/a'}",
            f"Country / market: {project.country or 'n/a'}",
            f"Target audience: {project.target_audience or 'n/a'}",
            f"Known competitors: {competitors}",
            "",
            f"TASK: Write {brief}.",
            f"TOPIC: {req.topic}",
            f"TONE: {req.tone.value}",
            f"OUTPUT LANGUAGE: {req.language}",
        ]
        if req.tone in _TONE_HINTS:
            parts.append(_TONE_HINTS[req.tone])
        if req.extra_instructions:
            parts.append(f"ADDITIONAL INSTRUCTIONS: {req.extra_instructions}")
        return "\n".join(parts)

    async def generate(
        self, project: Project, req: ContentGenerateRequest
    ) -> ContentGenerateResponse:
        system = (
            "You are an elite marketing copywriter and brand strategist. You write "
            "conversion-focused, on-brand content tailored to the business context "
            "provided. Return only the requested content, well formatted in Markdown."
        )
        result = await self.gateway.prompt(
            self._build_prompt(project, req),
            system=system,
            provider=req.provider,
            temperature=0.8,
        )
        return ContentGenerateResponse(
            content=result.text,
            provider=result.provider,
            model=result.model,
            total_tokens=result.total_tokens,
        )
