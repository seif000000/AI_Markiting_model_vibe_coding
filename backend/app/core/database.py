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


async def reset_orphaned_video_jobs() -> int:
    """On startup, no render is actually running yet — any video job still marked
    'running'/'processing'/'queued' is a leftover from a crash or reload and would
    otherwise sit at its last percent forever. Flip them to 'failed' so the UI frees
    up and the user can retry. Returns how many were reset."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        rows = await conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='video_jobs'"
        ) if settings.is_sqlite else None
        if settings.is_sqlite and not rows.fetchall():
            return 0
        result = await conn.execute(
            text(
                "UPDATE video_jobs SET status='failed', "
                "stage='Interrupted', "
                "error=COALESCE(error, 'Server restarted while rendering — please retry.') "
                "WHERE status IN ('running', 'processing', 'queued')"
            )
        )
        return result.rowcount or 0


async def reset_orphaned_seo_engine_runs() -> int:
    """Same idea as the video-job reset: any SEO-engine run still 'running' on boot
    is a leftover from a crash/reload (the in-process scheduler died with it). Flip
    it to 'failed' and free the config so the autopilot can fire again. Returns the
    count reset."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        if settings.is_sqlite:
            rows = await conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='seo_engine_runs'"
            )
            if not rows.fetchall():
                return 0
        result = await conn.execute(
            text(
                "UPDATE seo_engine_runs SET status='failed', stage='Interrupted', "
                "error=COALESCE(error, 'Server restarted mid-cycle — will retry on schedule.') "
                "WHERE status IN ('running', 'pending')"
            )
        )
        # Free any config stuck 'running' so the scheduler doesn't skip it forever.
        if settings.is_sqlite:
            cfg = await conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='seo_engine_configs'"
            )
            if cfg.fetchall():
                await conn.execute(
                    text("UPDATE seo_engine_configs SET status='idle' WHERE status='running'")
                )
        else:
            await conn.execute(
                text("UPDATE seo_engine_configs SET status='idle' WHERE status='running'")
            )
        return result.rowcount or 0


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
        ("source_id", "VARCHAR(36)"),
        ("kind", "VARCHAR(10) NOT NULL DEFAULT 'manual'"),
        ("hook_text", "TEXT"),
        ("title", "VARCHAR(200)"),
        ("plan_reason", "TEXT"),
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
