from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class VideoJob(UUIDPrimaryKey, Timestamps, Base):
    """An AI video render job. Status drives the async lifecycle; outputs holds one
    entry per generated format variant."""

    __tablename__ = "video_jobs"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending → running → completed | failed
    error: Mapped[Optional[str]] = mapped_column(Text, default=None)

    # Live render progress for the UI: 0–100 and a human-readable current step.
    progress: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[Optional[str]] = mapped_column(String(60), default=None)

    recipe: Mapped[dict] = mapped_column(JSON, default=dict)
    voiceover_text: Mapped[Optional[str]] = mapped_column(Text, default=None)
    transcript: Mapped[Optional[list]] = mapped_column(JSON, default=None)
    # [{format, url, path}]
    outputs: Mapped[Optional[list]] = mapped_column(JSON, default=None)
    audio_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)

    # One upload can produce many outputs: the source video this job rendered
    # from (nullable — script-mode and legacy jobs have no source), what kind
    # of output this job is, and the metadata the Director plan attaches.
    source_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), index=True, default=None
    )
    kind: Mapped[str] = mapped_column(String(10), default="manual")
    hook_text: Mapped[Optional[str]] = mapped_column(Text, default=None)
    title: Mapped[Optional[str]] = mapped_column(String(200), default=None)
    plan_reason: Mapped[Optional[str]] = mapped_column(Text, default=None)


class VideoSource(UUIDPrimaryKey, Timestamps, Base):
    """An uploaded source video that the Director understands once and then
    renders many outputs from (a full montage plus several reels)."""

    __tablename__ = "video_sources"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(String(500))
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    language: Mapped[str] = mapped_column(String(8), default="ar")
    goal: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    stage: Mapped[Optional[str]] = mapped_column(String(60), default=None)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[Optional[str]] = mapped_column(Text, default=None)
    understanding: Mapped[Optional[dict]] = mapped_column(JSON, default=None)
