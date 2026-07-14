"""GEO — Generative Engine Optimization measurement.

Question: when a real buyer asks an AI assistant something in this business's
space, does the AI mention THIS brand? We measure it by actually asking an AI
"answer engine" the buyer-intent questions and checking whether the brand name or
domain shows up in the answer — plus which competitors do.

Free-first: the default engine is the app's own LLM gateway (Gemini now). Because
the gateway is provider-pluggable, pointing GEO at a real consumer engine later
(Perplexity / OpenAI with browsing) is a config change, not a rewrite. Every
answer is best-effort — one failed query never sinks the cycle.
"""
from __future__ import annotations

import re
from typing import List, Optional
from urllib.parse import urlparse

from app.core.logging import get_logger
from app.modules.seo_engine import prompts
from app.providers.llm.gateway import get_llm_gateway

logger = get_logger(__name__)


def _domain(url: Optional[str]) -> str:
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    net = urlparse(url).netloc.lower()
    return net[4:] if net.startswith("www.") else net


def _mentions(text: str, needle: str) -> bool:
    needle = (needle or "").strip().lower()
    if not needle:
        return False
    # word-boundary-ish match so "Acme" doesn't hit inside "Acmethingy"
    return re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", text.lower()) is not None


async def measure_presence(
    queries: List[str],
    *,
    brand: str,
    website_url: Optional[str],
    competitors: Optional[List[str]] = None,
    provider: Optional[str] = None,
) -> dict:
    """Ask each buyer question and record whether the brand surfaced.

    Returns {geo_score, mentioned, total, results:[{query, mentioned, competitors,
    answer_excerpt}], competitor_hits:{name:count}}.
    """
    gw = get_llm_gateway()
    domain = _domain(website_url)
    brand_l = (brand or "").strip()
    competitors = [c for c in (competitors or []) if c and c.strip()]

    results: List[dict] = []
    comp_hits: dict = {c: 0 for c in competitors}
    mentioned_count = 0

    for q in queries:
        q = (q or "").strip()
        if not q:
            continue
        answer = ""
        try:
            res = await gw.prompt(
                q, system=prompts.GEO_ANSWER_SYSTEM, provider=provider, temperature=0.5
            )
            answer = (res.text or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("GEO query failed (%s): %s", q[:40], exc)

        brand_hit = bool(answer) and (
            (_mentions(answer, brand_l) if brand_l else False)
            or (bool(domain) and domain in answer.lower())
        )
        comps_in = [c for c in competitors if _mentions(answer, c)]
        for c in comps_in:
            comp_hits[c] = comp_hits.get(c, 0) + 1
        if brand_hit:
            mentioned_count += 1

        results.append({
            "query": q,
            "mentioned": brand_hit,
            "competitors": comps_in,
            "answer_excerpt": answer[:400],
            "answered": bool(answer),
        })

    total = len([r for r in results if r["answered"]])
    # None (not 0.0) when NOTHING could be answered — "couldn't measure" is not the
    # same as "measured 0% presence". A real 0% requires at least one real answer.
    geo_score = round(100.0 * mentioned_count / total, 1) if total else None
    return {
        "geo_score": geo_score,
        "mentioned": mentioned_count,
        "total": total,
        "results": results,
        "competitor_hits": {k: v for k, v in comp_hits.items() if v},
        "engine": "gateway",  # swap to 'perplexity'/'openai' when wired
    }
