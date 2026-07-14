from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import select

from app.infrastructure.models.seo_engine import SeoEngineConfig, SeoEngineRun
from app.infrastructure.repositories.base import BaseRepository


class SeoEngineConfigRepository(BaseRepository[SeoEngineConfig]):
    model = SeoEngineConfig

    async def get_for_project(self, project_id: str) -> Optional[SeoEngineConfig]:
        return await self._first(
            select(SeoEngineConfig).where(SeoEngineConfig.project_id == project_id)
        )

    async def due(self, now: datetime) -> List[SeoEngineConfig]:
        """Enabled autopilots whose next run is in the past and that aren't already
        mid-cycle. This is the scheduler's work queue."""
        stmt = (
            select(SeoEngineConfig)
            .where(
                SeoEngineConfig.enabled.is_(True),
                SeoEngineConfig.status != "running",
                SeoEngineConfig.next_run_at.is_not(None),
                SeoEngineConfig.next_run_at <= now,
            )
            .order_by(SeoEngineConfig.next_run_at.asc())
        )
        return await self._all(stmt)


class SeoEngineRunRepository(BaseRepository[SeoEngineRun]):
    model = SeoEngineRun

    async def list_for_project(self, project_id: str, limit: int = 50) -> List[SeoEngineRun]:
        stmt = (
            select(SeoEngineRun)
            .where(SeoEngineRun.project_id == project_id)
            .order_by(SeoEngineRun.created_at.desc())
            .limit(limit)
        )
        return await self._all(stmt)

    async def last_completed(
        self, project_id: str, before_id: Optional[str] = None
    ) -> Optional[SeoEngineRun]:
        """The most recent finished run — used to compute deltas (are we improving?)."""
        stmt = (
            select(SeoEngineRun)
            .where(
                SeoEngineRun.project_id == project_id,
                SeoEngineRun.status == "completed",
            )
            .order_by(SeoEngineRun.created_at.desc())
        )
        rows = await self._all(stmt)
        for r in rows:
            if before_id and r.id == before_id:
                continue
            return r
        return None

    async def recent_completed(self, project_id: str, limit: int = 30) -> List[SeoEngineRun]:
        stmt = (
            select(SeoEngineRun)
            .where(
                SeoEngineRun.project_id == project_id,
                SeoEngineRun.status == "completed",
            )
            .order_by(SeoEngineRun.created_at.asc())
            .limit(limit)
        )
        return await self._all(stmt)
