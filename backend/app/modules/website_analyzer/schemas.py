from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    # Optional override; defaults to the project's website_url.
    url: Optional[str] = Field(default=None, max_length=500)
    max_pages: int = Field(default=20, ge=1, le=100)


class CrawlRunOut(BaseModel):
    id: str
    project_id: str
    root_url: str
    status: str
    error: Optional[str] = None
    max_pages: int
    pages_crawled: int
    overall_score: Optional[float] = None

    class Config:
        from_attributes = True


class CrawlReportOut(CrawlRunOut):
    report: Optional[dict] = None
