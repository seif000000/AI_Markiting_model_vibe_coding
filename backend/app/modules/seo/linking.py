"""Deterministic internal-linking suggestions.

Consumes the Website Analyzer's report (page URLs + titles + link counts) and,
optionally, keyword clusters, then proposes concrete internal links:

  1. Orphan/weak pages — pages with very few internal links (need inbound links).
  2. Topic → page — for each keyword cluster, the existing page whose title best
     matches, so new content links to the right hub.
  3. Related pages — page pairs with strong title overlap that should cross-link.

Pure and testable; no LLM, no network.
"""
from __future__ import annotations

import re
from typing import List, Optional

_STOP = {
    "the", "a", "an", "and", "or", "for", "to", "of", "in", "on", "with", "your",
    "our", "best", "how", "what", "why", "guide", "home", "page", "we", "you",
    "is", "are", "this", "that", "&", "-", "|",
}


def _tokens(text: str) -> set:
    words = re.findall(r"[a-zA-Z؀-ۿ]{3,}", (text or "").lower())
    return {w for w in words if w not in _STOP}


def _overlap(a: set, b: set) -> int:
    return len(a & b)


def suggest_links(pages: List[dict], clusters: Optional[List[dict]] = None) -> dict:
    clusters = clusters or []
    # Only real, crawlable HTML pages.
    valid = [p for p in pages if p.get("url") and p.get("title")]
    page_tokens = [(p, _tokens(p.get("title", ""))) for p in valid]

    # 1) weak pages (few inbound-capable internal links on the page)
    weak = [
        {"url": p["url"], "title": p.get("title"), "internal_links": p.get("internal_links_count", 0)}
        for p in valid
        if p.get("internal_links_count", 0) <= 2
    ]

    # 2) cluster -> best matching page
    topic_links = []
    for c in clusters:
        c_tokens = _tokens(c.get("topic", "")) | {kw for k in c.get("keywords", []) for kw in _tokens(k)}
        best, best_score = None, 0
        for p, pt in page_tokens:
            score = _overlap(c_tokens, pt)
            if score > best_score:
                best, best_score = p, score
        if best and best_score > 0:
            topic_links.append({
                "cluster_topic": c.get("topic"),
                "link_from_new_content_to": best["url"],
                "target_title": best.get("title"),
                "match_strength": best_score,
            })

    # 3) related page pairs (strong title overlap)
    related = []
    for i in range(len(page_tokens)):
        for j in range(i + 1, len(page_tokens)):
            (pa, ta), (pb, tb) = page_tokens[i], page_tokens[j]
            score = _overlap(ta, tb)
            # 1+ shared MEANINGFUL term (stopwords already removed) = a link signal.
            if score >= 1:
                related.append({
                    "page_a": pa["url"], "page_b": pb["url"],
                    "shared_terms": sorted(ta & tb), "strength": score,
                })
    related.sort(key=lambda r: r["strength"], reverse=True)

    return {
        "weak_pages": weak,
        "topic_to_page": topic_links,
        "related_pairs": related[:25],
        "summary": {
            "pages_considered": len(valid),
            "weak_pages": len(weak),
            "topic_links": len(topic_links),
            "related_pairs": len(related),
        },
    }
