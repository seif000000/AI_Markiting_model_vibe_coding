from __future__ import annotations

from typing import List

from sqlalchemy import delete, select

from app.infrastructure.models.seo import KeywordCluster, SeoAsset
from app.infrastructure.repositories.base import BaseRepository


class KeywordClusterRepository(BaseRepository[KeywordCluster]):
    model = KeywordCluster

    async def list_for_project(self, project_id: str) -> List[KeywordCluster]:
        stmt = (
            select(KeywordCluster)
            .where(KeywordCluster.project_id == project_id)
            .order_by(KeywordCluster.priority.asc(), KeywordCluster.created_at.desc())
        )
        return await self._all(stmt)

    async def clear_for_project(self, project_id: str) -> None:
        await self.session.execute(
            delete(KeywordCluster).where(KeywordCluster.project_id == project_id)
        )


class SeoAssetRepository(BaseRepository[SeoAsset]):
    model = SeoAsset

    async def list_for_project(self, project_id: str, kind: str | None = None) -> List[SeoAsset]:
        stmt = select(SeoAsset).where(SeoAsset.project_id == project_id)
        if kind:
            stmt = stmt.where(SeoAsset.kind == kind)
        return await self._all(stmt.order_by(SeoAsset.created_at.desc()))
