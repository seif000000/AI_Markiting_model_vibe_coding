from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.infrastructure.models.mixins import Timestamps, UUIDPrimaryKey


class Project(UUIDPrimaryKey, Timestamps, Base):
    """A single business profile — the one input that drives the whole system.

    (JSON columns are portable: SQLAlchemy maps them to JSON on SQLite and JSONB
    on PostgreSQL with no code change.)
    """

    __tablename__ = "projects"

    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    website_url: Mapped[Optional[str]] = mapped_column(String(500), default=None)
    description: Mapped[str] = mapped_column(Text, default="")
    industry: Mapped[Optional[str]] = mapped_column(String(255), default=None)
    country: Mapped[Optional[str]] = mapped_column(String(120), default=None)
    target_audience: Mapped[Optional[str]] = mapped_column(Text, default=None)
    # list of competitor URLs/names
    competitors: Mapped[Optional[list]] = mapped_column(JSON, default=list)
