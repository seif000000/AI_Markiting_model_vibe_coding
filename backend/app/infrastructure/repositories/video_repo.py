from __future__ import annotations

from typing import List

from sqlalchemy import select

from app.infrastructure.models.video import VideoJob
from app.infrastructure.repositories.base import BaseRepository


class VideoJobRepository(BaseRepository[VideoJob]):
    model = VideoJob

    async def list_for_project(self, project_id: str) -> List[VideoJob]:
        stmt = (
            select(VideoJob)
            .where(VideoJob.project_id == project_id)
            .order_by(VideoJob.created_at.desc())
        )
        return await self._all(stmt)
