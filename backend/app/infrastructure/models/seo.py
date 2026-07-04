from __future__ import annotations

from typing import Optional

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class KeywordCluster(UUIDPrimaryKey, Timestamps, Base):
    """A topic cluster of related keywords with search intent."""

    __tablename__ = "keyword_clusters"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    topic: Mapped[str] = mapped_column(String(300), nullable=False)
    intent: Mapped[str] = mapped_column(String(30), default="informational")
    # informational | commercial | transactional | navigational
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    suggested_title: Mapped[Optional[str]] = mapped_column(String(300), default=None)
    priority: Mapped[int] = mapped_column(default=3)  # 1 (high) .. 5 (low)


class SeoAsset(UUIDPrimaryKey, Timestamps, Base):
    """A generated SEO artifact: meta set, FAQ, schema markup, or link plan."""

    __tablename__ = "seo_assets"

    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(40), index=True)
    # meta | faq | schema | internal_links | content_gaps
    topic: Mapped[Optional[str]] = mapped_column(String(300), default=None)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    provider: Mapped[Optional[str]] = mapped_column(String(40), default=None)
