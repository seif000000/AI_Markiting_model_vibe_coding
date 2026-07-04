from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, ForeignKey, String, Text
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

    recipe: Mapped[dict] = mapped_column(JSON, default=dict)
    voiceover_text: Mapped[Optional[str]] = mapped_column(Text, default=None)
    transcript: Mapped[Optional[list]] = mapped_column(JSON, default=None)
    # [{format, url, path}]
    outputs: Mapped[Optional[list]] = mapped_column(JSON, default=None)
    audio_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)
