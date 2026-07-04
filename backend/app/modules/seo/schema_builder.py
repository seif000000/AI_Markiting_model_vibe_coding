"""Deterministic Schema.org (JSON-LD) generation.

No LLM needed — structured data should be exact, not hallucinated. Builds valid
markup from the project profile and supplied data. Covers the highest-value types;
more can be added as pure functions.
"""
from __future__ import annotations

from typing import List, Optional

from app.infrastructure.models.project import Project

SUPPORTED_TYPES = ["Organization", "LocalBusiness", "WebSite", "FAQPage", "Product", "Article", "BreadcrumbList"]


def build_schema(project: Project, schema_type: str, data: Optional[dict] = None) -> dict:
    data = data or {}
    t = schema_type

    if t == "Organization":
        node = {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": project.name,
            "url": project.website_url,
            "description": project.description or None,
        }
        if project.website_url:
            node["logo"] = project.website_url.rstrip("/") + "/logo.png"
        socials = data.get("sameAs") or []
        if socials:
            node["sameAs"] = socials
        return _clean(node)

    if t == "LocalBusiness":
        return _clean({
            "@context": "https://schema.org",
            "@type": "LocalBusiness",
            "name": project.name,
            "url": project.website_url,
            "description": project.description or None,
            "areaServed": project.country,
            "address": data.get("address"),
            "telephone": data.get("telephone"),
            "priceRange": data.get("priceRange"),
        })

    if t == "WebSite":
        return _clean({
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": project.name,
            "url": project.website_url,
            "potentialAction": {
                "@type": "SearchAction",
                "target": (project.website_url or "").rstrip("/") + "/search?q={search_term_string}",
                "query-input": "required name=search_term_string",
            } if project.website_url else None,
        })

    if t == "FAQPage":
        faqs = data.get("faqs") or []
        return {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": f.get("question", ""),
                    "acceptedAnswer": {"@type": "Answer", "text": f.get("answer", "")},
                }
                for f in faqs
            ],
        }

    if t == "Product":
        return _clean({
            "@context": "https://schema.org",
            "@type": "Product",
            "name": data.get("name", project.name),
            "description": data.get("description", project.description),
            "brand": {"@type": "Brand", "name": project.name},
            "offers": data.get("offers"),
        })

    if t == "Article":
        return _clean({
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": data.get("headline", ""),
            "author": {"@type": "Organization", "name": project.name},
            "publisher": {"@type": "Organization", "name": project.name},
            "datePublished": data.get("datePublished"),
            "description": data.get("description"),
        })

    if t == "BreadcrumbList":
        items = data.get("items") or []
        return {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": it.get("name"), "item": it.get("url")}
                for i, it in enumerate(items)
            ],
        }

    raise ValueError(f"Unsupported schema type '{schema_type}'. Supported: {', '.join(SUPPORTED_TYPES)}")


def _clean(node: dict) -> dict:
    """Drop keys whose value is None/empty so the markup stays valid & tidy."""
    return {k: v for k, v in node.items() if v not in (None, "", [], {})}
