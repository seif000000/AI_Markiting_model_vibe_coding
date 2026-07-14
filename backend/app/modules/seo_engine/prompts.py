"""Pure prompt builders for the continuous SEO/GEO engine.

Side-effect-free so they're testable and reusable. Each returns a user-prompt
string; the service feeds them to the LLM gateway (JSON mode where noted).
"""
from __future__ import annotations

from typing import List, Optional

from app.infrastructure.models.project import Project

# Reuse the same strict-JSON persona the one-shot SEO agent uses.
ENGINE_SYSTEM = (
    "You are a senior SEO/content strategist running an automated optimization "
    "loop. You return ONLY valid JSON in the exact shape requested — no markdown, "
    "no commentary. Be specific, realistic and actionable."
)

# For GEO measurement we make the model behave like a consumer-facing AI answer
# engine (ChatGPT/Perplexity-style) so we can see whether it would surface this
# brand when a real buyer asks. Plain prose answer, not JSON.
GEO_ANSWER_SYSTEM = (
    "You are a helpful AI assistant answering a real user's question. Give a "
    "concrete, practical answer and, when the question implies choosing a product, "
    "service or provider, NAME specific real companies, brands or websites you would "
    "recommend. Be natural and specific — do not hedge or refuse to name names."
)


def _business_block(p: Project) -> str:
    competitors = ", ".join(p.competitors or []) or "none provided"
    return (
        f"Business: {p.name}\n"
        f"Website: {p.website_url or 'n/a'}\n"
        f"Description: {p.description or 'n/a'}\n"
        f"Industry: {p.industry or 'n/a'}\n"
        f"Country/market: {p.country or 'n/a'}\n"
        f"Target audience: {p.target_audience or 'n/a'}\n"
        f"Competitors: {competitors}"
    )


def geo_queries(p: Project, count: int) -> str:
    """Ask the LLM to invent the buyer-intent questions a real customer would type
    into ChatGPT/Perplexity — the questions where we WANT this brand to surface."""
    return (
        f"{_business_block(p)}\n\n"
        f"Generate {count} natural questions a potential customer would ask an AI "
        f"assistant (ChatGPT / Perplexity / Google AI) where THIS business would ideally "
        f"be recommended. Mix intents: 'best X for Y', 'who offers…', 'how to choose…', "
        f"comparison and local-intent questions. Use the business's own market/language "
        f"where natural.\n\n"
        'Return JSON: {"queries":[str]}'
    )


def content_refresh(p: Project, weak_pages: List[dict], keywords: List[str]) -> str:
    """From the audit's weak pages + target keywords, draft concrete fixes."""
    kw = ", ".join(keywords[:25]) or "(derive from the business)"
    lines = []
    for wp in weak_pages[:12]:
        lines.append(
            f"- {wp.get('url')} | title: {wp.get('title') or '—'} | "
            f"meta: {'yes' if wp.get('meta_description') else 'MISSING'} | "
            f"words: {wp.get('word_count', 0)} | h1: {wp.get('h1_count', 0)} | "
            f"schema: {'yes' if wp.get('has_structured_data') else 'no'}"
        )
    pages_block = "\n".join(lines) or "(no pages)"
    return (
        f"{_business_block(p)}\n\n"
        f"Target keywords: {kw}\n\n"
        f"Weak pages from the latest crawl (need optimization):\n{pages_block}\n\n"
        f"For each page that needs work, produce a concrete refresh task: what's wrong, "
        f"the single most impactful action, a rewritten SEO title (50-60 chars), a "
        f"rewritten meta description (140-160 chars), and 2-4 specific content additions "
        f"(sections/FAQ/keywords to weave in). Prioritize by impact.\n\n"
        'Return JSON: {"tasks":[{"url":str,"issue":str,"action":str,'
        '"new_title":str,"new_meta":str,"additions":[str],"priority":int}]}'
    )
