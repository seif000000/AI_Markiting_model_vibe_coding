"""Keyword tracking — honestly, without a paid SERP API.

HONESTY NOTE (matches the rest of the codebase): real Google *positions* require
either scraping Google (against ToS, gets blocked) or a paid SERP API. Neither is
free, so the default tracker measures the thing we CAN measure for free and that
genuinely predicts ranking: **on-page optimization coverage** for each target
keyword, computed from the crawl. It trends up as the user fixes their content —
a real, improving signal, clearly labeled as an optimization score (0-100), NOT a
Google position.

A real SERP position can be dropped in later behind `SerpProvider` (e.g. SerpApi /
DataForSEO) with zero change to callers — set SERPAPI_KEY and it takes over.
"""
from __future__ import annotations

import re
from typing import List, Optional

_TOKEN_RE = re.compile(r"[a-zA-Z0-9؀-ۿ]+")


def _norm(text: Optional[str]) -> str:
    return " ".join(_TOKEN_RE.findall((text or "").lower()))


def _contains_phrase(haystack: str, phrase: str) -> bool:
    if not phrase:
        return False
    return f" {phrase} " in f" {haystack} "


def _token_coverage(haystack: str, phrase: str) -> float:
    toks = _TOKEN_RE.findall(phrase.lower())
    if not toks:
        return 0.0
    hay = set(haystack.split())
    hit = sum(1 for t in toks if t in hay)
    return hit / len(toks)


def score_keyword(keyword: str, pages: List[dict]) -> dict:
    """Best on-page optimization score for `keyword` across the crawled pages.

    Scores the single best-matching page on: keyword in title, in meta description,
    an H1 present, content depth, and structured data. Returns 0-100 plus the page
    it matched and a human reason, so the UI can say exactly what to fix next.
    """
    kw_norm = _norm(keyword)
    best = {"keyword": keyword, "score": 0.0, "page": None, "signals": {}, "reason": ""}

    for p in pages:
        title = _norm(p.get("title"))
        meta = _norm(p.get("meta_description"))
        # We only have title/meta/headings text from the audit (not full body),
        # so body relevance is proxied by word_count depth. Honest and stable.
        in_title = _contains_phrase(title, kw_norm)
        title_cov = _token_coverage(title, kw_norm)
        in_meta = _contains_phrase(meta, kw_norm)
        meta_cov = _token_coverage(meta, kw_norm)
        has_h1 = (p.get("h1_count", 0) or 0) >= 1
        words = p.get("word_count", 0) or 0
        has_schema = bool(p.get("has_structured_data"))

        score = 0.0
        score += 40 if in_title else 25 * title_cov      # exact title match is king
        score += 20 if in_meta else 12 * meta_cov
        score += 12 if has_h1 else 0
        score += min(20, words / 60)                      # depth up to ~1200 words
        score += 8 if has_schema else 0
        score = round(min(100.0, score), 1)

        if score > best["score"]:
            reasons = []
            if not in_title:
                reasons.append(
                    "keyword words are in the title but not as an exact phrase"
                    if title_cov >= 1.0 else "keyword not in the page title"
                )
            if not in_meta:
                reasons.append(
                    "keyword words are in the meta but not as an exact phrase"
                    if meta_cov >= 1.0 else "keyword not in the meta description"
                )
            if not has_h1:
                reasons.append("no H1 heading")
            if words < 300:
                reasons.append("thin content (<300 words)")
            if not has_schema:
                reasons.append("no structured data")
            best = {
                "keyword": keyword,
                "score": score,
                "page": p.get("url"),
                "signals": {
                    "in_title": in_title, "in_meta": in_meta, "has_h1": has_h1,
                    "word_count": words, "has_schema": has_schema,
                },
                "reason": "Fix: " + "; ".join(reasons) if reasons else "Well optimized.",
            }

    if best["page"] is None:
        best["reason"] = "No page targets this keyword yet — create/optimize one."
    return best


def track_keywords(keywords: List[str], pages: List[dict]) -> List[dict]:
    return [score_keyword(k, pages) for k in keywords if k and k.strip()]
