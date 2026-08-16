from __future__ import annotations

from typing import List

from sqlalchemy import select

from app.infrastructure.models.video import VideoSource
from app.infrastructure.repositories.base import BaseRepository


class VideoSourceRepository(BaseRepository[VideoSource]):
    model = VideoSource

    async def list_for_project(self, project_id: str) -> List[VideoSource]:
        stmt = (
            select(VideoSource)
            .where(VideoSource.project_id == project_id)
            .order_by(VideoSource.created_at.desc())
        )
        return await self._all(stmt)
