"""Async database engine, session factory, and the declarative Base.

Uses SQLAlchemy 2.0 async. The engine URL comes from settings, so SQLite today
and PostgreSQL later require zero code changes. FastAPI routes get a session via
the `get_db` dependency.
"""
from __future__ import annotations

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# check_same_thread only matters for SQLite; harmless to pass conditionally.
_connect_args = {"check_same_thread": False} if settings.is_sqlite else {}

engine = create_async_engine(
    settings.database_url,
    echo=False,
    future=True,
    connect_args=_connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Declarative base shared by every ORM model."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a scoped async session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def create_all() -> None:
    """Dev-only convenience to create tables without running Alembic."""
    # Import models so they register on Base.metadata before create_all.
    from app.infrastructure import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if settings.is_sqlite:
            await conn.run_sync(_ensure_dev_columns)


# Columns added after a table was first created. create_all() only creates
# missing *tables*, never missing *columns*, so in dev (SQLite, no Alembic) we
# additively backfill them here — never dropping data.
_DEV_COLUMNS = {
    "video_jobs": [
        ("progress", "INTEGER NOT NULL DEFAULT 0"),
        ("stage", "VARCHAR(60)"),
    ],
}


def _ensure_dev_columns(conn) -> None:
    from sqlalchemy import text

    for table, columns in _DEV_COLUMNS.items():
        existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
        if not existing:
            continue  # table doesn't exist yet; create_all handled it fresh
        for name, ddl in columns:
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
