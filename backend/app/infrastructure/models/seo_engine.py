"""ORM models for the continuous SEO/GEO engine ("autopilot").

Two tables:
  * SeoEngineConfig — one per project: the schedule + what to track (keywords,
    GEO questions). This is what turns SEO from a one-shot generate into a
    recurring agent.
  * SeoEngineRun — one row per cycle (crawl → audit → rank → refresh → GEO),
    mirroring the async-job lifecycle used by CrawlRun / VideoJob.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class SeoEngineConfig(UUIDPrimaryKey, Timestamps, Base):
    """The per-project autopilot: how often to run and what to watch."""

    __tablename__ = "seo_engine_configs"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"),
        index=True, unique=True,  # one autopilot per project
    )

    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    target_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    max_pages: Mapped[int] = mapped_column(Integer, default=15)

    # Target keywords whose on-page optimization we track over time, and the
    # buyer-intent questions we ask AI engines to measure GEO presence.
    keywords: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    geo_queries: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    auto_content: Mapped[bool] = mapped_column(Boolean, default=True)

    # Reflects the current cycle so the scheduler never double-fires a project.
    status: Mapped[str] = mapped_column(String(20), default="idle")  # idle | running
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=None)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), default=None, index=True
    )
    last_run_id: Mapped[Optional[str]] = mapped_column(String(36), default=None)


class SeoEngineRun(UUIDPrimaryKey, Timestamps, Base):
    """One autopilot cycle. `report` carries the full snapshot; the scalar
    columns (overall_score, geo_score) power the trend charts cheaply."""

    __tablename__ = "seo_engine_runs"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    config_id: Mapped[Optional[str]] = mapped_column(String(36), default=None, index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | scheduled

    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending → running → completed | failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[Optional[str]] = mapped_column(String(80), default=None)
    error: Mapped[Optional[str]] = mapped_column(Text, default=None)

    overall_score: Mapped[Optional[float]] = mapped_column(Float, default=None)
    geo_score: Mapped[Optional[float]] = mapped_column(Float, default=None)
    # {audit, keyword_ranks[], content_tasks[], link_suggestions, geo_results[], deltas}
    report: Mapped[Optional[dict]] = mapped_column(JSON, default=None)
