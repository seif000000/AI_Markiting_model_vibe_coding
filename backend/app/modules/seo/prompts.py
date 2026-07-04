"""Pure prompt builders for the SEO agent.

Kept separate and side-effect-free so they can be unit-tested and reused by the
workflow engine later. Each returns (system, user) strings; the service feeds
them to the LLM gateway in JSON mode.
"""
from __future__ import annotations

from typing import List, Optional

from app.infrastructure.models.project import Project

SEO_SYSTEM = (
    "You are a senior SEO strategist. You return ONLY valid JSON in the exact "
    "shape requested — no markdown, no commentary. Be specific and realistic."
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


def keyword_research(p: Project, seeds: List[str], site_text: Optional[str], count: int) -> str:
    seed_line = ", ".join(seeds) if seeds else "(derive from the business context)"
    ctx = f"\n\nExisting site content (excerpt):\n{site_text[:2500]}" if site_text else ""
    return (
        f"{_business_block(p)}\n\n"
        f"Seed topics: {seed_line}{ctx}\n\n"
        f"Produce {count} keyword clusters this business should target. For each cluster "
        f"give a topic, the dominant search intent "
        f"(informational|commercial|transactional|navigational), 5-10 concrete keyword "
        f"phrases real people search, a suggested content title, and a priority 1-5 "
        f"(1 = highest opportunity).\n\n"
        'Return JSON: {"clusters":[{"topic":str,"intent":str,"keywords":[str],'
        '"suggested_title":str,"priority":int}]}'
    )


def content_gaps(p: Project, covered_topics: List[str]) -> str:
    covered = ", ".join(covered_topics[:60]) or "unknown"
    return (
        f"{_business_block(p)}\n\n"
        f"Topics the site already covers: {covered}\n\n"
        f"Identify content GAPS: valuable topics the competitors likely rank for that "
        f"this business is missing. For each, give the topic, why it matters, the funnel "
        f"stage (TOFU|MOFU|BOFU), and a concrete article angle.\n\n"
        'Return JSON: {"gaps":[{"topic":str,"why":str,"funnel_stage":str,"angle":str}]}'
    )


def meta_tags(p: Project, topic: str, count: int) -> str:
    return (
        f"{_business_block(p)}\n\n"
        f"Page topic: {topic}\n\n"
        f"Write {count} SEO meta options. Titles 50-60 chars, descriptions 140-160 chars, "
        f"compelling and keyword-rich.\n\n"
        'Return JSON: {"options":[{"title":str,"description":str}]}'
    )


def faq(p: Project, topic: str, count: int) -> str:
    return (
        f"{_business_block(p)}\n\n"
        f"Topic: {topic}\n\n"
        f"Write {count} genuinely useful FAQs (question + concise answer) optimized for "
        f"featured snippets and voice search.\n\n"
        'Return JSON: {"faqs":[{"question":str,"answer":str}]}'
    )
