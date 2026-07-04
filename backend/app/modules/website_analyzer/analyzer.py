"""Pure on-page HTML analysis.

No I/O here — give it a URL + HTML and it returns a structured PageAnalysis.
That purity makes it trivially testable and reusable by the SEO agent later.
Covers: metadata, headings, images/alt, links (internal/external), structured
data (JSON-LD / microdata), social tags, mobile (viewport) and a11y signals.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


@dataclass
class PageAnalysis:
    url: str
    title: Optional[str] = None
    title_length: int = 0
    meta_description: Optional[str] = None
    meta_description_length: int = 0
    canonical: Optional[str] = None
    lang: Optional[str] = None
    has_viewport: bool = False
    charset: Optional[str] = None
    robots_meta: Optional[str] = None

    h1_count: int = 0
    headings: dict = field(default_factory=dict)  # {"h1": n, ...}
    word_count: int = 0

    images_total: int = 0
    images_missing_alt: int = 0

    internal_links: List[str] = field(default_factory=list)
    external_links: List[str] = field(default_factory=list)

    og_tags: dict = field(default_factory=dict)
    twitter_tags: dict = field(default_factory=dict)
    has_open_graph: bool = False

    schema_types: List[str] = field(default_factory=list)
    has_structured_data: bool = False

    favicon: bool = False

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "title": self.title,
            "title_length": self.title_length,
            "meta_description": self.meta_description,
            "meta_description_length": self.meta_description_length,
            "canonical": self.canonical,
            "lang": self.lang,
            "has_viewport": self.has_viewport,
            "charset": self.charset,
            "robots_meta": self.robots_meta,
            "h1_count": self.h1_count,
            "headings": self.headings,
            "word_count": self.word_count,
            "images_total": self.images_total,
            "images_missing_alt": self.images_missing_alt,
            "internal_links_count": len(self.internal_links),
            "external_links_count": len(self.external_links),
            "og_tags": self.og_tags,
            "twitter_tags": self.twitter_tags,
            "has_open_graph": self.has_open_graph,
            "schema_types": self.schema_types,
            "has_structured_data": self.has_structured_data,
            "favicon": self.favicon,
        }


def _same_domain(a: str, b: str) -> bool:
    da, db = urlparse(a).netloc.lower(), urlparse(b).netloc.lower()
    da = da[4:] if da.startswith("www.") else da
    db = db[4:] if db.startswith("www.") else db
    return da == db


def _normalize(href: str, base: str) -> Optional[str]:
    if not href:
        return None
    href = href.strip()
    if href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    absolute = urljoin(base, href)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https"):
        return None
    # drop fragment
    return absolute.split("#")[0]


def analyze_html(url: str, html: str) -> PageAnalysis:
    soup = BeautifulSoup(html, "html.parser")
    res = PageAnalysis(url=url)

    # Title
    if soup.title and soup.title.string:
        res.title = soup.title.string.strip()
        res.title_length = len(res.title)

    # <html lang>
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        res.lang = html_tag.get("lang")

    # Meta tags
    for meta in soup.find_all("meta"):
        name = (meta.get("name") or "").lower()
        prop = (meta.get("property") or "").lower()
        content = meta.get("content", "")
        if name == "description":
            res.meta_description = content.strip()
            res.meta_description_length = len(res.meta_description)
        elif name == "viewport":
            res.has_viewport = True
        elif name == "robots":
            res.robots_meta = content.strip()
        elif meta.get("charset"):
            res.charset = meta.get("charset")
        if prop.startswith("og:"):
            res.og_tags[prop] = content
        if name.startswith("twitter:"):
            res.twitter_tags[name] = content
    res.has_open_graph = bool(res.og_tags)
    if res.charset is None:
        ct = soup.find("meta", attrs={"http-equiv": lambda v: v and v.lower() == "content-type"})
        if ct and "charset=" in (ct.get("content") or ""):
            res.charset = ct["content"].split("charset=")[-1]

    # Canonical + favicon
    for link in soup.find_all("link"):
        rel = " ".join(link.get("rel", [])).lower() if link.get("rel") else ""
        if "canonical" in rel:
            res.canonical = _normalize(link.get("href", ""), url)
        if "icon" in rel:
            res.favicon = True

    # Headings
    for level in range(1, 7):
        tag = f"h{level}"
        count = len(soup.find_all(tag))
        if count:
            res.headings[tag] = count
    res.h1_count = res.headings.get("h1", 0)

    # Structured data (JSON-LD) — MUST run before we strip <script> tags below.
    types: set = set()
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        for node in data if isinstance(data, list) else [data]:
            if isinstance(node, dict):
                t = node.get("@type")
                if isinstance(t, list):
                    types.update(str(x) for x in t)
                elif t:
                    types.add(str(t))
    # Microdata
    for el in soup.find_all(attrs={"itemtype": True}):
        types.add(el["itemtype"].rstrip("/").split("/")[-1])
    res.schema_types = sorted(types)
    res.has_structured_data = bool(types)

    # Word count (visible-ish text) — decomposes scripts, so it comes LAST.
    for bad in soup(["script", "style", "noscript"]):
        bad.decompose()
    text = soup.get_text(separator=" ", strip=True)
    res.word_count = len([w for w in text.split() if w])

    # Images / alt
    imgs = soup.find_all("img")
    res.images_total = len(imgs)
    res.images_missing_alt = sum(1 for i in imgs if not (i.get("alt") or "").strip())

    # Links
    internal, external = set(), set()
    for a in soup.find_all("a", href=True):
        norm = _normalize(a["href"], url)
        if not norm:
            continue
        if _same_domain(norm, url):
            internal.add(norm)
        else:
            external.add(norm)
    res.internal_links = sorted(internal)
    res.external_links = sorted(external)

    return res
