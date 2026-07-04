from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class SocialPost(UUIDPrimaryKey, Timestamps, Base):
    """A generated social post for one platform. Draft-first; scheduling/publishing
    (official APIs) is a later phase, so `status` is reserved for that flow."""

    __tablename__ = "social_posts"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(30), index=True)
    topic: Mapped[Optional[str]] = mapped_column(String(300), default=None)
    hook: Mapped[Optional[str]] = mapped_column(Text, default=None)
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    cta: Mapped[Optional[str]] = mapped_column(Text, default=None)
    image_prompt: Mapped[Optional[str]] = mapped_column(Text, default=None)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | scheduled
    provider: Mapped[Optional[str]] = mapped_column(String(40), default=None)
