"""Scoring & report aggregation.

Turns a CrawlResult into an actionable report: four scores (SEO, performance,
accessibility, best-practices), a prioritized issue list, and rolled-up stats.

HONESTY NOTE: performance here is a heuristic from response time + payload size,
NOT a real Lighthouse/Core-Web-Vitals audit (that needs headless Chrome and is a
Phase-7 enhancement). Everything is labeled so nothing is overstated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import List

from app.modules.website_analyzer.crawler import CrawlResult

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


@dataclass
class Issue:
    severity: str  # critical | high | medium | low
    category: str  # seo | performance | accessibility | best_practices
    title: str
    detail: str
    count: int = 1

    def as_dict(self) -> dict:
        return {
            "severity": self.severity,
            "category": self.category,
            "title": self.title,
            "detail": self.detail,
            "count": self.count,
        }


@dataclass
class Report:
    root_url: str
    pages_crawled: int
    scores: dict = field(default_factory=dict)
    overall_score: float = 0.0
    grade: str = "F"
    stats: dict = field(default_factory=dict)
    issues: List[Issue] = field(default_factory=list)
    pages: List[dict] = field(default_factory=list)
    broken_links: List[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "root_url": self.root_url,
            "pages_crawled": self.pages_crawled,
            "overall_score": self.overall_score,
            "grade": self.grade,
            "scores": self.scores,
            "stats": self.stats,
            "issues": [i.as_dict() for i in self.issues],
            "pages": self.pages,
            "broken_links": self.broken_links,
        }


def _grade(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 55:
        return "D"
    return "F"


def _clamp(v: float) -> float:
    return round(max(0.0, min(100.0, v)), 1)


def build_report(result: CrawlResult) -> Report:
    analyzed = [p for p in result.pages if p.analysis is not None]
    n = len(analyzed) or 1
    issues: List[Issue] = []

    # ---------- SEO ----------
    seo = 100.0
    missing_title = sum(1 for p in analyzed if not p.analysis.title)
    bad_title_len = sum(1 for p in analyzed if p.analysis.title and not (30 <= p.analysis.title_length <= 65))
    missing_desc = sum(1 for p in analyzed if not p.analysis.meta_description)
    bad_desc_len = sum(1 for p in analyzed if p.analysis.meta_description and not (50 <= p.analysis.meta_description_length <= 160))
    no_h1 = sum(1 for p in analyzed if p.analysis.h1_count == 0)
    multi_h1 = sum(1 for p in analyzed if p.analysis.h1_count > 1)
    no_canonical = sum(1 for p in analyzed if not p.analysis.canonical)
    thin = sum(1 for p in analyzed if p.analysis.word_count < 300)
    no_schema = sum(1 for p in analyzed if not p.analysis.has_structured_data)

    seo -= (missing_title / n) * 20
    seo -= (bad_title_len / n) * 6
    seo -= (missing_desc / n) * 15
    seo -= (bad_desc_len / n) * 5
    seo -= (no_h1 / n) * 12
    seo -= (multi_h1 / n) * 5
    seo -= (no_canonical / n) * 6
    seo -= (thin / n) * 8
    seo -= (no_schema / n) * 8

    if missing_title:
        issues.append(Issue("high", "seo", "Missing <title> tag", "Pages without a title tag hurt rankings and CTR.", missing_title))
    if missing_desc:
        issues.append(Issue("high", "seo", "Missing meta description", "Add a 50–160 char description to improve search snippets.", missing_desc))
    if bad_title_len:
        issues.append(Issue("medium", "seo", "Title length out of range", "Aim for 30–65 characters.", bad_title_len))
    if bad_desc_len:
        issues.append(Issue("low", "seo", "Meta description length out of range", "Aim for 50–160 characters.", bad_desc_len))
    if no_h1:
        issues.append(Issue("high", "seo", "Missing H1 heading", "Every page needs exactly one H1.", no_h1))
    if multi_h1:
        issues.append(Issue("medium", "seo", "Multiple H1 headings", "Use a single H1 per page.", multi_h1))
    if no_canonical:
        issues.append(Issue("medium", "seo", "Missing canonical tag", "Canonicals prevent duplicate-content issues.", no_canonical))
    if thin:
        issues.append(Issue("medium", "seo", "Thin content", "Pages under ~300 words rank poorly. Expand them.", thin))
    if no_schema:
        issues.append(Issue("medium", "seo", "No structured data", "Add JSON-LD schema for rich results.", no_schema))

    # ---------- Accessibility ----------
    a11y = 100.0
    total_imgs = sum(p.analysis.images_total for p in analyzed)
    missing_alt = sum(p.analysis.images_missing_alt for p in analyzed)
    no_lang = sum(1 for p in analyzed if not p.analysis.lang)
    if total_imgs:
        a11y -= (missing_alt / total_imgs) * 40
    a11y -= (no_lang / n) * 20
    if missing_alt:
        issues.append(Issue("high", "accessibility", "Images missing alt text", f"{missing_alt}/{total_imgs} images lack alt text.", missing_alt))
    if no_lang:
        issues.append(Issue("medium", "accessibility", "Missing html lang attribute", "Set <html lang> for screen readers and SEO.", no_lang))

    # ---------- Best practices / mobile ----------
    best = 100.0
    no_viewport = sum(1 for p in analyzed if not p.analysis.has_viewport)
    no_favicon = sum(1 for p in analyzed if not p.analysis.favicon)
    no_charset = sum(1 for p in analyzed if not p.analysis.charset)
    no_og = sum(1 for p in analyzed if not p.analysis.has_open_graph)
    best -= (no_viewport / n) * 30
    best -= (no_charset / n) * 10
    best -= (no_og / n) * 10
    best -= (no_favicon / n) * 5
    if no_viewport:
        issues.append(Issue("high", "best_practices", "Not mobile-friendly", "Missing <meta viewport> — pages won't scale on phones.", no_viewport))
    if no_og:
        issues.append(Issue("low", "best_practices", "Missing Open Graph tags", "Add og: tags for better social sharing previews.", no_og))
    if no_charset:
        issues.append(Issue("low", "best_practices", "Missing charset declaration", "Declare UTF-8 charset.", no_charset))

    # ---------- Performance (heuristic) ----------
    load_times = [p.fetch.elapsed_ms for p in result.pages if p.fetch.ok]
    sizes = [p.fetch.size_bytes for p in result.pages if p.fetch.ok]
    avg_load = mean(load_times) if load_times else 0
    avg_size = mean(sizes) if sizes else 0
    perf = 100.0
    if avg_load > 800:
        perf -= min(40, (avg_load - 800) / 100 * 5)
    if avg_size > 1_000_000:
        perf -= min(30, (avg_size - 1_000_000) / 500_000 * 10)
    slow = sum(1 for t in load_times if t > 2000)
    if slow:
        issues.append(Issue("medium", "performance", "Slow pages", f"{slow} page(s) took over 2s to respond.", slow))
    if avg_size > 2_000_000:
        issues.append(Issue("medium", "performance", "Heavy pages", "Average payload exceeds 2MB — compress assets.", 1))

    # ---------- Broken links ----------
    if result.broken_links:
        issues.append(Issue("high", "best_practices", "Broken links", f"{len(result.broken_links)} link(s) return errors.", len(result.broken_links)))
        best -= min(20, len(result.broken_links) * 2)

    scores = {
        "seo": _clamp(seo),
        "performance": _clamp(perf),
        "accessibility": _clamp(a11y),
        "best_practices": _clamp(best),
    }
    overall = _clamp(mean(scores.values()))

    issues.sort(key=lambda i: (SEV_ORDER.get(i.severity, 9), i.category))

    report = Report(
        root_url=result.root_url,
        pages_crawled=len(result.pages),
        scores=scores,
        overall_score=overall,
        grade=_grade(overall),
        issues=issues,
        broken_links=result.broken_links,
        stats={
            "pages_analyzed": len(analyzed),
            "avg_load_ms": int(avg_load),
            "avg_page_kb": int(avg_size / 1024) if avg_size else 0,
            "total_images": total_imgs,
            "images_missing_alt": missing_alt,
            "external_links_found": len(result.external_links),
            "broken_links": len(result.broken_links),
            "pages_with_schema": sum(1 for p in analyzed if p.analysis.has_structured_data),
            "performance_note": "Heuristic (response time + payload). Real Core Web Vitals require a headless-browser audit — planned.",
        },
        pages=[
            {
                "url": p.fetch.final_url,
                "status_code": p.fetch.status_code,
                "load_ms": p.fetch.elapsed_ms,
                "size_kb": int(p.fetch.size_bytes / 1024),
                **(p.analysis.to_dict() if p.analysis else {}),
            }
            for p in result.pages
        ],
    )
    return report
