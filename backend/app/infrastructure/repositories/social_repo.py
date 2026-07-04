from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select

from app.infrastructure.models.social import SocialPost
from app.infrastructure.repositories.base import BaseRepository


class SocialPostRepository(BaseRepository[SocialPost]):
    model = SocialPost

    async def list_for_project(self, project_id: str, platform: Optional[str] = None) -> List[SocialPost]:
        stmt = select(SocialPost).where(SocialPost.project_id == project_id)
        if platform:
            stmt = stmt.where(SocialPost.platform == platform)
        return await self._all(stmt.order_by(SocialPost.created_at.desc()))
