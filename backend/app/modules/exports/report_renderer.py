"""Render a Website-Analyzer report to shareable formats.

Phase 1 ships JSON, Markdown and a self-contained styled HTML page. PDF/DOCX/XLSX
are Phase-7 additions (they need extra libraries: weasyprint / python-docx /
openpyxl) and will plug in here as new `_render_*` branches.
"""
from __future__ import annotations

import html
import json
from dataclasses import dataclass
from typing import Tuple

SUPPORTED = ("json", "md", "html")


@dataclass
class Rendered:
    content: bytes
    media_type: str
    filename: str


def _sev_emoji(sev: str) -> str:
    return {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪"}.get(sev, "•")


def render(report: dict, fmt: str, *, name: str = "report") -> Rendered:
    fmt = fmt.lower()
    if fmt == "json":
        body = json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8")
        return Rendered(body, "application/json", f"{name}.json")
    if fmt == "md":
        return Rendered(_markdown(report).encode("utf-8"), "text/markdown; charset=utf-8", f"{name}.md")
    if fmt == "html":
        return Rendered(_html(report).encode("utf-8"), "text/html; charset=utf-8", f"{name}.html")
    raise ValueError(f"Unsupported export format '{fmt}'. Use one of: {', '.join(SUPPORTED)}")


def _markdown(r: dict) -> str:
    s = r.get("scores", {})
    stats = r.get("stats", {})
    lines = [
        f"# Website Analysis — {r.get('root_url', '')}",
        "",
        f"**Overall score:** {r.get('overall_score')}/100 (Grade {r.get('grade')})  ",
        f"**Pages crawled:** {r.get('pages_crawled')}",
        "",
        "## Scores",
        "",
        "| Category | Score |",
        "|---|---|",
        f"| SEO | {s.get('seo')} |",
        f"| Performance | {s.get('performance')} |",
        f"| Accessibility | {s.get('accessibility')} |",
        f"| Best practices | {s.get('best_practices')} |",
        "",
        "## Key stats",
        "",
        f"- Avg load: {stats.get('avg_load_ms')} ms",
        f"- Avg page weight: {stats.get('avg_page_kb')} KB",
        f"- Images missing alt: {stats.get('images_missing_alt')}/{stats.get('total_images')}",
        f"- Pages with structured data: {stats.get('pages_with_schema')}",
        f"- Broken links: {stats.get('broken_links')}",
        "",
        "## Issues",
        "",
    ]
    for i in r.get("issues", []):
        lines.append(f"- {_sev_emoji(i['severity'])} **[{i['severity'].upper()}] {i['title']}** ({i['category']}) ×{i['count']} — {i['detail']}")
    if not r.get("issues"):
        lines.append("_No issues detected._")
    lines += ["", f"> {stats.get('performance_note', '')}", ""]
    return "\n".join(lines)


def _html(r: dict) -> str:
    s = r.get("scores", {})
    stats = r.get("stats", {})
    grade = r.get("grade", "F")
    grade_color = {"A": "#16a34a", "B": "#65a30d", "C": "#ca8a04", "D": "#ea580c", "F": "#dc2626"}.get(grade, "#dc2626")

    def esc(x) -> str:
        return html.escape(str(x))

    score_cards = "".join(
        f'<div class="card"><div class="label">{esc(k.replace("_", " ").title())}</div>'
        f'<div class="score">{esc(v)}</div></div>'
        for k, v in s.items()
    )
    issue_rows = "".join(
        f'<tr class="sev-{esc(i["severity"])}"><td>{_sev_emoji(i["severity"])} {esc(i["severity"].upper())}</td>'
        f'<td>{esc(i["category"])}</td><td><b>{esc(i["title"])}</b><br><span class="muted">{esc(i["detail"])}</span></td>'
        f'<td>{esc(i["count"])}</td></tr>'
        for i in r.get("issues", [])
    ) or '<tr><td colspan="4">No issues detected.</td></tr>'

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Website Analysis — {esc(r.get('root_url',''))}</title>
<style>
 body{{font-family:system-ui,Segoe UI,sans-serif;margin:0;background:#0b1220;color:#e6ecf7;line-height:1.6}}
 .wrap{{max-width:900px;margin:0 auto;padding:32px 20px}}
 h1{{font-size:22px;margin:0 0 4px}} .muted{{color:#9aa8c2}}
 .hero{{display:flex;align-items:center;gap:24px;border:1px solid #1e2b41;border-radius:16px;padding:24px;background:#0f1726;margin:18px 0}}
 .grade{{font-size:54px;font-weight:800;color:{grade_color};line-height:1}}
 .overall{{font-size:34px;font-weight:700}}
 .cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}}
 .card{{border:1px solid #1e2b41;border-radius:12px;padding:14px;background:#0f1726}}
 .card .label{{font-size:12px;color:#9aa8c2;text-transform:uppercase;letter-spacing:.05em}}
 .card .score{{font-size:26px;font-weight:700;margin-top:4px}}
 table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:14px}}
 th,td{{text-align:left;padding:10px;border-bottom:1px solid #1e2b41;vertical-align:top}}
 th{{color:#9aa8c2;font-size:12px;text-transform:uppercase}}
 .sev-critical td:first-child,.sev-high td:first-child{{color:#ff6f8b;font-weight:700}}
 @media(max-width:640px){{.cards{{grid-template-columns:repeat(2,1fr)}}.hero{{flex-direction:column;text-align:center}}}}
</style></head><body><div class="wrap">
 <h1>Website Analysis</h1>
 <div class="muted">{esc(r.get('root_url',''))} · {esc(r.get('pages_crawled'))} pages crawled</div>
 <div class="hero"><div class="grade">{esc(grade)}</div>
  <div><div class="overall">{esc(r.get('overall_score'))}<span class="muted" style="font-size:18px">/100</span></div>
  <div class="muted">Overall health score</div></div></div>
 <div class="cards">{score_cards}</div>
 <h2>Key stats</h2>
 <div class="muted">Avg load {esc(stats.get('avg_load_ms'))} ms · Avg weight {esc(stats.get('avg_page_kb'))} KB ·
  Alt missing {esc(stats.get('images_missing_alt'))}/{esc(stats.get('total_images'))} ·
  Schema on {esc(stats.get('pages_with_schema'))} pages · Broken links {esc(stats.get('broken_links'))}</div>
 <h2>Issues ({len(r.get('issues', []))})</h2>
 <table><thead><tr><th>Severity</th><th>Category</th><th>Issue</th><th>Count</th></tr></thead>
 <tbody>{issue_rows}</tbody></table>
 <p class="muted" style="margin-top:22px;font-size:12px">{esc(stats.get('performance_note',''))}</p>
</div></body></html>"""
