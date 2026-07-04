from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class CrawlRun(UUIDPrimaryKey, Timestamps, Base):
    """One website-analysis run. Status drives the async job lifecycle."""

    __tablename__ = "crawl_runs"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    root_url: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending → running → completed | failed
    error: Mapped[Optional[str]] = mapped_column(Text, default=None)

    max_pages: Mapped[int] = mapped_column(Integer, default=20)
    pages_crawled: Mapped[int] = mapped_column(Integer, default=0)

    overall_score: Mapped[Optional[float]] = mapped_column(Float, default=None)
    # Full aggregated report (scores, issues, per-page summaries) as portable JSON.
    report: Mapped[Optional[dict]] = mapped_column(JSON, default=None)


class Page(UUIDPrimaryKey, Timestamps, Base):
    """A single analyzed page within a crawl run."""

    __tablename__ = "crawl_pages"

    crawl_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("crawl_runs.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    load_ms: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    analysis: Mapped[Optional[dict]] = mapped_column(JSON, default=None)
