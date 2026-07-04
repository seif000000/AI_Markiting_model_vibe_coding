from __future__ import annotations

from typing import List

from sqlalchemy import select

from app.infrastructure.models.project import Project
from app.infrastructure.repositories.base import BaseRepository


class ProjectRepository(BaseRepository[Project]):
    model = Project

    async def list_for_workspace(self, workspace_id: str) -> List[Project]:
        stmt = (
            select(Project)
            .where(Project.workspace_id == workspace_id)
            .order_by(Project.created_at.desc())
        )
        return await self._all(stmt)
